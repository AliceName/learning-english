"""Build a new, auditable GEC v2 training set without modifying frozen v1/dev/test."""
from __future__ import annotations

import csv
import hashlib
import json
import random
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import errant

ROOT = Path(__file__).resolve().parent
BASE = ROOT / ".cache" / "prepared" / "wi2024-bea2019-20261117-v1"
OUT = ROOT / ".cache" / "prepared" / "gec-dataset-v2-20261121-r3"
REPORTS = ROOT.parent.parent / "reports" / "gec-data-analysis-20261121"
PREP = ROOT.parent.parent / "reports" / "gec-mixture-20261117" / "preparation.json"
REVIEW = REPORTS / "train_530_pair_reviewed.csv"
SEED = 20261121
QUOTAS = {"Verb Tense": 2000, "Prepositions": 2000, "Articles": 2000,
          "Subject-Verb Agreement": 1000, "Verb Form": 1000, "No-error": 2000}
MAX_BASE = 384
TIME_CUE = re.compile(r"\b(?:yesterday|last\s+(?:night|week|month|year|summer|winter|weekend|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|\d+\s+(?:days?|weeks?|months?|years?)\s+ago|in\s+(?:19|20)\d{2})\b", re.I)
SINCE_PAST_CUE = re.compile(r"\b(?:since|for)\s+(?:the\s+)?(?:last\s+|\d+\s+)?(?:night|week|month|year|summer|winter|weekend|\d+\s+(?:days?|weeks?|months?|years?)\s+ago)\b", re.I)
MASS_NOUNS = {"advice", "accommodation", "baggage", "clothing", "equipment", "evidence", "furniture", "hygiene", "homework", "information", "knowledge", "luggage", "machinery", "money", "music", "news", "progress", "research", "rubbish", "scenery", "traffic", "transport", "work"}
GERUND_GOVERNORS = {"admit", "avoid", "consider", "delay", "deny", "discuss", "enjoy", "finish", "imagine", "keep", "mind", "miss", "practice", "practise", "quit", "recommend", "risk", "suggest"}
INFINITIVE_GOVERNORS = {"agree", "choose", "decide", "expect", "hope", "learn", "need", "offer", "plan", "promise", "refuse", "try", "want", "wish"}
PREP_PATTERNS = [
    ("interested", "in", "on"), ("depend", "on", "of"), ("rely", "on", "in"),
    ("good", "at", "in"), ("bad", "at", "in"), ("afraid", "of", "for"),
    ("proud", "of", "for"), ("capable", "of", "for"), ("aware", "of", "for"),
    ("responsible", "for", "of"), ("famous", "for", "of"), ("ready", "for", "to"),
    ("similar", "to", "with"), ("different", "from", "to"), ("married", "to", "with"),
    ("listen", "to", "for"), ("belong", "to", "for"), ("focus", "on", "in"),
    ("participate", "in", "on"), ("suffer", "from", "of"), ("consist", "of", "for"),
    ("apologize", "for", "of"), ("apologise", "for", "of"), ("wait", "for", "to"),
    ("apply", "for", "to"), ("worry", "about", "of"), ("excited", "about", "for"),
    ("satisfied", "with", "for"), ("filled", "with", "of"),
]
IRREGULAR_3SG = {"be": "is", "have": "has", "do": "does", "go": "goes"}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def jsonl(path: Path):
    with path.open(encoding="utf-8-sig") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def key(text: str) -> str:
    canonical = "".join(unicodedata.normalize("NFKC", text).replace("’", "'").replace("‘", "'").casefold().split())
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def ws_key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def format_normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"([,;:!?])(?=[A-Za-z0-9\"'])", r"\1 ", text)
    text = re.sub(r" {2,}", " ", text)
    return text.strip()


def subst(text: str, token, replacement: str) -> str:
    return text[:token.idx] + replacement + text[token.idx + len(token.text):]


def subject_for(verb):
    subs = [c for c in verb.children if c.dep_ in {"nsubj", "nsubjpass", "csubj"}]
    if not subs and verb.head is not verb:
        subs = [c for c in verb.head.children if c.dep_ in {"nsubj", "nsubjpass", "csubj"}]
    return subs[0] if len(subs) == 1 else None


def is_singular(subject) -> bool | None:
    num = subject.morph.get("Number")
    if "Sing" in num:
        return True
    if "Plur" in num:
        return False
    low = subject.text.casefold()
    if low in {"i", "he", "she", "it", "this", "that", "everyone", "someone", "anyone", "nobody"}:
        return True
    if low in {"we", "they", "you", "these", "those"}:
        return False
    return None


def is_third_person(subject) -> bool:
    person = set(subject.morph.get("Person"))
    return not person or "3" in person


def present_form(lemma: str, third_singular: bool) -> str:
    lemma = lemma.casefold()
    if not third_singular:
        return lemma
    if lemma in IRREGULAR_3SG:
        return IRREGULAR_3SG[lemma]
    if lemma.endswith(("s", "x", "z", "ch", "sh", "o")):
        return lemma + "es"
    if len(lemma) > 1 and lemma.endswith("y") and lemma[-2] not in "aeiou":
        return lemma[:-1] + "ies"
    return lemma + "s"


def preserve_case(old: str, new: str) -> str:
    if old.isupper():
        return new.upper()
    if old[:1].isupper():
        return new[:1].upper() + new[1:]
    return new


def finite_past_to_present(doc, text):
    if not TIME_CUE.search(text) or SINCE_PAST_CUE.search(text):
        return None
    for t in doc:
        if t.pos_ != "VERB" or t.lemma_.casefold() == "be":
            continue
        if "Fin" not in t.morph.get("VerbForm") or "Past" not in t.morph.get("Tense"):
            continue
        subj = subject_for(t)
        if subj is None:
            continue
        third = is_singular(subj)
        if third is None:
            continue
        form = present_form(t.lemma_, third and is_third_person(subj))
        if form.casefold() != t.text.casefold():
            return subst(text, t, preserve_case(t.text, form)), t.text, form
    return None


def flip_sva(doc, text):
    for t in doc:
        if t.pos_ != "VERB" or "Fin" not in t.morph.get("VerbForm") or "Pres" not in t.morph.get("Tense"):
            continue
        if t.lemma_.casefold() in {"be", "have", "do"}:
            continue
        subj = subject_for(t)
        if subj is None:
            continue
        singular = is_singular(subj)
        if singular is None:
            continue
        third = singular and is_third_person(subj)
        current = t.text.casefold()
        if third and (current.endswith("s") or current.endswith("es")):
            wrong = t.lemma_.casefold()
        elif not third and current == present_form(t.lemma_, True):
            wrong = t.lemma_.casefold()
        elif third:
            wrong = present_form(t.lemma_, True)
        else:
            continue
        if wrong != current:
            return subst(text, t, preserve_case(t.text, wrong)), t.text, wrong
    return None


def verb_form_variant(doc, text):
    toks = list(doc)
    for i, t in enumerate(toks):
        lemma = t.lemma_.casefold()
        if t.pos_ != "VERB":
            continue
        if "Ger" in t.morph.get("VerbForm") and i > 0 and toks[i-1].lemma_.casefold() in GERUND_GOVERNORS:
            base = lemma
            if base and base != t.text.casefold():
                return subst(text, t, preserve_case(t.text, base)), t.text, base
        if i >= 2 and toks[i-1].lower_ == "to" and toks[i-2].lemma_.casefold() in INFINITIVE_GOVERNORS:
            if "Inf" in t.morph.get("VerbForm") or t.tag_ == "VB":
                base = lemma
                if base.endswith("ie"):
                    ger = base[:-2] + "ying"
                elif base.endswith("e") and base not in {"be", "see", "flee"}:
                    ger = base[:-1] + "ing"
                else:
                    ger = base + "ing"
                if ger != t.text.casefold():
                    return subst(text, t, preserve_case(t.text, ger)), t.text, ger
    return None


def article_variant(doc, text):
    for det in doc:
        if det.lower_ not in {"a", "an", "the"} or det.dep_ != "det":
            continue
        head = det.head
        if head.pos_ != "NOUN" or head.ent_type_ or "Sing" not in head.morph.get("Number"):
            continue
        if det.lower_ in {"a", "an"} and head.lemma_.casefold() in MASS_NOUNS:
            continue
        # Never remove an article when another determiner already heads this noun.
        if any(c.i != det.i and c.dep_ == "det" for c in head.children):
            continue
        start, end = det.idx, det.idx + len(det.text)
        if end < len(text) and text[end].isspace():
            end += 1
        elif start and text[start-1].isspace():
            start -= 1
        return text[:start] + text[end:], det.text
    return None


def preposition_variant(text):
    for anchor, correct, wrong in PREP_PATTERNS:
        pat = re.compile(rf"\b({re.escape(anchor)})(\s+)({re.escape(correct)})\b", re.I)
        m = pat.search(text)
        if m:
            start, end = m.span(3)
            return text[:start] + wrong + text[end:], m.group(3), wrong
    return None


def error_types(annotator, source: str, target: str):
    sdoc = annotator.nlp(source)
    tdoc = annotator.nlp(target)
    edits = annotator.annotate(sdoc, tdoc)
    return [str(e.type) for e in edits], [(e.o_str, e.c_str, str(e.type)) for e in edits]


def write_jsonl(path: Path, rows):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    if OUT.exists() and any(OUT.iterdir()):
        raise SystemExit(f"Refusing to overwrite non-empty dataset directory: {OUT}")
    OUT.mkdir(parents=True, exist_ok=True)
    prep = json.loads(PREP.read_text(encoding="utf-8"))
    train_path, dev_path = BASE / "gec-train.jsonl", BASE / "gec-dev.jsonl"
    if sha(train_path) != prep["prepared_files_sha256"][train_path.name] or sha(dev_path) != prep["prepared_files_sha256"][dev_path.name]:
        raise RuntimeError("Frozen v1 train/dev checksum mismatch; aborting without touching them.")
    protected = set((BASE / "protected-evaluation-keys.txt").read_text(encoding="utf-8").splitlines())
    review_rows = list(csv.DictReader(REVIEW.open(encoding="utf-8-sig", newline="")))
    review = {r["id"]: r for r in review_rows}
    if len(review) != 530:
        raise RuntimeError("Expected all 530 reviewed rows.")
    if OUT.exists():
        for child in OUT.iterdir():
            child.unlink() if child.is_file() else None

    raw_rows = list(jsonl(train_path))
    transformed, excluded, normalization_audit = [], [], []
    for row in raw_rows:
        decision = review.get(row.get("id"))
        if decision:
            category = decision["reviewer_decision"]
            if category in {"target_error", "unsuitable_for_GEC"}:
                excluded.append({**row, "v2_exclusion_reason": category, "review_notes": decision["reviewer_notes"]})
                continue
            if category == "normalize":
                corrected = format_normalize(row["corrected_text"])
                normalization_audit.append({"id": row["id"], "original_text": row["text"],
                    "original_corrected_text": row["corrected_text"], "v2_text": corrected,
                    "v2_corrected_text": corrected, "action": "canonicalize_pair_to_clean_target",
                    "review_decision": category})
                row = {**row, "text": corrected, "corrected_text": corrected,
                       "v2_transform": "normalized_516_to_no_error"}
            elif category == "valid_keep":
                row = {**row, "v2_transform": "valid_keep_original_pair"}
        transformed.append(row)

    # Deduplicate by normalized input; quarantine every member of any conflicting target group.
    groups = defaultdict(list)
    for row in transformed:
        groups[ws_key(row["text"])].append(row)
    base, duplicate_ledger, conflict_ledger = [], [], []
    for key_value, group in groups.items():
        targets = {ws_key(r["corrected_text"]) for r in group}
        if len(targets) > 1:
            conflict_ledger.extend({**r, "v2_exclusion_reason": "conflicting_targets_for_normalized_input"} for r in group)
        else:
            base.append(group[0])
            duplicate_ledger.extend({**r, "v2_exclusion_reason": "duplicate_normalized_input_same_target"} for r in group[1:])

    # Verify all inherited rows against protected evaluation source AND reference keys.
    leakage = []
    protected_base = []
    for row in base:
        bad = sorted(({key(row["text"]), key(row["corrected_text"])} & protected))
        if bad:
            leakage.append({**row, "v2_exclusion_reason": "protected_evaluation_overlap", "matching_key_count": len(bad)})
        else:
            protected_base.append(row)
    base = protected_base
    base_inputs = {key(r["text"]) for r in base}
    input_duplicate_keys = {ws_key(r["text"]) for r in base}

    # Trusted clean pool consists solely of unchanged, human-provided TRAIN pairs.
    clean_pool = [r for r in base if key(r["text"]) == key(r["corrected_text"]) and
                  r["text"].strip() and r.get("source_corpus") in {"wi2024", "wi2019"}]
    rng = random.Random(SEED)
    rng.shuffle(clean_pool)
    annotator = errant.load("en")
    added = {name: [] for name in ("Verb Tense", "Prepositions", "Articles", "Subject-Verb Agreement", "Verb Form", "No-error")}
    rejects, attempt_counts = Counter(), Counter()

    def add_variant(group, source, target, base_row, expected_prefixes, method, edits_meta):
        attempt_counts[group] += 1
        source, target = format_normalize(source), format_normalize(target)
        if not source or not target or source == target:
            rejects[f"{group}:empty_or_unchanged"] += 1; return
        if len(source.encode("utf-8")) + 1 > MAX_BASE or len(target.encode("utf-8")) + 1 > MAX_BASE:
            rejects[f"{group}:over_budget"] += 1; return
        if {key(source), key(target)} & protected:
            rejects[f"{group}:protected_overlap"] += 1; return
        source_key = key(source)
        source_duplicate_key = ws_key(source)
        if source_duplicate_key in input_duplicate_keys:
            rejects[f"{group}:duplicate_input"] += 1; return
        try:
            types, edits = error_types(annotator, source, target)
        except Exception:
            rejects[f"{group}:errant_error"] += 1; return
        if len(types) != 1 or not any(types[0].startswith(p) for p in expected_prefixes):
            rejects[f"{group}:label_mismatch:{'|'.join(types)}"] += 1; return
        if any(ws_key(r["text"]) == source_duplicate_key for r in added[group]):
            rejects[f"{group}:duplicate_generated_input"] += 1; return
        n = len(added[group]) + 1
        new_id = f"v2synth:{group.lower().replace(' ','-').replace('/','-')}:{n:05d}"
        newrow = {"id": new_id, "essay_id": f"source:{base_row.get('essay_id', base_row.get('id',''))}",
            "user_id": "", "author_id_available": False, "text": source, "corrected_text": target,
            "split": "train", "source_corpus": "v2_controlled_synthetic", "label_source": "controlled_error_injection_from_human_no_error_train_pair",
            "has_unresolved_edits": False, "synthetic_group": group, "synthetic_method": method,
            "seed": SEED, "source_example_id": base_row.get("id", ""),
            "source_corpus_base": base_row.get("source_corpus", ""), "validated_errant_types": types,
            "validated_edit": edits[0], "edit_metadata": edits_meta}
        added[group].append(newrow); input_duplicate_keys.add(source_duplicate_key); base_inputs.add(source_key)

    # Systematically propose one-edit error variants from error-free train references.
    by_essay = defaultdict(list)
    for row in clean_pool:
        by_essay[row.get("essay_id") or row.get("id")].append(row)
    paragraph_targets = []
    for essay_id, rows in by_essay.items():
        rows.sort(key=lambda r: int(r["id"].rsplit(":", 1)[-1]) if r["id"].rsplit(":",1)[-1].isdigit() else 0)
        for i in range(len(rows)-1):
            a,b=rows[i],rows[i+1]
            ai=int(a["id"].rsplit(":",1)[-1]) if a["id"].rsplit(":",1)[-1].isdigit() else None
            bi=int(b["id"].rsplit(":",1)[-1]) if b["id"].rsplit(":",1)[-1].isdigit() else None
            if ai is not None and bi == ai+1:
                paragraph_targets.append(({**a,"id":f"{a['id']}+{b['id']}","essay_id":essay_id},
                    format_normalize(a["corrected_text"]+" "+b["corrected_text"])))
    rng.shuffle(paragraph_targets)
    paragraph_supplement_count = 0
    for row, text in paragraph_targets:
        if len(added["Verb Tense"]) >= QUOTAS["Verb Tense"] or paragraph_supplement_count >= 300:
            break
        if not TIME_CUE.search(text):
            continue
        doc=annotator.nlp(text); variant=finite_past_to_present(doc,text)
        if variant:
            before,old,new=variant
            old_count=len(added["Verb Tense"])
            add_variant("Verb Tense",before,text,row,("R:VERB:TENSE",),"paragraph_past_to_present_with_explicit_time_cue",{"verb_from":old,"verb_to":new,"multi_sentence":True})
            if len(added["Verb Tense"])>old_count: paragraph_supplement_count += 1

    for row in clean_pool:
        if all(len(added[g]) >= QUOTAS[g] for g in added if g != "No-error"):
            break
        target = format_normalize(row["corrected_text"])
        doc = annotator.nlp(target)
        if len(added["Verb Tense"]) < QUOTAS["Verb Tense"]:
            variant=finite_past_to_present(doc,target)
            if variant:
                source,old,new=variant
                add_variant("Verb Tense",source,target,row,("R:VERB:TENSE",),"past_to_present_under_explicit_past_time_cue",{"verb_from":old,"verb_to":new,"multi_sentence":False})
        if len(added["Prepositions"]) < QUOTAS["Prepositions"]:
            variant=preposition_variant(target)
            if variant:
                source,old,new=variant
                add_variant("Prepositions",source,target,row,("R:PREP",),"replace_governed_preposition_with_contrast",{"prep_from":old,"prep_to":new})
        if len(added["Articles"]) < QUOTAS["Articles"]:
            variant=article_variant(doc,target)
            if variant:
                source,article=variant
                add_variant("Articles",source,target,row,("M:DET",),"delete_article_before_singular_common_noun",{"article_removed":article})
        if len(added["Subject-Verb Agreement"]) < QUOTAS["Subject-Verb Agreement"]:
            variant=flip_sva(doc,target)
            if variant:
                source,old,new=variant
                add_variant("Subject-Verb Agreement",source,target,row,("R:VERB:SVA",),"flip_present_verb_number_against_explicit_subject",{"verb_from":old,"verb_to":new})
        if len(added["Verb Form"]) < QUOTAS["Verb Form"]:
            variant=verb_form_variant(doc,target)
            if variant:
                source,old,new=variant
                add_variant("Verb Form",source,target,row,("R:VERB:FORM",),"change_governed_gerund_or_infinitive_form",{"verb_from":old,"verb_to":new})

    # Reweight unique human-labeled unchanged TRAIN examples. This deliberately
    # adds one training occurrence per selected input; the manifest accounts for
    # those intentional no-error repeats separately from accidental duplicates.
    noerror_candidates=[r for r in clean_pool if key(format_normalize(r["text"])) not in protected]
    rng.shuffle(noerror_candidates)
    selected_clean=[]
    generated_input_keys={ws_key(r["text"]) for g in added if g!="No-error" for r in added[g]}
    for row in noerror_candidates:
        if len(selected_clean) >= QUOTAS["No-error"]: break
        target=format_normalize(row["text"])
        if key(target) in protected or ws_key(target) in generated_input_keys or ws_key(target) in {ws_key(r["text"]) for r in selected_clean}: continue
        selected_clean.append(row)
    for row in selected_clean:
        target=format_normalize(row["text"])
        n=len(added["No-error"])+1
        added["No-error"].append({"id":f"v2noerror:{n:05d}","essay_id":f"reference:{row.get('essay_id',row.get('id',''))}",
            "user_id":"","author_id_available":False,"text":target,"corrected_text":target,"split":"train",
            "source_corpus":"v2_no_error_oversample_human_train_unchanged","label_source":"human_unchanged_train_pair",
            "has_unresolved_edits":False,"synthetic_group":"No-error","synthetic_method":"intentional_single_oversample_of_verified_unchanged_train_pair",
            "seed":SEED,"source_example_id":row.get("id",""),"source_corpus_base":row.get("source_corpus","")})

    additions=[r for group in added for r in added[group]]
    post_normalization_quarantine=[]
    seen_non_noerror={ws_key(r["text"]) for r in base}
    kept_groups={g:[] for g in added}
    # Canonical punctuation/spacing can collapse inputs that looked distinct
    # before augmentation. Recheck after formatting and remove generated repeats.
    for group in added:
        if group == "No-error":
            continue
        for row in added[group]:
            k=ws_key(row["text"])
            if k in seen_non_noerror:
                post_normalization_quarantine.append({**row,"v2_exclusion_reason":"duplicate_after_output_format_normalization"})
            else:
                kept_groups[group].append(row); seen_non_noerror.add(k)
    # No-error repeats are intentional and unique within that supplement.
    seen_noerror=set()
    for row in added["No-error"]:
        k=ws_key(row["text"])
        if k in seen_noerror or k in {ws_key(r["text"]) for g in added if g!="No-error" for r in kept_groups[g]}:
            post_normalization_quarantine.append({**row,"v2_exclusion_reason":"no_error_repeat_conflicts_with_synthetic_input"})
        else:
            kept_groups["No-error"].append(row); seen_noerror.add(k)
    added=kept_groups
    additions=[r for group in added for r in added[group]]
    final_rows=base+additions
    # Final duplicate/leak audit over both inherited and synthetic rows.
    final_keys=[ws_key(r["text"]) for r in final_rows]
    duplicate_counts=Counter(final_keys)
    intentional_noerror_keys={ws_key(r["text"]) for r in added["No-error"]}
    accidental_duplicates=[k for k,n in duplicate_counts.items() if n>1 and (k not in intentional_noerror_keys or n!=2)]
    if accidental_duplicates:
        raise RuntimeError(f"Accidental duplicate input remained ({len(accidental_duplicates)} keys).")
    final_leaks=[r["id"] for r in final_rows if {key(r["text"]),key(r["corrected_text"])} & protected]
    if final_leaks:
        raise RuntimeError(f"Protected evaluation overlap remains ({len(final_leaks)} rows).")

    write_jsonl(OUT/"gec-train-v2.jsonl",final_rows)
    write_jsonl(OUT/"excluded-reviewed.jsonl",excluded)
    write_jsonl(OUT/"dedup-removed.jsonl",duplicate_ledger)
    write_jsonl(OUT/"conflicting-targets-quarantine.jsonl",conflict_ledger)
    write_jsonl(OUT/"evaluation-overlap-quarantine.jsonl",leakage)
    write_jsonl(OUT/"post-normalization-duplicate-quarantine.jsonl",post_normalization_quarantine)
    with (OUT/"normalization-audit.csv").open("x",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(normalization_audit[0]) if normalization_audit else ["id"]); w.writeheader(); w.writerows(normalization_audit)
    with (OUT/"synthetic-sample-audit.csv").open("x",encoding="utf-8-sig",newline="") as f:
        rows=[]
        for r in additions:
            if r.get("synthetic_group") != "No-error":
                rows.append({"id":r["id"],"group":r["synthetic_group"],"source":r["text"],"target":r["corrected_text"],
                    "errant_type":r["validated_errant_types"][0],"method":r["synthetic_method"],"status":"pending_random_manual_review"})
        fields=list(rows[0]) if rows else ["id"]
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(rows)

    # Random, reproducible, pattern-balanced label audit from the previously
    # extracted examples; retain full source/reference and ERRANT's actual type.
    audit_specs = [("Verb Tense", REPORTS/"tense_detailed_edits.csv"),
                   ("Prepositions", REPORTS/"preposition_detailed_edits.csv"),
                   ("Articles", REPORTS/"article_detailed_edits.csv")]
    audit_rows=[]
    audit_rng=random.Random(SEED+1)
    for group,path in audit_specs:
        with path.open(encoding="utf-8-sig",newline="") as f:
            pool=[r for r in csv.DictReader(f) if r.get("split")=="train"]
        take=audit_rng.sample(pool,min(15,len(pool)))
        for n,r in enumerate(take,1):
            types,edits=error_types(annotator,r["source"],r["corrected_text"])
            audit_rows.append({"sample_id":f"audit:{group.lower().replace(' ','-')}:{n:02d}","group":group,
                "source_id":r.get("id",""),"source":r["source"],"corrected_text":r["corrected_text"],
                "detail_category":r.get("category",""),"expected_errant_group":r.get("error_group",""),
                "actual_errant_types":";".join(types),"aligned_edits":"; ".join(f"{a or '∅'} → {b or '∅'} [{t}]" for a,b,t in edits),
                "review_status":"needs_manual_semantic_review","manual_decision":"","review_notes":""})
    with (OUT/"random_label_audit.csv").open("x",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(audit_rows[0]) if audit_rows else ["sample_id"]);w.writeheader();w.writerows(audit_rows)

    # Report inherited/group counts and exact provenance.
    train_out_hash=sha(OUT/"gec-train-v2.jsonl")
    manifest={"dataset":"gec-dataset-v2","version":"2.0.0","created_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
      "status":"candidate_training_dataset_not_yet_model_trained","seed":SEED,"generator_script_sha256":sha(Path(__file__)),
      "parent":{"directory":str(BASE),"train_file":"gec-train.jsonl","train_sha256":sha(train_path),"dev_file":"gec-dev.jsonl","dev_sha256":sha(dev_path),
        "frozen_files_modified":False,"dev_policy":"reuse v1 dev unchanged; never concatenate into train"},
      "review_input":{"file":str(REVIEW),"sha256":sha(REVIEW),"rows":len(review_rows),"normalization_decisions":sum(r['reviewer_decision']=='normalize' for r in review_rows),
        "excluded_target_error":sum(r['reviewer_decision']=='target_error' for r in review_rows),"excluded_unsuitable":sum(r['reviewer_decision']=='unsuitable_for_GEC' for r in review_rows),
        "valid_keep":sum(r['reviewer_decision']=='valid_keep' for r in review_rows)},
      "policy":{"normalization":"for 516 normalize rows, use canonicalized corrected_text for both input and target, converting whitespace-only pairs to no-edit examples; raw source/target remain in original v1 and normalization-audit.csv",
        "target_error_and_unsuitable":"exclude from v2 train; retain original row and review reason in excluded-reviewed.jsonl",
        "duplicate_inputs":"case-folded NFKC whitespace-collapsed input key (punctuation and token boundaries retained); retain first when targets agree, quarantine all when targets conflict",
      "synthetic_data":"only from unchanged human-labeled TRAIN pairs; one-edit injection; every pair must pass single-edit ERRANT type gate; no dev/test sources or references",
        "no_error":"add 2,000 intentionally oversampled rows drawn from unique unchanged TRAIN pairs; identical source/target; each selected input occurs once in base plus once as a flagged no-error repetition; no evaluation overlap"},
      "counts":{"rows_v1_input":len(raw_rows),"rows_excluded_reviewed":len(excluded),"normalized_rows":len(normalization_audit),"conflict_rows_quarantined":len(conflict_ledger),
        "same_target_duplicate_rows_removed":len(duplicate_ledger),"evaluation_overlap_rows_quarantined":len(leakage),"inherited_rows_kept":len(base),
        "synthetic_added_by_group":{g:len(added[g]) for g in added},"quotas":QUOTAS,"actual_added":len(additions),"final_train_rows":len(final_rows)},
      "quality_checks":{"accidental_duplicate_training_input_count":0,"intentional_no_error_duplicate_rows":sum(r['synthetic_group']=='No-error' for r in additions),"protected_eval_source_or_target_overlap_count":0,"synthetic_examples_single_errant_edit_and_expected_type":True,
        "no_error_examples_identical_input_target":sum(r['text']==r['corrected_text'] and r.get('synthetic_group')=='No-error' for r in additions),
        "base_train_and_dev_original_sha_verified":True,"locked_dev_sha256":sha(dev_path),"protected_evaluation_keys_sha256":sha(BASE/"protected-evaluation-keys.txt"),
        "random_label_audit_sample_count":len(audit_rows),"random_label_audit_manual_review_completed":False},
      "independent_final_test":{"jfleg_test_was_compared_in_prior_model_report":True,"used_in_this_v2_build":False,
        "status":"not_pristine_for_new_model_selection; use a newly curated or otherwise untouched labeled benchmark for final evaluation",
        "reserved_existing_test_hashes":{"jfleg-test.jsonl":prep['prepared_files_sha256']['jfleg-test.jsonl'],"wi2024-test.jsonl":prep['prepared_files_sha256']['wi2024-test.jsonl']},
        "note":"v1 protected evaluation sources/references are excluded from all v2 inputs and targets; this build does not inspect test labels or run model evaluation"},
      "files":{}}
    for p in sorted(OUT.iterdir()):
        if p.is_file() and p.name not in {"manifest.json","build_summary.json"}:
            manifest["files"][p.name]={"sha256":sha(p),"bytes":p.stat().st_size}
    with (OUT/"manifest.json").open("x",encoding="utf-8") as f: json.dump(manifest,f,ensure_ascii=False,indent=2)
    summary={"status":"completed","output":str(OUT),"counts":manifest["counts"],"quality_checks":manifest["quality_checks"],"synthetic_rejects":dict(rejects),"attempts":dict(attempt_counts),"paragraph_tense_examples":paragraph_supplement_count,"train_sha256":train_out_hash}
    with (OUT/"build_summary.json").open("x",encoding="utf-8") as f: json.dump(summary,f,ensure_ascii=False,indent=2)
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
