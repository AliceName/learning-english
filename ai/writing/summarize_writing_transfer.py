"""Report aggregate diagnostics only. All sources here are historical, not a blind test."""
from collections import Counter, defaultdict
from math import ceil
from random import Random
from statistics import mean
import json
import unicodedata

from audit_cefr_transfer import BANDS, INSTALLED, OUT, PINS, ROOT, SCALE, SOURCE, WORK, digest, inputs, lines, load

EDGE = WORK / "gector-jfleg-qwen-installed-20261212"
BEA = WORK / "author-tuning-90-20261210"
V8 = WORK / "target90-20261210"
ARCHIVE = WORK / "gector-jfleg-target-20261212/final-measurement"
BASE = WORK / "languagetool-spell-det-20261210/baseline"
REPORT = ROOT.parents[1] / "reports/kiem-dinh-writing-2026-12-12.json"


def prf(tp, fp, fn):
    return dict(tp=tp, fp=fp, fn=fn, precision=tp / max(1, tp + fp), recall=tp / max(1, tp + fn),
                f05=5 * tp / max(1, 5 * tp + 4 * fp + fn), f1=2 * tp / max(1, 2 * tp + fp + fn))


def metrics(gold, pred):
    pairs = Counter(zip(gold, pred, strict=True))
    by = {}
    for label in sorted(set(gold)):
        tp = pairs[label, label]
        by[label] = prf(tp, pred.count(label) - tp, gold.count(label) - tp)
    return dict(n=len(gold), correct=sum(s["tp"] for s in by.values()), by_label=by,
                macro={k: mean(s[k] for s in by.values()) for k in ("precision", "recall", "f05", "f1")})


def installed_rows():
    comparison = load(EDGE / "comparison.json")
    for name, sha in comparison["evidence_sha256"].items():
        assert digest(EDGE / name) == sha
    api = {r["submission"]: r["value"] for r in load(EDGE / "calibrated-api.json")}
    linked = {r["id"]: api[r["submission"]] for batch in lines(EDGE / "calibrated-browser.jsonl") for r in batch}
    assert len(linked) == len(api) == 29
    config = load(ROOT / "model-defaults.json")["approvedProfile"]
    bundle = ROOT / config["bundle"]
    assert digest(bundle / "manifest.json") == config["manifestSha256"]
    sha = load(bundle / "manifest.json")["binaries"]
    for v in linked.values():
        assert v["provenance"]["cefrAdapterSha256"] == PINS["installed"][1]
        assert v["provenance"]["gecModelSha256"] == sha["gector/model.safetensors"]
        assert v["feedback"]["modelSha256"] == sha["qwen/Qwen3.5-4B-Q4_K_M.gguf"]
        assert v["feedback"]["promptVersion"] == "vi-rubric-evidence-verified-v8"
    return linked


def normalized(row):
    return " ".join(unicodedata.normalize("NFKC", row["text"]).casefold().split())


def paired_writers(group, gold, installed, large):
    """Resample W&I writers jointly across both predictions, keeping all their essays."""
    authors = defaultdict(list)
    for row, y, a, b in zip(group, gold, installed, large, strict=True):
        authors[row["user_id"]].append(int(b == y) - int(a == y))
    blocks = [(sum(ds), len(ds)) for ds in authors.values()]
    rng = Random(42)
    boot = []
    for _ in range(10000):
        change, count = zip(*rng.choices(blocks, k=len(blocks)), strict=True)
        boot.append(sum(change) / sum(count))
    boot.sort()
    return dict(n=len(blocks), improved=sum(d > 0 for d, _ in blocks),
                declined=sum(d < 0 for d, _ in blocks), delta_95=[boot[249], boot[9749]])


def cefr(sets, edge):
    train_path = ROOT / "data/prepared/cefr-train.jsonl"
    dev_path = ROOT / "data/prepared/cefr-dev.jsonl"
    run = load(INSTALLED / "run.json")
    assert digest(train_path) == run["data_sha256"]["train"] and digest(dev_path) == run["data_sha256"]["dev"]
    train, dev = lines(train_path), {r["id"]: r for r in lines(dev_path)}
    large_path = SCALE / "cefr-large.private.jsonl"
    assert digest(large_path) == load(SCALE / "cefr-scale-data.json")["cohorts"]["large"]["sha256"]
    large = lines(large_path)
    prompt_counts = defaultdict(Counter)
    for r in train:
        prompt_counts[r["prompt_id"]][r["cefr"]] += 1
    wi = sets["wi504"]
    assert all(dev[r["id"]]["text"] == r["text"] == edge[r["id"]]["originalText"] for r in sets["viet29"])
    assert {r["id"] for r in sets["viet29"]} == edge.keys()
    texts = [normalized(r) for k, rows in sets.items() if k != "viet29" for r in rows]
    assert len(texts) == len(set(texts)) == 2127
    report = dict(unique_main=len(texts), train_text_overlap={name: len(set(texts) & set(map(normalized, source)))
                  for name, source in [("installed_pool", train), ("large", large)]},
                  installed_train=run["tokenization"]["train"]["labels"], installed_dev=run["tokenization"]["dev"]["labels"],
                  shared_wi_prompts=len(set(prompt_counts) & {r["prompt_id"] for r in wi}),
                  shared_wi_writers=len({r["user_id"] for r in train} & {r["user_id"] for r in wi}),
                  installed_pool_inside_large=len({r["id"] for r in train} & {r["id"] for r in large}),
                  weights={name: pin for name, (_, pin) in PINS.items()}, slices={}, inference={})
    rows = [r for group in sets.values() for r in group]
    predictions = {}
    for arm, (_, pin) in PINS.items():
        f = OUT / f"{arm}.private.json"
        d = load(f)
        assert d["adapter"] == pin and d["arm"] == arm and d["sources"] == {k: v[1] for k, v in SOURCE.items()}
        assert d["script"] == digest(ROOT / "audit_cefr_transfer.py")
        assert [r["id"] for r in d["records"]] == [r["id"] for r in rows]
        report["inference"][arm] = {k: v for k, v in d.items() if k != "records"} | {"output_sha": digest(f)}
        predictions[arm] = {r["id"]: r for r in d["records"]}
    assert len({tuple(r["tokens"] for r in records.values()) for records in predictions.values()}) == 1
    test_ids = {r["id"] for r in load(SOURCE["viet29"][0])["essays"] if r["split"] == "test"}
    za, ext = sets["zaebuc689"], sets["external934"]
    assert all(BANDS[round(mean(BANDS.index(x) for x in r["raters"]))] == r["band"] for r in za)
    groups = dict(sets, main2127=wi + ext + za, viet52=[r for r in wi if r["id"] in test_ids],
                  celva=[r for r in ext if r["rubric_source"].startswith("celva")],
                  kupa=[r for r in ext if r["rubric_source"] == "kupa"],
                  unanimous=[r for r in za if len(set(r["raters"])) == 1],
                  w1=[r for r in za if r["set"] == "w1"], w2=[r for r in za if r["set"] == "w2"])
    saved = load(WORK / "cefr-fresh-20261210/baseline.json")
    assert saved["model_sha256"] == PINS["installed"][1] and saved["cohort_sha256"] == SOURCE["zaebuc689"][1]
    za_cpu = {r["id"]: r["prediction"] for r in saved["predictions"]}
    for name, group in groups.items():
        gold = [r.get("cefr") or r["band"] for r in group]
        ids = [r["id"] for r in group]
        long = [predictions["installed"][i]["tokens"] > 512 for i in ids]
        result = dict(n=len(group), over_limit=sum(long), support=Counter(gold), majority_count=max(Counter(gold).values()))
        if name in ("wi504", "viet29", "viet52"):
            original = [dev[i] for i in ids] if name == "viet29" else group
            result["writers"] = len({r["user_id"] for r in original})
            prompts = [r["prompt_id"] for r in original]
            assert all(p in prompt_counts for p in prompts)
            # The entire 4,040-row training pool, before the tokenizer length exclusion. Ties use CEFR order.
            result["prompt_only_correct"] = sum(max(BANDS, key=prompt_counts[p].__getitem__) == y
                                                for p, y in zip(prompts, gold, strict=True))
        preds = {}
        for arm in predictions:
            probs = [predictions[arm][i]["probabilities"] for i in ids]
            ranks = [sorted(range(6), key=p.__getitem__, reverse=True) for p in probs]
            guess = [BANDS[x[0]] for x in ranks]
            preds[arm] = guess
            limited = ["failed" if t else b for t, b in zip(long, guess, strict=True)]
            full = metrics(gold, guess)
            distances = [BANDS.index(b) - BANDS.index(a) for a, b in zip(gold, guess, strict=True)]
            full.update(severe=sum(abs(d) >= 2 for d in distances), over=sum(d > 0 for d in distances),
                        under=sum(d < 0 for d in distances), high_confidence=sum(max(p) >= .9 for p in probs),
                        high_confidence_wrong=sum(max(p) >= .9 and d != 0 for p, d in zip(probs, distances, strict=True)),
                        top2=sum(BANDS.index(y) in x[:2] for y, x in zip(gold, ranks, strict=True)),
                        long_correct=sum(t and d == 0 for t, d in zip(long, distances, strict=True)))
            short = [d for d, t in zip(distances, long, strict=True) if not t]
            limited_stats = metrics(gold, limited)
            limited_stats.update(under=sum(d < 0 for d in short), over=sum(d > 0 for d in short),
                                 severe=sum(abs(d) >= 2 for d in short))
            result[arm] = dict(full=full, limited=limited_stats)
            if name == "zaebuc689":
                result[arm]["individual_raters_full_correct"] = [
                    sum(y == r["raters"][j] for y, r in zip(guess, group, strict=True)) for j in range(3)]
            if name == "viet29" and arm == "installed":
                result["matches_cpu_edge"] = sum(edge[i]["cefrLevel"] == b for i, b in zip(ids, limited, strict=True))
            if name == "zaebuc689" and arm == "installed":
                result["matches_cpu_za"] = sum(za_cpu[i] == b for i, b in zip(ids, limited, strict=True))
        for arm in ("installed", "parent"):
            pairs = Counter((a == y, b == y) for a, b, y in zip(preds[arm], preds["large"], gold, strict=True))
            result[arm + "_to_large_full"] = dict(fixed=pairs[False, True], lost=pairs[True, False])
        if name == "wi504":
            result["bootstrap_full"] = paired_writers(group, gold, preds["installed"], preds["large"])
        report["slices"][name] = result
    return report


def m2(path, single=True):
    result = []
    for block in path.read_text(encoding="utf-8-sig").strip().split("\n\n"):
        source, *annotations = block.splitlines()
        assert source.startswith("S ")
        edits = {}
        clean = True
        for line in annotations:
            span, cat, change, *fields = line.split("|||")
            if single:
                assert fields[-1] == "0"
            if cat != "noop":
                clean = False
            if cat not in ("noop", "UNK"):
                key = (span, change)
                assert not single or key not in edits
                edits[key] = cat
        result.append((source, edits, clean))
    return result


def coverage(target, paths):
    # Exact ERRANT spans and replacements, one reference only. Never select edits for deployment.
    hits = Counter()
    required = Counter()
    for (source, refs, _), *proposals in zip(target, *paths, strict=True):
        assert all(x[0] == source for x in proposals)
        union = set().union(*(x[1].keys() for x in proposals))
        spans = {s for s, _ in union}
        for key, cat in refs.items():
            hits["matched" if key in union else "wrong_replacement" if key[0] in spans else "absent_span"] += 1
            if key not in union:
                required[cat] += 1
    total = sum(hits.values())
    m = hits["matched"]
    return dict(n=len(target), total=total, arms=len(paths), **hits,
                recall_ceiling=m / total, optimistic_f05=5 * m / (4 * m + total),
                min_more_matches_at_perfect_precision=ceil(9 * total / 14) - m,
                unmatched_by_type=required)


def gec():
    results = {}
    target = m2(BEA / "reporting.gold.m2")
    positions = set(load(BEA / "gec-protocol.json")["selection_indices"])
    paths = [m2(p) for p in [BEA / "reporting-base.m2", BEA / "reporting-lr-3e-05.m2",
                            SCALE / "reporting-pilot.m2", SCALE / "reporting-large.m2"]]
    for threshold in ("0.5", "0.7"):
        paths.append([r for i, r in enumerate(m2(V8 / f"bea-dev-{threshold}.m2")) if i not in positions])
    base = coverage(target, paths[:1])
    assert (base["n"], base["matched"], base["total"]) == (3872, 2641, 6721)
    results["bea_dev_reporting"] = dict(base=base, pool=coverage(target, paths))
    summary = load(ARCHIVE / "summary.json")["results"]
    for name, folder in (("viet", BASE / "viet"), ("jfleg", BASE / "jfleg"), ("fce", WORK / "gector-targeted-20261210/fce")):
        ref = folder / "reference.m2"
        candidate = ARCHIVE / f"{name}-candidate.m2"
        record = summary[name]
        assert digest(ref) == record["inputs"]["reference.m2"] and digest(candidate) == record["files"][candidate.name]
        gold = m2(ref, single=name != "jfleg")
        proposed = m2(candidate)
        assert len(gold) == len(proposed) == record["n"]
        assert all(a[0] == b[0] for a, b in zip(gold, proposed, strict=True))
        clean = sum(a[2] for a in gold)
        assert clean == record["safety"]["clean_count"]
        result = dict(n=len(gold), all=record["measurements"]["candidate"]["all"], clean=clean,
                      changed_clean=sum(a[2] and bool(b[1]) for a, b in zip(gold, proposed, strict=True)),
                      newly_changed_clean=record["safety"]["new_edits_in_clean"])
        if name == "viet":
            archive = load(BEA / "gec-oracle-viet-expanded.json")
            earlier = [m2(WORK / p) for p in archive["sources"]]
            assert coverage(gold, earlier)["matched"] == archive["matched"]
            earlier.extend(m2(SCALE / f"gec-viet-{arm}/hyp-candidate-raw.m2") for arm in ("pilot", "large"))
            result["pool_including_approved"] = coverage(gold, [*earlier, proposed])
        results[name] = result
    return results


def rubric(pairs):
    gold, pred = zip(*pairs, strict=True)
    return metrics(gold, pred) | dict(always_met=gold.count("met"), not_met=len(gold) - gold.count("met"),
        false_met=sum(a != "met" and b == "met" for a, b in pairs),
        missing_to_met=pairs.count(("missing", "met")), partial_to_met=pairs.count(("partial", "met")),
        false_downgrade=sum(a == "met" and b != "met" for a, b in pairs))


def qwen(edge):
    labels = load(WORK / "qwen-local-coverage-labels-v1.json")
    assert labels["dataset_sha256"] == SOURCE["viet29"][1]
    assert digest(WORK / "qwen-local-coverage-labels-v1.json") == load(V8 / "qwen-v8.json")["labels_sha256"]
    tasks = {r["id"]: r["requirements"] for r in load(SOURCE["viet29"][0])["essays"] if r["split"] == "dev"}
    stored = load(V8 / "qwen-v8-rows.json")
    prior = {r["id"]: r for r in stored if r["group"] == "viet29"}
    changes = Counter(scored=0, unscored=0)
    scored = []
    all_status = []
    for key, api in edge.items():
        assert api["feedback"]["status"] == "ready"
        assert tasks[key] == [r["requirement"] for r in api["feedback"]["taskCoverage"]]
        actual = [r["status"] for r in api["feedback"]["taskCoverage"]]
        expected = labels["labels"][key]
        assert prior[key]["expected"] == expected
        for y, old, new in zip(expected, prior[key]["actual"], actual, strict=True):
            if old != new:
                changes["unscored" if y is None else "scored"] += 1
        all_status.extend(zip(expected, actual, strict=True))
        scored.extend((a, b) for a, b in zip(expected, actual, strict=True) if a is not None)
    assert len(scored) == 59 and len(all_status) == 64
    report = dict(viet29=rubric(scored), excluded=len(all_status) - len(scored),
                  historical_v8_to_edge_changes=changes)
    for group in ("synthetic", "fresh"):
        rows = [r for r in stored if r["group"] == group]
        assert all(r["http"] == 200 and r["status"] == "ready" for r in rows)
        report[group] = rubric([(a, b) for r in rows for a, b in zip(r["expected"], r["actual"], strict=True)])
    for name, stats in load(V8 / "qwen-v8.json")["scores"].items():
        assert (stats["correct"], stats["n"]) == (report[name]["correct"], report[name]["n"])
    report["other_variants"] = {}
    for variant in ("criteria", "author"):
        rows = load(V8 / f"qwen-{variant}-rows.json")
        assert [(r["id"], r["group"], r["expected"]) for r in rows] == [
            (r["id"], r["group"], r["expected"]) for r in stored]
        assert all(r["http"] == 200 and r["status"] == "ready" for r in rows)
        report["other_variants"][variant] = {
            group: rubric([(a, b) for r in rows if r["group"] == group
                           for a, b in zip(r["expected"], r["actual"], strict=True) if a is not None])
            for group in ("synthetic", "fresh", "viet29")}
    exam = load(BEA / "qwen-examiner-results.json")["arms"]["v8"]["rows"]
    assert all(r["status"] == "ready" for r in exam)
    report["cambridge_b1_mapped"] = rubric([(r["expected"], r["predicted"]) for r in exam])
    return report


def main():
    if not __debug__:
        raise RuntimeError("Enable input checks")
    edge = installed_rows()
    results = dict(scope="Historical diagnostics only. No blind release decision.",
                   config_sha256=digest(ROOT / "model-defaults.json"),
                   cefr=cefr(inputs(), edge), gec=gec(), qwen=qwen(edge))
    audit_paths = [
        BEA / "reporting.gold.m2", BEA / "reporting-base.m2", BEA / "reporting-lr-3e-05.m2",
        BEA / "gec-protocol.json", SCALE / "reporting-pilot.m2", SCALE / "reporting-large.m2",
        V8 / "bea-dev-0.5.m2", V8 / "bea-dev-0.7.m2", ARCHIVE / "summary.json",
        WORK / "qwen-local-coverage-labels-v1.json", BEA / "qwen-examiner-results.json",
        EDGE / "comparison.json", *(V8 / f"qwen-{v}-rows.json" for v in ("author", "criteria", "v8")),
        *(WORK / p for p in load(BEA / "gec-oracle-viet-expanded.json")["sources"]),
        *(SCALE / f"gec-viet-{arm}/hyp-candidate-raw.m2" for arm in ("pilot", "large"))]
    results["audit_inputs_sha256"] = {p.relative_to(WORK).as_posix(): digest(p) for p in audit_paths}
    REPORT.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(REPORT)


if __name__ == "__main__":
    main()
