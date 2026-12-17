"""Offline diagnostic. Measure first-pass proposal coverage, never apply oracle edits."""
import json
import os
from collections import Counter
from pathlib import Path
from time import perf_counter

from summarize_writing_transfer import BEA, SCALE, V8, WORK, digest, load, m2

OUT = WORK / "gector-topk-20261212"
FILES = {
    BEA / "reporting.gold.m2": "9fdc0a2480d6b1d582df9f99d65505953ed05d71795ed9add843382beaaf2b59",
    BEA / "gec-protocol.json": "2de3be18929550a283600863e4f43c1e1ded8192b53815311669d9bf7fb09dd2",
    BEA / "reporting-base.m2": "b4dfd962acccb0cab3e6389ef71ef918e15d31a9a3a686186c36f21b5b001b3d",
    BEA / "reporting-lr-3e-05.m2": "6cf0717aab2f030b548fc4f56700198aa83335e262bc1c9c8baba018dc792b34",
    SCALE / "reporting-pilot.m2": "4e89f803d41c3cd8b5717765752f611cb385399de061e3e3b750c60c18370118",
    SCALE / "reporting-large.m2": "ca181a4ca5e35650bc90147e831322a47cff8683fd725337deb14cc1e82522d2",
    V8 / "bea-dev-0.5.m2": "2ddd5db967eec0991b5688624bbbabcc601219e01d8fba43864cf935ecb9e37a",
    V8 / "bea-dev-0.7.m2": "164367fd82b9bb902ff37ae7945ef0101ed9f175917f3c929d2c9d13acdf8780",
    WORK / "verb-form-vocab.txt": "5906804ec8a1acd8cbfc2918522bf429ce5edded8bbc46ffc2be861d280d3abf",
}
CUTS = [(1, 0), (2, 0), (3, 0), (5, 0), (10, 0), (10, 0.01), (10, 0.05)]
BATCH = 32


def cohort():
    for path, pin in FILES.items():
        if digest(path) != pin:
            raise ValueError(f"Changed input {path.name}")
    selected = set(load(BEA / "gec-protocol.json")["selection_indices"])
    paths = []
    for path in list(FILES)[2:-1]:
        arm = m2(path)
        paths.append([r for i, r in enumerate(arm) if i not in selected] if path.parent == V8 else arm)
    rows = []
    for (s, gold, clean), *arms in zip(m2(BEA / "reporting.gold.m2"), *paths, strict=True):
        if any(source != s for source, *_ in arms):
            raise ValueError("Source order mismatch")
        rows.append((["$START", *s[2:].split(" ")], gold, clean, set().union(*(a[1] for a in arms))))
    if (len(rows), sum(len(g) for _, g, *_ in rows), sum(len(p.intersection(g)) for _, g, _, p in rows)) != (3872, 6721, 3066):
        raise ValueError("Baseline pool changed")
    return rows


def edit(tokens, i, label, converted):
    # Position zero is $START. A single tag is not a retokenized, multi-edit sentence.
    if label.startswith("$APPEND_"):
        return f"A {i} {i}", label[8:]
    if not i or not converted or converted == tokens[i]:
        return None
    if label == "$DELETE":
        return f"A {i-1} {i}", ""
    if label in ("$MERGE_HYPHEN", "$MERGE_SPACE") and i + 1 < len(tokens):
        join = "-" if label == "$MERGE_HYPHEN" else ""
        return f"A {i-1} {i+1}", tokens[i] + join + tokens[i+1]
    if label.startswith(("$TRANSFORM_", "$REPLACE_")):
        return f"A {i-1} {i}", converted
    return None


def predict(rows, model, tokenizer):
    import torch
    from gector.predict import get_word_masks_from_word_ids
    for begin in range(0, len(rows), BATCH):
        src = [r[0] for r in rows[begin:begin+BATCH]]
        batch = tokenizer(src, return_tensors="pt", max_length=model.config.max_length, padding="max_length",
                          truncation=True, is_split_into_words=True, add_special_tokens=not model.config.is_official_model)
        masks = get_word_masks_from_word_ids(batch.word_ids, len(src))
        with torch.inference_mode():
            result = model.predict(batch.input_ids.to(model.device), batch.attention_mask.to(model.device),
                                   torch.tensor(masks, device=model.device), keep_confidence=0, min_error_prob=0)
            prob, ids = result.probability_labels.topk(10, dim=-1)
            ids, prob = ids.tolist(), prob.tolist()
            del result
        for j, tokens in enumerate(src):
            words = {}
            for pos, word in enumerate(batch.word_ids(j)):
                if word is not None and word not in words:
                    words[word] = list(zip(ids[j][pos], prob[j][pos], strict=True))
            if list(words) != list(range(len(words))):
                raise ValueError("Token alignment failed")
            yield list(words.values())
        if begin % (BATCH * 16) == 0:
            print(begin + len(src), flush=True)


def main():
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    rows = cohort()
    from writing_candidate_models import GECTOR_REV, WEIGHTS, load_gector
    import torch
    torch.set_num_threads(4)
    OUT.mkdir(exist_ok=True)
    spec = dict(inputs={p.name: pin for p, pin in FILES.items()}, k_min_probability=CUTS,
                batch=BATCH, weights=WEIGHTS["gector"][1], revision=GECTOR_REV, script=digest(Path(__file__)),
                method="first pass, original positions, one tag, KEEP included, no threshold or guard")
    (OUT / "protocol.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")
    model, tokenizer = load_gector(WORK, "cuda")
    from gector.predict import load_verb_dict, process_token
    encode, decode = load_verb_dict(str(WORK / "verb-form-vocab.txt"))
    stats = {f"{k}@{p}": Counter() for k, p in CUTS}
    extra, missing = Counter(), Counter()
    short = clean_count = 0
    start = perf_counter()
    with (OUT / "ranks.private.jsonl").open("w", encoding="utf-8") as output:
        for (tokens, gold, clean, pool), ranks in zip(rows, predict(rows, model, tokenizer), strict=True):
            output.write(json.dumps(ranks, separators=(",", ":")) + "\n")
            short += len(tokens) > len(ranks)
            clean_count += clean
            edits = []
            for i, ranked in enumerate(ranks):
                for rank, (idx, prob) in enumerate(ranked, 1):
                    label = model.config.id2label[idx]
                    e = edit(tokens, i, label, process_token(tokens[i], label, encode, decode))
                    if e is not None:
                        edits.append((e, rank, prob))
            for k, p in CUTS:
                new = {e for e, rank, prob in edits if rank <= k and prob >= p} - pool
                hits = new.intersection(gold)
                stat = stats[f"{k}@{p}"]
                stat.update(added=len(new), extra_matches=len(hits), clean_exposed=int(clean and bool(new)),
                            clean_additions=len(new) if clean else 0)
                if (k, p) == (10, 0):
                    extra.update(gold[e] for e in hits)
                    missing.update(cat for e, cat in gold.items() if e not in pool and e not in hits)
    report = dict(sentences=len(rows), gold_edits=6721, historic_matches=3066, clean=clean_count,
                  words_omitted_in_sentences=short, stats=stats, extra_by_type=extra, remaining_by_type=missing,
                  elapsed_s=round(perf_counter()-start, 3), gpu_peak_mib=round(torch.cuda.max_memory_reserved()/2**20),
                  protocol_sha256=digest(OUT/"protocol.json"), ranks_sha256=digest(OUT/"ranks.private.jsonl"))
    (OUT / "summary.json").write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print(stats)


if __name__ == "__main__":
    main()
