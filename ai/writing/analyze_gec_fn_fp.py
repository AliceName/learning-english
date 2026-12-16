"""Extract per-edit ERRANT false negatives/positives from a saved diagnostic run."""
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_DIAGNOSTIC = ROOT.parent.parent / "reports" / "gec-decoding-experiments-20261121" / "EXP-D0"
DEFAULT_DEV = ROOT / ".cache" / "prepared" / "wi2024-bea2019-20261117-v1" / "gec-dev.jsonl"
DEFAULT_OUT = ROOT.parent.parent / "reports" / "gec-data-analysis-20261121"


def parse_m2(path):
    blocks = Path(path).read_text(encoding="utf-8").strip().split("\n\n")
    result = []
    for block in blocks:
        lines = block.splitlines()
        source = lines[0][2:].split() if lines and lines[0].startswith("S ") else []
        edits = {}
        for line in lines[1:]:
            if not line.startswith("A "):
                continue
            fields = line[2:].split("|||")
            if len(fields) < 4 or fields[1] == "noop":
                continue
            start, end = map(int, fields[0].split()[:2])
            # M2 stores type before correction: span|||type|||correction|||...
            key = (start, end, fields[2])
            edits.setdefault(key, []).append(fields[1])
        result.append((source, edits))
    return result


def intersects(a, b):
    # Insertion spans are points; regular spans are half-open token intervals.
    if a[0] == a[1] and b[0] == b[1]:
        return a[0] == b[0]
    if a[0] == a[1]:
        return b[0] <= a[0] <= b[1]
    if b[0] == b[1]:
        return a[0] <= b[0] <= a[1]
    return max(a[0], b[0]) < min(a[1], b[1])


def describe_span(tokens, start, end):
    left, right = max(0, start - 3), min(len(tokens), max(end, start + 1) + 3)
    context = " ".join(tokens[left:right])
    span = " ".join(tokens[start:end]) if end > start else f"<INSERT at token {start}>"
    return span, context


def write_csv(path, rows, fields):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main():
    DEFAULT_OUT.mkdir(parents=True, exist_ok=True)
    predictions = [json.loads(line) for line in (DEFAULT_DIAGNOSTIC / "predictions.jsonl").read_text(encoding="utf-8").splitlines() if line]
    references = parse_m2(DEFAULT_DIAGNOSTIC / "reference.m2")
    hypotheses = parse_m2(DEFAULT_DIAGNOSTIC / "hypothesis.m2")
    if not (len(predictions) == len(references) == len(hypotheses)):
        raise ValueError("Predictions and M2 files have different sentence counts")
    needed = {row["id"] for row in predictions}
    metadata = {}
    with DEFAULT_DEV.open(encoding="utf-8-sig") as stream:
        for line in stream:
            row = json.loads(line)
            if row["id"] in needed:
                metadata[row["id"]] = row
    if needed - metadata.keys():
        raise ValueError("Some diagnostic sentence IDs are absent from dev metadata")

    false_negatives, false_positives = [], []
    type_counts = {"FN": Counter(), "FP": Counter()}
    tp = fp = fn = 0
    for prediction, (tokens, ref_edits), (_, hyp_edits) in zip(predictions, references, hypotheses, strict=True):
        meta = metadata[prediction["id"]]
        ref_keys, hyp_keys = set(ref_edits), set(hyp_edits)
        matched = ref_keys & hyp_keys
        tp += sum(len(ref_edits[key]) for key in matched)
        for key in hyp_keys - ref_keys:
            start, end, correction = key
            span, context = describe_span(tokens, start, end)
            overlapping = [(k, types) for k, types in ref_edits.items() if intersects((start, end), k[:2])]
            for error_type in hyp_edits[key]:
                fp += 1
                type_counts["FP"][error_type] += 1
                false_positives.append({
                    "id": prediction["id"], "dataset_source": meta.get("source_corpus", "unknown"),
                    "label_source": meta.get("label_source", "unknown"), "source": prediction["original"],
                    "reference": prediction["reference"], "prediction": prediction["prediction"],
                    "error_type": error_type, "error_span_tokens": f"{start}:{end}",
                    "error_span": span, "source_context": context, "predicted_correction": correction,
                    "overlapping_reference_types": ";".join(sorted({t for _, ts in overlapping for t in ts})),
                    "overlapping_reference_corrections": " || ".join(k[2] for k, _ in overlapping),
                    "valid_alternative_possible": bool(overlapping), "manual_review_status": "unreviewed",
                    "fp_interpretation": "ERRANT mismatch; may be an invalid edit or a valid alternative to the single reference",
                })
        for key in ref_keys - hyp_keys:
            start, end, correction = key
            span, context = describe_span(tokens, start, end)
            related = [(k, types) for k, types in hyp_edits.items() if intersects((start, end), k[:2])]
            action = "no_change" if " ".join(prediction["original"].split()) == " ".join(prediction["prediction"].split()) else "changed_sentence_but_this_edit_not_matched"
            for error_type in ref_edits[key]:
                fn += 1
                type_counts["FN"][error_type] += 1
                false_negatives.append({
                    "id": prediction["id"], "dataset_source": meta.get("source_corpus", "unknown"),
                    "label_source": meta.get("label_source", "unknown"), "source": prediction["original"],
                    "reference": prediction["reference"], "prediction": prediction["prediction"],
                    "error_type": error_type, "error_span_tokens": f"{start}:{end}",
                    "error_span": span, "source_context": context, "reference_correction": correction,
                    "model_action": action,
                    "related_prediction_types": ";".join(sorted({t for _, ts in related for t in ts})),
                    "related_prediction_corrections": " || ".join(k[2] for k, _ in related),
                    "cause_hypothesis": "unassessed",
                    "cause_review_options": "no_similar_train_data;not_learned_or_not_retrieved;long_context;low_quality_pair;multiple_valid_corrections;other",
                })

    if (tp, fp, fn) != (23, 20, 336):
        raise ValueError(f"Per-edit extraction does not reconcile with saved ERRANT result: {(tp, fp, fn)} != (23,20,336)")
    fn_fields = ["id", "dataset_source", "label_source", "source", "reference", "prediction", "error_type",
                 "error_span_tokens", "error_span", "source_context", "reference_correction", "model_action",
                 "related_prediction_types", "related_prediction_corrections", "cause_hypothesis", "cause_review_options"]
    fp_fields = ["id", "dataset_source", "label_source", "source", "reference", "prediction", "error_type",
                 "error_span_tokens", "error_span", "source_context", "predicted_correction", "overlapping_reference_types",
                 "overlapping_reference_corrections", "valid_alternative_possible", "manual_review_status", "fp_interpretation"]
    write_csv(DEFAULT_OUT / "fn_cases.csv", false_negatives, fn_fields)
    write_csv(DEFAULT_OUT / "fp_cases.csv", false_positives, fp_fields)
    summary = {"kind": "per_edit_errant_mismatch_extract_from_b_greedy_balanced_dev_diagnostic",
        "sample_sentences": len(predictions), "tp": tp, "fp": fp, "fn": fn,
        "false_negative_type_counts": dict(type_counts["FN"].most_common()),
        "false_positive_type_counts": dict(type_counts["FP"].most_common()),
        "manual_cause_classification_complete": False,
        "limitations": ["ERRANT mismatches to a single reference are candidates, not proof that an output is grammatically wrong.",
                        "Cause hypotheses are deliberately unassessed; a reviewer should check train examples and context.",
                        "This is the previously used balanced dev diagnostic, not an independent test."],
        "outputs": {"fn": "fn_cases.csv", "fp": "fp_cases.csv"}}
    (DEFAULT_OUT / "fn_fp_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({"sentences": len(predictions), "TP": tp, "FP": fp, "FN": fn,
                      "fn_types": summary["false_negative_type_counts"],
                      "fp_types": summary["false_positive_type_counts"]}, indent=2))


if __name__ == "__main__":
    main()
