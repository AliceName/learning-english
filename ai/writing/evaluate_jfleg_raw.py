"""Final frozen JFLEG evaluation of a completed adapter, bypassing app rules.

Run only after training/settings selection finishes. Tokenization is identical
for source, four references and prediction. It does not correct any words.
No WritingEngine, tense checker, email filter, CEFR model or database is used.
"""
import argparse
from collections import Counter
import importlib.metadata
import json
from pathlib import Path
import time

from data import read_jsonl
from inference import Adapter, InputBudgetError, IncompleteGenerationError
from jfleg_metrics import corpus_gleu
from prepare_gec_mixture import verify
from training_state import file_hash, validate_loadable_run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--preparation-report", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a fresh output path; previous test results are immutable")
    preparation = verify(args.preparation_report)
    if args.data.name != "jfleg-test.jsonl" or file_hash(args.data) != preparation["prepared_files_sha256"]["jfleg-test.jsonl"]:
        parser.error("Test data differs from the frozen mixture evaluation manifest")
    manifest = validate_loadable_run(args.run, "gec")
    for name, expected in manifest.get("artifact_sha256", {}).items():
        if Path(name).is_absolute() or ".." in Path(name).parts or file_hash(args.run / name) != expected:
            parser.error("Completed adapter artifacts changed")
    rows = read_jsonl(args.data)
    if any(not row["text"].strip() or len(row["corrections"]) != 4 or
           any(not ref.strip() for ref in row["corrections"]) for row in rows):
        parser.error("JFLEG requires a source and four nonempty references")
    import torch
    import spacy
    torch.set_num_threads(2)
    tokenizer = spacy.blank("en")
    def words(text):
        return [token.text for token in tokenizer.make_doc(text) if not token.is_space]
    model = Adapter(args.run, "gec", args.device)
    args.output.mkdir(parents=True)
    counts, sources, hypotheses, references = Counter(), [], [], []
    started = time.monotonic()
    with (args.output / "predictions.jsonl").open("x", encoding="utf-8", newline="\n") as sink:
        for index, row in enumerate(rows, 1):
            status = "generated"
            try:
                prediction = model.correct(row["text"])
                if not prediction.strip():
                    raise IncompleteGenerationError("empty")
            except IncompleteGenerationError:
                prediction, status = row["text"], "incomplete_keep_source"
            except InputBudgetError:
                prediction, status = row["text"], "input_over_budget_keep_source"
            counts[status] += 1
            source_tokens, hypothesis_tokens = words(row["text"]), words(prediction)
            sources.append(source_tokens)
            hypotheses.append(hypothesis_tokens)
            references.append([words(ref) for ref in row["corrections"]])
            counts["unchanged_after_metric_tokenization"] += source_tokens == hypothesis_tokens
            sink.write(json.dumps(dict(row, prediction=prediction, status=status), ensure_ascii=False) + "\n")
            sink.flush()
            if index % 50 == 0:
                print(json.dumps({"evaluated": index, "total": len(rows), "seconds": round(time.monotonic()-started, 1)}), flush=True)
    metric = corpus_gleu(sources, hypotheses, references)
    copy_metric = corpus_gleu(sources, sources, references)
    report = {"kind": "frozen_jfleg_final_test_raw_adapter_no_application_rules", "run": args.run.name,
              "adapter_sha256": model.adapter_sha256, "base_revision": manifest.get("base_revision"),
              "data_sha256": file_hash(args.data), "preparation_report_sha256": file_hash(args.preparation_report),
              "evaluator_sha256": file_hash(Path(__file__)), "metric_source_sha256": file_hash(Path(__file__).with_name("jfleg_metrics.py")),
              "sentences": len(rows), "references_per_sentence": 4, "coverage": dict(counts),
              "metric": "GLEU-2016 corpus, 500 random-reference iterations, seed j*101",
              "tokenization": "spaCy blank English, same word tokenizer for all three streams; no word corrections",
              "gleu_0_to_100": metric["gleu"]*100, "gleu_std_0_to_100": metric["std"]*100,
              "source_copy_gleu_0_to_100": copy_metric["gleu"]*100,
              "application_safety_guards": False, "tense_checks": False, "email_layout_filters": False,
              "generation": {"do_sample": False, "max_new_tokens": manifest["max_target_length"]},
              "device": args.device, "precision": str(model.dtype), "seconds": time.monotonic()-started,
              "spacy_version": importlib.metadata.version("spacy"),
              "limitations": ["This score is a GEC benchmark metric, not a learner grade or general grammar accuracy.",
                              "Over-budget/incomplete generations remain in the denominator with a recorded source-copy fallback.",
                              "The same tokenizer/protocol must be used for both compared models."]}
    (args.output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: report[key] for key in ("run", "sentences", "coverage", "gleu_0_to_100", "seconds")}), flush=True)


if __name__ == "__main__":
    main()
