"""Offline comparison on frozen Vietnamese-L1 Write & Improve essays."""
import argparse
import csv
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
from collections import Counter
from pathlib import Path
from time import perf_counter, sleep

from data import LEVELS, ROOT, cefr_band, read_jsonl
from writing_candidate_models import (
    GectorAdapter, WEIGHTS, WORK, check_feedback, digest, qwen_request, resolve_evidence, verified_weights,
)


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))



def freeze(corpus, output):
    references = ROOT / "data/prepared-first-final/gec-dev.jsonl"
    catalogue_path = ROOT / "data/prompt-catalogue.v1.json"
    catalogue = {entry["sourcePromptSha256"]: entry for entry in load(catalogue_path)["items"]}
    prompts_file = corpus.with_name("en-writeandimprove2024-prompts-info.tsv")
    with prompts_file.open(encoding="utf-8-sig", newline="") as stream:
        prompts = {row["public_prompt_id"]: row["prompt"]
                   for row in csv.DictReader(stream, delimiter="\t")}
    rows = []
    with corpus.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            band = row["humannotator_cefr_level"]
            if row["language"] != "Vietnamese" or row["is_final_version"] != "TRUE" or band in ("", "NA"):
                continue
            rows.append(dict(id=row["public_essay_id"], writer=row["public_user_id"],
                             split=row["split"], prompt=prompts.get(row["public_prompt_id"]), text=row["text"],
                             band=cefr_band(band), original_band=band))
    rows.sort(key=lambda row: (row["split"], row["id"]))
    if Counter(row["split"] for row in rows) != {"dev": 29, "test": 52, "train": 327}:
        raise ValueError("Unexpected W&I cohort")
    writers = {split: {row["writer"] for row in rows if row["split"] == split}
               for split in ("dev", "test", "train")}
    assert sum(map(len, writers.values())) == len(set.union(*writers.values()))
    for row in rows:
        if row["split"] == "dev":
            key = hashlib.sha256(row["prompt"].encode()).hexdigest()
            row["requirements"] = catalogue[key]["requirements"]
            assert row["requirements"] and all(entry.strip() for entry in row["requirements"])
    essays = {row["id"] for row in rows if row["split"] == "dev"}
    edits = [row for row in read_jsonl(references) if row["essay_id"] in essays and row["source_version"] == "final"]
    assert len(edits) == 258 and {row["essay_id"] for row in edits} == essays
    assert len({row["id"] for row in edits}) == len(edits)
    assert sum(row["text"] == row["corrected_text"] for row in edits) == 61
    output.mkdir(parents=True, exist_ok=False)
    save(output / "data.json", dict(essays=rows, edits=edits,
                                     source_sha256=digest(corpus), prompts_sha256=digest(prompts_file),
                                     catalogue_sha256=digest(catalogue_path), gec_dev_sha256=digest(references)))


def timing(results):
    times = sorted(row["seconds"] for row in results)
    return {"median_s": times[len(times) // 2], "p95_s": times[(95 * len(times) + 99) // 100 - 1],
            "max_s": times[-1], "count": len(times)}


def cefr_metrics(rows):
    from sklearn.metrics import cohen_kappa_score, f1_score

    gold = [row["band"] for row in rows]
    pred = [row["prediction"] for row in rows]
    distance = [abs(LEVELS.index(a) - LEVELS.index(b)) if b in LEVELS else len(LEVELS)
                for a, b in zip(gold, pred, strict=True)]
    observed = [label for label in LEVELS if label in gold]
    valid = [(a, b) for a, b in zip(gold, pred, strict=True) if b in LEVELS]
    kappa = None
    if valid and len(set(gold) | set(pred)) > 1:
        valid_gold, valid_pred = zip(*valid)
        kappa = cohen_kappa_score(valid_gold, valid_pred, labels=LEVELS, weights="quadratic")
    return dict(accuracy=distance.count(0) / len(gold),
                macro_f1=f1_score(gold, pred, labels=observed, average="macro", zero_division=0),
                f1_by_band=dict(zip(observed, f1_score(gold, pred, labels=observed, average=None, zero_division=0))),
                valid_pairs_qwk=kappa,
                severe=sum(value > 1 for value in distance) / len(distance),
                support=dict(Counter(gold)), predicted=dict(Counter(pred)),
                errors=sum(value not in LEVELS for value in pred), **timing(rows))


def load_modernbert(device):
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    directory = verified_weights("cefr").parent
    model = AutoModelForSequenceClassification.from_pretrained(directory).to(device).eval()
    tokenizer = AutoTokenizer.from_pretrained(directory)
    assert tuple(model.config.id2label.values()) == LEVELS
    return model, tokenizer


def compare_cefr(output, mode, device):
    import torch
    from inference import Adapter, InputBudgetError

    data = load(output / "data.json")
    rows = [row for row in data["essays"] if row["split"] != "train"]
    started = perf_counter()
    if mode == "baseline":
        model = Adapter(ROOT / "artifacts/cefr-my-first-run", "cefr", device)
        classify = model.classify
        provenance = model.adapter_sha256
    else:
        model, tokenizer = load_modernbert(device)
        if mode in ("head", "probe"):
            from safetensors.torch import load_file
            model.classifier.load_state_dict(load_file(output / f"cefr-{mode}.safetensors"))
        provenance = WEIGHTS["cefr"][1]

        def classify(text):
            inputs = tokenizer(text, return_tensors="pt")
            if inputs.input_ids.size(1) > 512:
                raise InputBudgetError("Over 512 tokens")
            return model.config.id2label[int(model(**inputs.to(device)).logits.argmax(dim=-1).item())]

    startup = perf_counter() - started
    results = []
    with torch.inference_mode():
        for row in rows:
            started = perf_counter()
            try:
                prediction = classify(row["text"])
            except InputBudgetError:
                prediction = "failed"
            results.append(dict(id=row["id"], split=row["split"], band=row["band"],
                                prediction=prediction, seconds=perf_counter() - started))
    head_hash = digest(output / f"cefr-{mode}.safetensors") if mode in ("head", "probe") else None
    save(output / f"cefr-{mode}.json", dict(provenance=provenance, head_sha256=head_hash, startup_s=startup, device=device, rows=results,
         metrics={split: cefr_metrics([row for row in results if row["split"] == split]) for split in ("dev", "test")}))


def fit_cefr_probe(head, features, labels, writers):
    import numpy as np
    import torch
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import f1_score
    from sklearn.model_selection import GroupKFold

    x, y = features.numpy(), labels.numpy()

    def fit(regularization, rows):
        support = Counter(y[rows])
        weights = np.array([support[label] ** (-.5) for label in y[rows]])
        return LogisticRegression(C=regularization, solver="lbfgs", max_iter=1000).fit(
            x[rows], y[rows], sample_weight=weights / weights.mean())

    folds = list(GroupKFold(n_splits=5).split(x, y, groups=writers))
    cv = {}
    for c in (.01, .1, 1.):
        scores = []
        for train, validation in folds:
            assert not {writers[index] for index in train} & {writers[index] for index in validation}
            bands = sorted(set(y[validation]) & {1, 2, 3})
            scores.append(f1_score(y[validation], fit(c, train).predict(x[validation]),
                                   labels=bands, average="macro", zero_division=0))
        cv[c] = float(np.mean(scores))
    selected = max(cv, key=cv.get)
    classifier = fit(selected, np.arange(len(y)))
    assert classifier.classes_.tolist() == list(range(len(LEVELS)))
    head.load_state_dict({"weight": torch.tensor(classifier.coef_, dtype=torch.float32),
                          "bias": torch.tensor(classifier.intercept_, dtype=torch.float32)})
    with torch.no_grad():
        assert (head(features).argmax(-1).numpy() == classifier.predict(x)).all()
    return dict(method="class_weighted_multinomial_logistic", selected_c=selected, train_group_cv_macro_f1=cv,
                author_groups=len(set(writers)), folds=5)


def tune_cefr_head(output, device, mode):
    import torch
    import torch.nn.functional as F
    from safetensors.torch import save_file

    candidate = load(output / "cefr-candidate.json")["metrics"]["dev"]
    baseline = load(output / "cefr-baseline.json")["metrics"]["dev"]
    if candidate["macro_f1"] >= baseline["macro_f1"] + .02 and candidate["severe"] <= baseline["severe"] + .01:
        raise ValueError("Original ModernBERT passed this development gate. Head tuning is unnecessary.")
    head_path = output / f"cefr-{mode}.safetensors"
    if head_path.exists():
        raise FileExistsError("A head was already fit for this frozen cohort")
    started = perf_counter()
    torch.manual_seed(20261209)
    model, tokenizer = load_modernbert(device)
    model.requires_grad_(False)
    rows = [row for row in load(output / "data.json")["essays"] if row["split"] == "train"]
    features, labels, writers, excluded = [], [], [], []
    first_logits = None

    # Capture the actual classifier input to preserve the checkpoint's own pooling and projection.
    def capture(_module, args):
        features.append(args[0].detach().cpu())

    hook = model.classifier.register_forward_pre_hook(capture)
    try:
        with torch.no_grad():
            for row in rows:
                inputs = tokenizer(row["text"], return_tensors="pt")
                if inputs.input_ids.shape[1] > 512:
                    excluded.append(row["id"])
                    continue
                logits = model(**inputs.to(device)).logits
                if first_logits is None:
                    first_logits = logits.cpu()
                labels.append(LEVELS.index(row["band"]))
                writers.append(row["writer"])
    finally:
        hook.remove()
    features = torch.cat(features)
    labels = torch.tensor(labels)
    assert features.shape == (len(labels), model.config.hidden_size)
    head = model.classifier.cpu().requires_grad_(True)
    with torch.no_grad():
        assert torch.allclose(head(features[:1]), first_logits, atol=1e-4)
    if mode == "probe":
        fit = fit_cefr_probe(head, features, labels, writers)
    else:
        anchor = [param.detach().clone() for param in head.parameters()]
        optimizer = torch.optim.AdamW(head.parameters(), lr=2e-4, weight_decay=0.0)
        losses = []
        for _ in range(5):
            for batch in torch.randperm(len(labels)).split(32):
                logits = head(features[batch])
                loss = F.cross_entropy(logits, labels[batch]) + sum(
                    (param - original).square().sum() for param, original in zip(head.parameters(), anchor, strict=True))
                optimizer.zero_grad()
                loss.backward()
                optimizer.step()
            losses.append(float(loss.detach()))
        fit = dict(method="anchored_adamw", seed=20261209, epochs=5, lr=2e-4, batch_size=32,
                   last_batch_losses=losses)
    assert all(torch.isfinite(param).all() for param in head.parameters())
    save_file(head.state_dict(), head_path)
    save(output / f"cefr-{mode}-training.json", dict(parent=WEIGHTS["cefr"][1], head_sha256=digest(head_path),
         frozen_cohort_sha256=digest(output / "data.json"), excluded=excluded, examples=len(labels),
         support=dict(Counter(LEVELS[value] for value in labels.tolist())), encoder_device=device,
         hidden_size=features.shape[1], trainable=sum(param.numel() for param in head.parameters()),
         elapsed_s=perf_counter() - started, **fit))



def guarded(original, proposed):
    from gec_postedit import add_rule_fixes, keep_safe_edits
    from gec_safety import correction_rejection_reason

    reason = correction_rejection_reason(original, proposed)
    if reason in (None, "nonword"):
        proposed, _ = keep_safe_edits(original, proposed)
        proposed = add_rule_fixes(proposed)
    return original if correction_rejection_reason(original, proposed) else proposed


def compare_gec(output, mode, device, dynamic_padding):
    import errant
    import torch
    from audit_gec import score_files
    from gec_evaluation import m2_block
    from inference import Adapter, IncompleteGenerationError, InputBudgetError

    annotator = errant.load("en")
    rows = load(output / "data.json")["edits"]
    started = perf_counter()
    if mode == "baseline":
        run = load(ROOT / "model-defaults.json")["gecRun"]
        model = Adapter(ROOT / run, "gec", device)
        provenance = model.adapter_sha256

        def correct(texts):
            results = []
            for text in texts:
                try:
                    value = model.correct(text)
                    value = re.sub(r"\b(do|does|did|is|are|was|were|has|have|had|ca|could|wo|would|should|must|need|dare|sha|ai|might|may)\s*n\s*(['’])\s*t\b",
                                   r"\1n\2t", value, flags=re.IGNORECASE)
                    results.append((value or text, "ok" if value else "incomplete"))
                except IncompleteGenerationError:
                    results.append((text, "incomplete"))
                except InputBudgetError:
                    results.append((text, "over_budget"))
            return results
    else:
        correct = GectorAdapter(annotator, device, dynamic_padding).correct_batch
        provenance = WEIGHTS["gector"][1]
    startup = perf_counter() - started
    results, essays = [], []
    by_essay = {}
    for row in rows:
        by_essay.setdefault(row["essay_id"], []).append(row)
    with torch.inference_mode():
        for essay_id, group in by_essay.items():
            started = perf_counter()
            values = correct([row["text"] for row in group])
            for (raw, status), row in zip(values, group, strict=True):
                final = guarded(row["text"], raw) if status == "ok" else row["text"]
                results.append(dict(**row, raw=raw, guarded=final, status=status))
            essays.append(dict(id=essay_id, seconds=perf_counter() - started))
    ref = output / "reference.m2"
    ref.write_text("".join(m2_block(annotator, row["text"], row["corrected_text"]) for row in results), encoding="utf-8")
    metrics = {}
    for kind in ("raw", "guarded"):
        hyp = output / f"hyp-{mode}-{kind}.m2"
        hyp.write_text("".join(m2_block(annotator, row["text"], row[kind]) for row in results), encoding="utf-8")
        metrics[kind] = score_files(hyp, ref, hyp.with_suffix(".txt")) | {
            "unchanged_ref_changed": sum(row["text"] == row["corrected_text"] != row[kind] for row in results)}
    save(output / f"gec-{mode}.json", dict(provenance=provenance, device=device, dynamic_padding=dynamic_padding,
         startup_s=startup, metrics=metrics,
         status=dict(Counter(row["status"] for row in results)), timing=timing(essays), essays=essays, rows=results))



def compare_qwen(output, layers, context, evidence_ids):
    import httpx

    exe = WORK / "llama/llama-server.exe"
    model = verified_weights("qwen")
    rows = [row for row in load(output / "data.json")["essays"] if row["split"] == "dev"]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    args = [str(exe), "-m", str(model), "--host", "127.0.0.1", "--port", str(port), "-np", "1",
            "-t", "4", "-c", str(context), "-ngl", str(layers), "--device", "Vulkan1",
            "--no-context-shift", "--reasoning", "off"]
    headers = {"chat_template_kwargs": {"enable_thinking": False}}
    base_url = f"http://127.0.0.1:{port}"
    results = []
    max_tokens = 320 if evidence_ids else 512
    with (output / "qwen-runtime.log").open("wb") as runtime_log, \
            (output / "qwen-vram.csv").open("wb") as vram_log, \
            httpx.Client(base_url=base_url, trust_env=False) as client:
        sampler = subprocess.Popen(["nvidia-smi", "--query-gpu=timestamp,memory.used,memory.free",
                                    "--format=csv,noheader,nounits", "-lms", "300"], stdout=vram_log,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            started = perf_counter()
            process = subprocess.Popen(args, stdout=runtime_log, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                while perf_counter() - started < 120 and process.poll() is None:
                    try:
                        if client.get("/health", timeout=1).status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    sleep(.2)
                else:
                    raise RuntimeError("Qwen failed to become ready. Inspect qwen-runtime.log")
                startup = perf_counter() - started
                for row in rows:
                    started = perf_counter()
                    status, payload, usage = "ok", None, None
                    requirements = {f"R{index}": value for index, value in enumerate(row["requirements"], 1)}
                    instruction, input_data, schema, evidence = qwen_request(row, requirements, evidence_ids)
                    messages = [{"role": "system", "content": instruction},
                                {"role": "user", "content": json.dumps(input_data, ensure_ascii=False)}]
                    try:
                        template = client.post("/apply-template", json={"messages": messages, **headers}, timeout=5)
                        template.raise_for_status()
                        token_count = client.post("/tokenize", json={"content": template.json()["prompt"],
                                                   "add_special": True}, timeout=5)
                        token_count.raise_for_status()
                        if len(token_count.json()["tokens"]) + max_tokens > context:
                            status = "over_budget"
                        else:
                            # Benchmark completion and count every timeout; the 24s service gate is applied by the report.
                            response = client.post("/v1/chat/completions", json={
                                "messages": messages, **headers, "temperature": 0, "seed": 20261209,
                                "max_tokens": max_tokens, "cache_prompt": False,
                                "response_format": {"type": "json_schema", "json_schema": {
                                    "name": "writing_pilot", "strict": True, "schema": schema}}},
                                timeout=max(1, 90 - (perf_counter() - started)))
                            response.raise_for_status()
                            body = response.json()
                            usage = body.get("usage")
                            choice = body["choices"][0]
                            if choice["finish_reason"] != "stop":
                                status = "incomplete"
                            else:
                                payload = json.loads(choice["message"]["content"])
                                if evidence_ids:
                                    payload = resolve_evidence(payload, evidence)
                                status = check_feedback(payload, requirements, row["text"])
                    except httpx.TimeoutException:
                        status = "timeout"
                    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
                        status = "invalid_response"
                    results.append(dict(id=row["id"], seconds=perf_counter() - started, status=status,
                                        usage=usage, response=payload))
                    save(output / "qwen-rows.json", results)
                    print(f"Qwen {len(results)}/{len(rows)} {status} {results[-1]['seconds']:.1f}s", flush=True)
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=15)
        finally:
            sampler.terminate()
            sampler.wait(timeout=15)
    vram = [int(line[1]) for line in csv.reader((output / "qwen-vram.csv").read_text().splitlines())
            if len(line) == 3 and line[1].strip().isdigit()]
    save(output / "qwen.json", dict(provenance=WEIGHTS["qwen"][1], runtime_sha256=digest(exe),
                                    layers=layers, context=context, startup_s=startup, gpu_peak_mib=max(vram, default=None),
                                    evidence_ids=evidence_ids, token_limit=max_tokens,
                                    status=dict(Counter(row["status"] for row in results)), timing=timing(results)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("component", choices=("freeze", "cefr", "cefr-train-head", "gec", "qwen"))
    parser.add_argument("output", type=Path)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--mode", choices=("baseline", "candidate", "head", "probe"), default="candidate")
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--layers", type=int, default=26)
    parser.add_argument("--context", type=int, default=2048)
    parser.add_argument("--dynamic-padding", action="store_true")
    parser.add_argument("--evidence-ids", action="store_true")
    args = parser.parse_args()
    if args.component == "freeze":
        freeze(args.corpus, args.output)
        return
    if args.component == "qwen":
        compare_qwen(args.output, args.layers, args.context, args.evidence_ids)
        return
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HOME"] = str(ROOT / ".cache/huggingface")
    import torch

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    if args.component == "cefr":
        compare_cefr(args.output, args.mode, args.device)
    elif args.component == "cefr-train-head":
        tune_cefr_head(args.output, args.device, "probe" if args.mode == "probe" else "head")
    else:
        compare_gec(args.output, args.mode, args.device, args.dynamic_padding)


if __name__ == "__main__":
    main()
