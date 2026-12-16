"""Restore high-confidence single-word GECToR deletions of “the”."""
from functools import partial
from itertools import combinations
from math import log

import torch

from gec_evaluation import m2_block
from gec_postedit import add_rule_fixes, keep_safe_edits
from .proposals import parse

VERSION = "+jfleg-the-linear-v1"


def deletion_features(values, doc, index):
    delete, error, keep = values
    article = doc[index]
    noun = article.head
    left = doc[index - 1] if index else None
    right = doc[index + 1] if index + 1 < len(doc) else None
    earlier = [t for t in doc[:index] if t.lemma_ == noun.lemma_ and t.pos_ in {"NOUN", "PROPN"}]
    return {
        "p_delete": delete, "p_error": error, "p_keep": keep,
        "log_delete": log(delete + .001), "delete_vs_keep": log((delete + .001) / (keep + .001)),
        "error_odds": log((error + .01) / (1.01 - error)),
        "tag": noun.tag_, "role": noun.dep_, "slot": article.dep_,
        "role_tag": noun.dep_ + "|" + noun.tag_, "noun": noun.lemma_.casefold(),
        "governor": noun.head.lemma_.casefold(), "governor_pos": noun.head.pos_,
        "left_pos": left.pos_ if left is not None else "<s>",
        "left": left.lower_ if left is not None else "<s>",
        "right_pos": right.pos_ if right is not None else "</s>",
        "right": right.lemma_.casefold() if right is not None else "</s>",
        "restricted": float(any(c.dep_ in {"relcl", "acl", "poss", "appos", "nummod"} for c in noun.children)),
        "attached": float(any(c.dep_ == "prep" for c in noun.children)),
        "earlier": float(bool(earlier)),
        "prior_definite": float(any(c.dep_ in {"det", "poss", "nummod"} for t in earlier for c in t.children)),
        "width": min(6, abs(noun.i - index)),
    }


class ResidualArticleGate:
    def __init__(self, approved, gector, classifier, cut):
        self.approved = approved
        self.model, self.tokenizer, self.ann = gector.model, gector.tokenizer, gector.ann
        self.vector, self.linear = classifier["vector"], classifier["linear"]
        self.cut = cut

    def probabilities(self, words, indices):
        config = self.model.config
        spec = self.tokenizer([["$START", *words]], padding=True,
                              add_special_tokens=not config.is_official_model,
                              is_split_into_words=True, return_token_type_ids=False, return_tensors="pt")
        if spec.attention_mask.sum().item() > config.max_length:
            return {}
        positions = {word: i for i, word in reversed(list(enumerate(spec.word_ids(0)))) if word is not None}
        doc = self.ann.parse(" ".join(words), tokenise=False)
        labels = config.label2id
        with torch.inference_mode():
            output = self.model(**spec.to(self.model.device))
            tags = output.logits_labels.softmax(-1).cpu()
            errors = output.logits_d.softmax(-1)[..., 1].cpu()
        scores = {}
        for index in sorted(indices):
            position = positions[index + 1]
            values = (float(tags[0, position, labels["$DELETE"]]), float(errors[0, position]),
                      float(tags[0, position, labels["$KEEP"]]))
            encoded = self.vector.transform(deletion_features(values, doc, index))
            confidence = float(self.linear.predict_proba(encoded)[0, 1])
            if confidence >= self.cut:
                scores[index] = confidence
        return scores

    def __call__(self, original, proposed):
        rejected = set()

        def observe(doc, position, word):
            if self.approved(doc, position, word):
                return True
            rejected.add(position)
            return False

        incumbent = keep_safe_edits(original, proposed, allow_article_deletion=observe)
        if not rejected or len(rejected) > 4:
            return incumbent

        control = m2_block(self.ann, original, add_rule_fixes(incumbent[0])).strip()
        words = control.splitlines()[0][2:].split()
        offsets = [t.idx for t in self.ann.nlp.make_doc(original) if t.text.casefold() == "the"]
        indices = [i for i, word in enumerate(words) if word.casefold() == "the"]
        if len(offsets) != len(indices):
            return incumbent
        mapping = dict(zip(offsets, indices, strict=True))
        if rejected - mapping.keys():
            return incumbent

        def edit_set(block):
            return {edit for edit in parse(block) if edit[2] not in {"noop", "UNK", "Um", ""}}

        retained = edit_set(control)
        options = []
        for size in range(1, len(rejected) + 1):
            for offsets in combinations(sorted(rejected), size):
                def accept(doc, position, word):
                    return position in offsets or self.approved(doc, position, word)

                outcome = keep_safe_edits(original, proposed, allow_article_deletion=accept)
                block = m2_block(self.ann, original, add_rule_fixes(outcome[0])).strip()
                indices = tuple(mapping[position] for position in offsets)
                extra = {(i, i + 1, "U:DET", "") for i in indices}
                if edit_set(block) == retained | extra:
                    options.append((indices, outcome))
        if not options:
            return incumbent

        scores = self.probabilities(words, {index for indices, _ in options for index in indices})
        eligible = [(indices, outcome) for indices, outcome in options if all(i in scores for i in indices)]
        _, outcome = max(eligible, default=((), incumbent), key=lambda option: (
            len(option[0]), sum(scores[i] for i in sorted(option[0])), ",".join(map(str, option[0]))))
        return outcome
