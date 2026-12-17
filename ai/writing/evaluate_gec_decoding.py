"""Compare fixed decoding strategies for a completed candidate GEC adapter on one shared dev sample."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("DISABLE_SAFETENSORS_CONVERSION", "true")

from data import read_jsonl, validate_splits
from gec_evaluation import ERRANT_PROTOCOL, m2_block, sample_dev
from training_state import validate_loadable_run


EXPERIMENTS = [
    {"id": "EXP-D0", "name": "Greedy baseline", "kwargs": {"num_beams": 1}},
    {"id": "EXP-D1", "name": "Beam search 2", "kwargs": {"num_beams": 2, "length_penalty": 1.0}},
    {"id": "EXP-D2", "name": "Beam search 4", "kwargs": {"num_beams": 4, "length_penalty": 1.0}},
    {"id": "EXP-D3", "name": "Beam 4 + length penalty 1.2", "kwargs": {"num_beams": 4, "length_penalty": 1.2}},
    {"id": "EXP-D4", "name": "Beam 4 + repetition penalty 1.1", "kwargs": {"num_beams": 4, "length_penalty": 1.0,
                                                                                 "repetition_penalty": 1.1}},
]


def f_scores(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f05_den = 1.25 * tp + fp + 0.25 * fn
    f1_den = 2 * tp + fp + fn
    return {"precision": precision, "recall": recall,
            "f05": 1.25 * tp / f05_den if f05_den else 0.0,
            "f1": 2 * tp / f1_den if f1_den else 0.0,
            "tp": tp, "fp": fp, "fn": fn}


def run_errant(reference, hypothesis, outdir):
    reference_path, hypothesis_path = outdir / "reference.m2", outdir / "hypothesis.m2"
    reference_path.write_text("".join(reference), encoding="utf-8")
    hypothesis_path.write_text("".join(hypothesis), encoding="utf-8")
    result = subprocess.run([sys.executable, "-m", "errant.commands.compare_m2", "-hyp", str(hypothesis_path),
                             "-ref", str(reference_path), "-cat", "3"],
                            capture_output=True, text=True, encoding="utf-8", check=True)
    (outdir / "errant-categories.txt").write_text(result.stdout, encoding="utf-8")
    category_rows, overall = {}, None
    lines = result.stdout.splitlines()
    for index, line in enumerate(lines):
        parts = line.split()
        if parts and parts[0] == "Category" and index + 1 < len(lines):
            for row in lines[index + 1:]:
                values = row.split()
                if not values or values[0].startswith("==="):
                    break
                if len(values) >= 7 and re.fullmatch(r"[MRU](?::[A-Z]+)+", values[0]):
                    category_rows[values[0]] = {"tp": int(values[1]), "fp": int(values[2]), "fn": int(values[3]),
                                                "precision": float(values[4]), "recall": float(values[5]),
                                                "f05": float(values[6])}
        if parts[:6] == ["TP", "FP", "FN", "Prec", "Rec", "F0.5"] and index + 1 < len(lines):
            values = lines[index + 1].split()
            overall = f_scores(*map(int, values[:3]))
    if overall is None:
        raise ValueError("ERRANT aggregate score row was not found")

    category_groups = {
        "verb_tense": ("VERB:TENSE",), "articles": ("DET",), "prepositions": ("PREP",),
        "subject_verb_agreement": ("VERB:SVA",), "verb_form": ("VERB:FORM",),
        "singular_plural": ("NOUN:NUM",),
    }
    grouped = {}
    for name, suffixes in category_groups.items():
        rows = [row for key, row in category_rows.items() if any(key.endswith(suffix) for suffix in suffixes)]
        grouped[name] = f_scores(sum(x["tp"] for x in rows), sum(x["fp"] for x in rows), sum(x["fn"] for x in rows))
    return overall, category_rows, grouped


def evaluate_one(model, tokenizer, groups, experiment, device, max_new_tokens, batch_size, errant, output, seed):
    import torch
    output.mkdir(parents=True, exist_ok=False)
    originals, predictions, refs, hyps = [], [], [], []
    group_stats = {}
    all_rows = [row for name in ("requires_edit", "already_correct") for row in groups[name]]
    expected = [row["id"] for row in all_rows]
    started = time.monotonic()
    for name in ("requires_edit", "already_correct"):
        examples = groups[name]
        generated_count = unchanged = exact = incomplete = 0
        for start in range(0, len(examples), batch_size):
            batch = examples[start:start + batch_size]
            inputs = tokenizer([row["text"] for row in batch], padding=True, return_tensors="pt").to(device)
            with torch.inference_mode(), torch.autocast(device, dtype=torch.bfloat16,
                                                        enabled=device == "cuda" and model.dtype == torch.bfloat16):
                generated = model.generate(**inputs, do_sample=False, use_cache=True,
                                           max_new_tokens=max_new_tokens, **experiment["kwargs"])
            for row, ids in zip(batch, generated, strict=True):
                candidate = " ".join(tokenizer.decode(ids, skip_special_tokens=True).split())
                is_complete = tokenizer.eos_token_id in ids.tolist()
                incomplete += not is_complete
                if not is_complete or not candidate:
                    candidate = " ".join(row["text"].split())
                source, reference = " ".join(row["text"].split()), " ".join(row["corrected_text"].split())
                unchanged += candidate == source
                exact += candidate == reference
                originals.append(row)
                predictions.append(candidate)
                refs.append(m2_block(errant, row["text"], row["corrected_text"]))
                hyps.append(m2_block(errant, row["text"], candidate))
                generated_count += 1
        group_stats[name] = {"n": len(examples), "generated": generated_count,
                             "unchanged": unchanged, "exact_reference_match": exact,
                             "incomplete_generation": incomplete}
        print(json.dumps({"experiment": experiment["id"], "group": name, "done": generated_count,
                          "total": len(examples), "seconds": round(time.monotonic() - started, 1)}), flush=True)

    (output / "predictions.jsonl").write_text("".join(json.dumps({"id": row["id"], "original": row["text"],
        "reference": row["corrected_text"], "prediction": prediction}, ensure_ascii=False) + "\n"
        for row, prediction in zip(originals, predictions, strict=True)), encoding="utf-8")
    overall, categories, grouped_categories = run_errant(refs, hyps, output)
    normalized_pairs = [" ".join(r["text"].split()) == " ".join(p.split()) for r, p in zip(originals, predictions, strict=True)]
    output_report = {
        "id": experiment["id"], "name": experiment["name"], "generation_kwargs": experiment["kwargs"],
        "sample_count": len(originals), "groups": group_stats, "metrics": overall,
        "no_edit_accuracy": group_stats["already_correct"]["unchanged"] / group_stats["already_correct"]["n"],
        "sentence_level_accuracy": sum(" ".join(r["corrected_text"].split()) == p
                                        for r, p in zip(originals, predictions, strict=True)) / len(originals),
        "incomplete_generations": sum(x["incomplete_generation"] for x in group_stats.values()),
        "categories": grouped_categories, "errant_categories": categories,
        "sample_ids": expected, "runtime_seconds": round(time.monotonic() - started, 2),
        "generation": {"do_sample": False, "max_new_tokens": max_new_tokens,
                       "fallback": "retain source for empty or incomplete generation"},
        "postprocessing": {"application_guards": False, "tense_rules": False},
    }
    (output / "report.json").write_text(json.dumps(output_report, indent=2), encoding="utf-8")
    del originals, predictions, refs, hyps
    if device == "cuda":
        torch.cuda.empty_cache()
    return output_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--per-group", type=int, default=128)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    args = parser.parse_args()
    if args.output.joinpath("comparison.json").exists():
        raise FileExistsError("Comparison output already exists; refusing to overwrite it")
    manifest = validate_loadable_run(args.run, "gec")
    import torch
    import errant
    from peft import PeftModel
    from transformers import AutoTokenizer
    from modeling import load_base
    if args.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA was requested but is unavailable")
    if args.device == "cpu":
        torch.set_num_threads(2)
    dtype = torch.bfloat16 if args.device == "cuda" and torch.cuda.is_bf16_supported(including_emulation=False) else torch.float32
    tokenizer = AutoTokenizer.from_pretrained(args.run / "best", use_fast=False)
    parts = {"train": read_jsonl(Path(manifest["data_files"]["train"])),
             "dev": read_jsonl(Path(manifest["data_files"]["dev"]))}
    validate_splits(parts, "gec")
    groups = sample_dev(parts["dev"], tokenizer, manifest["max_input_length"], manifest["max_target_length"],
                        args.per_group, seed=args.seed)
    sample_ids = [row["id"] for name in ("requires_edit", "already_correct") for row in groups[name]]
    adapter_hash = manifest["artifact_sha256"]["best/adapter_model.safetensors"]
    args.output.mkdir(parents=True, exist_ok=True)
    base = load_base(manifest["model_id"], "gec", dtype, revision=manifest["base_revision"], device=args.device)
    model = PeftModel.from_pretrained(base, args.run / "best").to(args.device).eval()
    model.config.use_cache = True
    annotator = errant.load("en")
    reports = []
    for experiment in EXPERIMENTS:
        print(json.dumps({"stage": "running", "experiment": experiment["id"], "name": experiment["name"]}), flush=True)
        report = evaluate_one(model, tokenizer, groups, experiment, args.device, manifest["max_target_length"],
                              args.batch_size, annotator, args.output / experiment["id"], args.seed)
        reports.append(report)
    baseline = reports[0]["metrics"]
    for report in reports:
        report["delta_vs_D0"] = {key: report["metrics"][key] - baseline[key]
                                 for key in ("precision", "recall", "f05", "f1")}
    comparison = {
        "kind": "decoding_comparison_on_balanced_training_dev_diagnostic_not_independent_test",
        "run": args.run.name, "base_model": manifest["model_id"], "base_revision": manifest["base_revision"],
        "adapter_sha256": adapter_hash, "data_dev_sha256": manifest["data_sha256"]["dev"],
        "protocol": ERRANT_PROTOCOL, "sample": {"seed": args.seed, "per_group": args.per_group,
            "total": len(sample_ids), "groups": ["requires_edit", "already_correct"],
            "same_sample_all_experiments": True,
            "ids_sha256": hashlib.sha256("\n".join(sample_ids).encode("utf-8")).hexdigest()},
        "limitations": [
            "The 256 cases are a balanced diagnostic sample from training dev, not a full-dev or independent test result.",
            "The candidate checkpoint was selected using this same dev protocol; use results as exploratory decoding evidence.",
            "JFLEG test is not used in these decoding experiments.",
            "Precision/recall/F-scores use ERRANT span-based correction matching; category labels are ERRANT categories.",
        ],
        "error_category_mapping": {"verb_tense": "ERRANT *:VERB:TENSE", "articles": "ERRANT *:DET",
            "prepositions": "ERRANT *:PREP", "subject_verb_agreement": "ERRANT *:VERB:SVA",
            "verb_form": "ERRANT *:VERB:FORM", "singular_plural": "ERRANT *:NOUN:NUM"},
        "experiments": reports,
    }
    (args.output / "comparison.json").write_text(json.dumps(comparison, indent=2), encoding="utf-8")
    lines = [
        "# Thử nghiệm decoding cho adapter B",
        "",
        "## Thiết lập",
        "",
        f"- Model: `{args.run.name}`; adapter SHA-256: `{adapter_hash}`.",
        f"- Cùng {len(sample_ids)} mẫu validation: {args.per_group} câu cần sửa và {args.per_group} câu đã đúng; seed `{args.seed}`.",
        "- Chấm sửa span bằng ERRANT; không áp dụng application guards hoặc luật thì.",
        "- Đây là mẫu chẩn đoán từ training dev, không phải test độc lập. JFLEG test không được dùng.",
        "",
        "## Kết quả tổng thể",
        "",
        "| Thử nghiệm | Phương pháp | Precision | Recall | F0.5 | F1 | TP | FP | FN | No-edit accuracy | Sentence accuracy |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for report in reports:
        m = report["metrics"]
        lines.append(f"| {report['id']} | {report['name']} | {m['precision']:.2%} | {m['recall']:.2%} | {m['f05']:.2%} | {m['f1']:.2%} | {m['tp']} | {m['fp']} | {m['fn']} | {report['no_edit_accuracy']:.2%} | {report['sentence_level_accuracy']:.2%} |")
    lines.extend(["", "## Theo dõi các nhóm lỗi", "",
        "| Thử nghiệm | Nhóm lỗi | Precision | Recall | F0.5 | TP | FP | FN |",
        "|---|---|---:|---:|---:|---:|---:|---:|"])
    for report in reports:
        for category, metrics in report["categories"].items():
            label = category.replace("_", " ").title()
            lines.append(f"| {report['id']} | {label} | {metrics['precision']:.2%} | {metrics['recall']:.2%} | {metrics['f05']:.2%} | {metrics['tp']} | {metrics['fp']} | {metrics['fn']} |")
    lines.extend(["", "## Diễn giải", "",
        "So sánh recall với D0 để xem beam search/điều chỉnh decoding có tìm thêm lỗi hay không; kiểm tra đồng thời precision, F0.5 và no-edit accuracy để phát hiện sửa thừa. D4 dùng `repetition_penalty=1.1`; D3 dùng `length_penalty=1.2`.",
        "", "Chênh lệch nhỏ trên mẫu validation này chỉ có tính thăm dò. Chỉ nên chọn cấu hình nếu lợi ích lặp lại trên bộ bài viết độc lập có nhãn.",
        "", "## Tệp kết quả", "",
        "- `comparison.json`: cấu hình, số đo, hash mẫu và giới hạn đánh giá.",
        "- `EXP-D0` đến `EXP-D4`: dự đoán từng câu, M2 hypothesis/reference, báo cáo ERRANT theo nhóm lỗi.", ""])
    (args.output / "comparison.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"stage": "completed", "comparison": str(args.output / "comparison.json"),
        "results": [{"id": r["id"], **r["metrics"], "no_edit_accuracy": r["no_edit_accuracy"],
                    "sentence_level_accuracy": r["sentence_level_accuracy"]} for r in reports]}, indent=2), flush=True)


if __name__ == "__main__":
    main()
