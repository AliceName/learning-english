"""Evaluate the untuned ByT5 base on the exact balanced dev sample used by two adapters."""
import argparse
import json
import os
import random
from pathlib import Path

from data import read_jsonl, validate_splits
from gec_evaluation import sample_dev, score_model
from training_state import validate_loadable_run

WRITING_ROOT = Path(__file__).resolve().parent
os.environ.setdefault("HF_HOME", str(WRITING_ROOT / ".cache" / "huggingface"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("DISABLE_SAFETENSORS_CONVERSION", "true")


def best_diagnostic(run: Path, manifest: dict) -> dict:
    step = int(manifest["best_checkpoint"].rsplit("-", 1)[-1])
    path = run / "evaluation" / f"metrics-step-{step}.json"
    metric_path = run / "evaluation" / f"step-{step}"
    candidates = sorted((run / "evaluation").glob(f"step-{step}-*"))
    reports = [json.loads((item / "report.json").read_text(encoding="utf-8"))
               for item in candidates if (item / "report.json").is_file()]
    if not reports:
        raise ValueError(f"Missing persisted ERRANT diagnostic for selected checkpoint: {run}")
    report = reports[-1]
    if abs(float(report["metrics"]["f05"]) - float(manifest["best_metric"])) > 1e-12:
        raise ValueError(f"Selected checkpoint metric differs from its saved diagnostic: {run}")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--three-epoch-run", type=Path, required=True)
    parser.add_argument("--four-epoch-run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--per-group", type=int, default=128)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(f"Refusing to overwrite comparison directory: {args.output}")
    a = validate_loadable_run(args.three_epoch_run, "gec")
    b = validate_loadable_run(args.four_epoch_run, "gec")
    for field in ("model_id", "base_revision", "max_input_length", "max_target_length", "data_sha256"):
        if a.get(field) != b.get(field):
            raise ValueError(f"Models differ in comparison provenance field {field}")
    if a["data_sha256"]["dev"] != b["data_sha256"]["dev"]:
        raise ValueError("The two adapters do not share the same dev set")

    import torch
    from transformers import AutoTokenizer
    from modeling import load_base

    if args.device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA was requested but is unavailable")
    if args.device == "cpu":
        torch.set_num_threads(2)
    dtype = torch.bfloat16 if args.device == "cuda" and torch.cuda.is_bf16_supported(including_emulation=False) else torch.float32
    data_path = Path(a["data_files"]["dev"])
    rows = read_jsonl(data_path)
    validate_splits({"train": read_jsonl(Path(a["data_files"]["train"])), "dev": rows}, "gec")
    tokenizer = AutoTokenizer.from_pretrained(args.three_epoch_run / "best", use_fast=False)
    groups = sample_dev(rows, tokenizer, a["max_input_length"], a["max_target_length"], args.per_group, seed=args.seed)
    expected_ids = [row["id"] for name in ("requires_edit", "already_correct") for row in groups[name]]
    report_a = best_diagnostic(args.three_epoch_run, a)
    report_b = best_diagnostic(args.four_epoch_run, b)
    for label, report in (("three-epoch", report_a), ("four-epoch", report_b)):
        if report.get("seed") != args.seed or report.get("sample_ids") != expected_ids:
            raise ValueError(f"{label} diagnostic did not use this exact shared sample")

    args.output.mkdir(parents=True, exist_ok=False)
    base = load_base(a["model_id"], "gec", dtype, revision=a["base_revision"], device=args.device).eval()
    base.config.use_cache = True
    base_report = score_model(base, tokenizer, groups, args.device, dtype, a["max_target_length"],
                              args.batch_size, __import__("errant").load("en"),
                              args.output / "model-c-base", seed=args.seed)

    models = [
        {"label": "A", "name": "ByT5-small + LoRA, 3 epochs", "run": str(args.three_epoch_run),
         "additional_epochs_in_this_run": a["epochs"], "cumulative_epochs": 3,
         "checkpoint": a["best_checkpoint"], "metrics": report_a["metrics"],
         "diagnostic_report": str(next((args.three_epoch_run / "evaluation").glob(
             f"step-{int(a['best_checkpoint'].rsplit('-', 1)[-1])}-*/report.json")))},
        {"label": "B", "name": "ByT5-small + LoRA, 4 epochs cumulative", "run": str(args.four_epoch_run),
         "additional_epochs_in_this_run": b["epochs"], "cumulative_epochs": 4,
         "optimizer_restarted_for_warm_start": True,
         "checkpoint": b["best_checkpoint"], "metrics": report_b["metrics"],
         "diagnostic_report": str(next((args.four_epoch_run / "evaluation").glob(
             f"step-{int(b['best_checkpoint'].rsplit('-', 1)[-1])}-*/report.json")))},
        {"label": "C", "name": "Original ByT5-small base, no fine-tuning", "run": a["model_id"],
         "revision": a["base_revision"], "metrics": base_report["metrics"],
         "diagnostic_report": str(args.output / "model-c-base" / "report.json")},
    ]
    baseline_f05 = float(models[0]["metrics"]["f05"])
    for model in models:
        model["delta_f05_vs_A"] = float(model["metrics"]["f05"]) - baseline_f05
    summary = {
        "kind": "three_way_balanced_training_dev_diagnostic_not_independent_test",
        "scoring_protocol": base_report["scoring_protocol"],
        "sample": {"seed": args.seed, "per_group": args.per_group,
                   "groups": ["requires_edit", "already_correct"], "total": len(expected_ids),
                   "same_ids_for_all_models": True, "sample_ids_sha256": __import__("hashlib").sha256(
                       "\n".join(expected_ids).encode("utf-8")).hexdigest()},
        "generation": {"method": "greedy", "max_new_tokens": a["max_target_length"],
                       "application_safety_guards": False, "fallback": "keep source on empty/incomplete output"},
        "dataset": {"split": "shared training dev", "sha256": a["data_sha256"]["dev"],
                    "jfleg_test_used": False},
        "limitations": [
            "This is a balanced 256-example diagnostic sampled from training dev, not full-dev accuracy or an independent test.",
            "Checkpoint selection used this same dev diagnostic; treat the small differences as exploratory.",
            "The prior JFLEG test evaluation is not repeated for the 4-epoch model.",
            "No application safety guards or tense rules are applied.",
        ],
        "note": "The 4-epoch candidate warm-started from the 3-epoch adapter weights with a fresh optimizer and lower learning rate; it did not resume the old optimizer state.",
        "models": models,
    }
    (args.output / "comparison.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({"comparison": str(args.output / "comparison.json"),
                      "models": [{"label": m["label"], "f05": m["metrics"]["f05"],
                                  "precision": m["metrics"]["precision"], "recall": m["metrics"]["recall"],
                                  "tp": m["metrics"]["tp"], "fp": m["metrics"]["fp"], "fn": m["metrics"]["fn"]}
                                 for m in models]}, indent=2), flush=True)


if __name__ == "__main__":
    main()
