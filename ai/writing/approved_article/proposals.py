"""Rank frozen GECToR residual proposals and preserve unrelated edits."""
from functools import lru_cache
from importlib import resources
from math import log1p
from pathlib import Path
import re
from string import ascii_lowercase as ALPHABET

import torch
from rapidfuzz.distance import DamerauLevenshtein
from gec_evaluation import m2_block
from gec_safety import _unknown_word, correction_rejection_reason
from writing_candidate_models import digest

ARTICLES = {"a", "an", "the"}
MIN_TAG_PROB = .035
MIN_DETECT = .12
POSTMODIFIERS = {"prep", "relcl", "acl"}
REFERENTIAL = {"other", "rest", "former", "latter", "same", "following", "opposite", "remaining"}
GROUPS = {"spell": {"R:SPELL"}, "det": {"M:DET", "R:DET", "U:DET"}}



def edits(block):
    for line in block.splitlines()[1:]:
        if not line:
            continue
        span, kind, value, _, _, _ = line.split("|||")
        if not span.startswith("A -"):
            yield span, kind, value


def parse(block):
    return [(int(a), int(b), kind, "" if value == "-NONE-" else value)
            for tag, kind, value in edits(block) for _, a, b in [tag.split()]]


def intersects(x, y):
    a, b = x[:2]
    c, d = y[:2]
    return max(a, c) < min(b, d) if a < b and c < d else max(a, c) <= min(b, d)


def make_lexicon(counts, known_errors, expected_sha):
    source = resources.files("errant").joinpath("en/resources/en_GB-large.txt")
    wordlist = frozenset(w for word in source.read_text(encoding="utf-8").splitlines()
                         if re.fullmatch(r"[a-z]{3,24}", w := word.lower()))
    wordlist |= {word for word, freq in counts.items() if freq >= 2 and re.fullmatch(r"[a-z]{3,24}", word)}

    @lru_cache(maxsize=8192)
    def lexicon(word):
        if not re.fullmatch(r"[a-z]{4,24}", word) or not _unknown_word(word) or counts[word] > 1:
            return ()
        variants = set(known_errors.get(word, ()))
        for i in range(len(word) + 1):
            left, right = word[:i], word[i:]
            variants.update(left + c + right for c in ALPHABET)
            if right:
                variants.add(left + right[1:])
                variants.update(left + c + right[1:] for c in ALPHABET)
            if len(right) >= 2:
                variants.add(left + right[1] + right[0] + right[2:])
        return tuple(sorted((variants & wordlist) - {word}))
    if digest(Path(str(source))) != expected_sha:
        raise ValueError("ERRANT dictionary hash mismatch")
    return lexicon


def proposals(model, tokenizer, instances, counts, context, known, lexicon):
    label_ids = model.config.label2id
    keep = label_ids["$KEEP"]
    for offset in range(0, len(instances), 16):
        batch = instances[offset:offset + 16]
        wordlists = [r["words"] for r in batch]
        tokenized = tokenizer([["$START", *words] for words in wordlists], padding=True,
                              add_special_tokens=not model.config.is_official_model,
                              is_split_into_words=True, return_token_type_ids=False, return_tensors="pt")
        lengths = tokenized.attention_mask.sum(-1).tolist()
        positions = [{word: i for i, word in reversed(list(enumerate(tokenized.word_ids(j)))) if word is not None}
                     for j in range(len(batch))]
        with torch.inference_mode():
            predictions = model(**tokenized.to(model.device))
            label = predictions.logits_labels.softmax(-1).cpu()
            detect = predictions.logits_d.softmax(-1)[..., 1].cpu()
        for row, words, wordids, length, probs, errors in zip(batch, wordlists, positions, lengths, label, detect, strict=True):
            original = [w.lower() for w in words]
            local = []
            if length > model.config.max_length or row["status"] != "ok":
                yield local
                continue
            max_error = float(errors.max())
            for i, word in enumerate(words):
                old = word.lower()
                previous = original[i-1] if i else "<s>"
                following = original[i+1] if i+1 < len(words) else "</s>"
                if word == old and old.isalpha():
                    suggestions = lexicon(word)
                    ranked = sorted(suggestions, key=lambda new: (
                        -(context[previous, new]+context[new, following]), -counts[new], new))[:12]
                    j = wordids[i+1]
                    for rank, new in enumerate(ranked):
                        tag = label_ids.get(f"$REPLACE_{new}")
                        p = float(probs[j, tag]) if tag is not None else 0.
                        match = (i, i+1, "R:SPELL", new)
                        features = (p, float(errors[j]), float(probs[j, keep]), float(tag is not None),
                                    log1p(counts[new]), log1p(context[previous, new]), log1p(context[new, following]),
                                    log1p(len(suggestions)), 1/(rank+1), float(new in known.get(word, ())),
                                    len(old), DamerauLevenshtein.distance(old, new), abs(len(old)-len(new)))
                        local.append((match, features))
                options = [(i, i, "M:DET", a.title() if i == 0 else a, i, "$APPEND_") for a in sorted(ARTICLES)
                           if word.isalpha() and old not in ARTICLES and previous not in ARTICLES]
                if old in ARTICLES:
                    options.extend((i, i+1, "R:DET", a.title() if word.istitle() else a, i+1, "$REPLACE_")
                                   for a in sorted(ARTICLES - {old}))
                    if i > 0:
                        options.append((i, i+1, "U:DET", "", i+1, ""))
                for a, b, family, new, anchor, prefix in options:
                    tag = label_ids.get(prefix + new if prefix else "$DELETE")
                    if tag is None:
                        continue
                    j = wordids[anchor]
                    p, d = float(probs[j, tag]), float(errors[j])
                    if p < MIN_TAG_PROB or d < MIN_DETECT:
                        continue
                    left = previous
                    right = old if a == b else following
                    new_word = new.lower()
                    features = (p, d, float(probs[j, keep]), max_error,
                                float(family == "M:DET"), float(family == "R:DET"), float(family == "U:DET"),
                                float(new_word == "a"), float(new_word == "an"), float(new_word == "the"),
                                log1p(context[left, new_word]) if new else 0.,
                                log1p(context[new_word, right]) if new else log1p(context[left, right]),
                                float(right[:1] in "aeiou"), float(word.istitle()), float(i == 0))
                    local.append(((a,b,family,new), features))
            yield [(edit, vec) for edit, vec in local if not any(intersects(edit, old) for old in row["base"])]


def family(edit):
    return "spell" if edit[2] == "R:SPELL" else "det"


def rank(rows, candidates, models):
    ranked = [[] for _ in rows]
    for group, (scaler, fitted) in models.items():
        items = [(i, edit, vec) for i, options in enumerate(candidates) for edit, vec in options if family(edit) == group]
        if not items:
            continue
        estimates = fitted.predict_proba(scaler.transform([vec for _, _, vec in items]))[:, 1]
        for (i, edit, _), prob in zip(items, estimates, strict=True):
            ranked[i].append((float(prob), edit))
    return [sorted(items, key=lambda item: (-item[0], item[1])) for items in ranked]


def select(scored, group, threshold):
    result = []
    for prob, edit in scored:
        if family(edit) == group and prob >= threshold and not any(intersects(edit, item) for item in result):
            result.append(edit)
    return result


def apply(annotator, detokenize, row, selected):
    baseline = set(row["base"])
    if not selected:
        return baseline, [], row["before"]
    tokens = row["words"].copy()
    intended = baseline.union(selected)
    for a,b,_,value in sorted(intended, reverse=True):
        tokens[a:b] = value.split()
    changed = detokenize(tokens)
    if correction_rejection_reason(row["before"], changed):
        return baseline, [], row["before"]
    checked = set(parse(m2_block(annotator, row["text"], changed)))
    return (checked, selected, changed) if checked == intended else (baseline, [], row["before"])


class LogisticSnapshot:
    def __init__(self, params):
        import numpy as np
        self.np = np
        self.mean = np.array(params["mean"])
        self.scale = np.array(params["scale"])
        self.weight = np.array(params["weight"])
        self.intercept = params["intercept"][0]

    def transform(self, values):
        return (self.np.asarray(values)-self.mean)/self.scale

    def predict_proba(self, values):
        z = values @ self.weight + self.intercept
        p = 1/(1+self.np.exp(-self.np.clip(z,-700,700)))
        return self.np.column_stack((1-p,p))


def article_allowed(doc, edit):
    a, b, kind, new = edit
    if a == b or doc[a].lower_ != "the":
        return True
    article = doc[a]
    noun = article.head
    if article.dep_ != "det" or noun.pos_ in {"PROPN", "PRON"} or noun.lemma_.lower() in REFERENTIAL:
        return False
    if any(t.dep_ in POSTMODIFIERS or t.pos_ == "PROPN" for t in noun.children):
        return False
    if kind == "U:DET":
        return noun.tag_ == "NNS" and noun.dep_ in {"nsubj", "attr"} and noun.head.dep_ == "ROOT"
    return not (new.lower() in {"a", "an"} and noun.dep_ in {"appos", "npadvmod"})


def frequency(row, edit, counts, pairs):
    a, b, _, replacement = edit
    tok = row["words"]
    value = replacement.lower()
    left = tok[a-1].lower() if a else "<s>"
    right = tok[b].lower() if b < len(tok) else "</s>"
    return counts[value], pairs[left, value] + pairs[value, right]


def spell_allowed(count, context, rule):
    limit, use_context = rule
    return count >= limit or (use_context and context >= 2)


def allow(doc, edit, extra_objects):
    a,b,kind,new = edit
    if kind == "M:DET":
        token = doc[a]
        return (token.pos_ == "NOUN" and token.dep_ != "compound"
                and (new.lower() == "the" or token.tag_ == "NN"))
    if article_allowed(doc,edit):
        return True
    if not extra_objects or kind != "U:DET" or doc[a].lower_ != "the":
        return False
    article = doc[a]
    noun = article.head
    return (article.dep_ == "det" and noun.tag_ == "NNS" and noun.dep_ == "dobj"
            and noun.head.dep_ == "ROOT" and noun.lemma_.lower() not in REFERENTIAL
            and all(child.dep_ not in POSTMODIFIERS | {"amod","nummod","poss"}
                    and child.pos_ != "PROPN" for child in noun.children))


def plural_policy(doc, edit):
    if allow(doc, edit, False):
        return True
    start, _, kind, _ = edit
    article = doc[start]
    if kind != "U:DET" or article.lower_ != "the" or article.dep_ != "det":
        return False
    noun = article.head
    if noun.tag_ != "NNS" or noun.lemma_.lower() in REFERENTIAL:
        return False
    excluded = POSTMODIFIERS | {"poss","nummod","appos"}
    if noun.dep_ == "pobj":
        excluded |= {"amod"}
    return noun.dep_ in {"dobj","pobj","nsubj","attr","conj"} and not any(
        child.dep_ in excluded or child.pos_ == "PROPN" for child in noun.children)


def member(edit, group):
    return edit[2] in GROUPS[group]


def local_evidence(lex,bigrams,trigrams,words,edit):
    a,b,kind,new=edit
    w=[x.lower() for x in words]
    left=w[a-1] if a else "<s>"
    right=w[b] if b<len(w) else "</s>"
    l2=w[a-2] if a>1 else "<s>"
    r2=w[b+1] if b+1<len(w) else "</s>"
    old=w[a] if a<b else ""
    new=new.lower()
    def collocation(word):
        if word:
            l=log1p(bigrams[left,word])
            r=log1p(bigrams[word,right])
            tri=log1p(trigrams[left,word,right])
            flank=(log1p(trigrams[l2,left,word])+log1p(trigrams[word,right,r2]))*.25
            return (l+r)*.5 + tri*.8 + flank
        return (log1p(bigrams[left,right]) + .4*(
            log1p(trigrams[l2,left,right])+log1p(trigrams[left,right,r2])))
    source=collocation(old)
    replacement=collocation(new)
    return replacement-source, replacement, lex[new], old, new


def choose(row,score_list,group,cut,mode,seeded):
    selected=[]
    for score,e,archived in score_list:
        if score<cut or not member(e,group) or (mode=="archive" and not archived):
            continue
        if any(intersects(e,old) for old in [*seeded,*selected]):
            continue
        selected.append(e)
    return selected


def checked_additions(ann,detok,row,seed,extra):
    if not extra:
        return []
    # The preceding layer owns its edits. The extra layer may only append.
    _, accepted, surface=apply(ann,detok,row,[*seed,*extra])
    if not accepted:
        return []
    assert set(seed).issubset(accepted)
    return [e for e in extra if e in accepted]


def lexical_limit(row,edit,context,threshold):
    if threshold==0:
        return True
    counts,_,_,pairs,*_=context
    old=row["words"][edit[0]].lower()
    new=edit[3].lower()
    return counts[new]>=threshold or bool(pairs[old,new])


def guarded(original, proposed):
    from gec_postedit import add_rule_fixes, keep_safe_edits
    from gec_safety import correction_rejection_reason

    reason = correction_rejection_reason(original, proposed)
    if reason in (None, "nonword"):
        proposed, _ = keep_safe_edits(original, proposed)
        proposed = add_rule_fixes(proposed)
    return original if correction_rejection_reason(original, proposed) else proposed
