"""Tune the pinned ModernBERT on the existing Vietnamese training cohort only."""
import argparse
import csv
import os
import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from time import perf_counter
from zipfile import ZipFile

from inference import Adapter, InputBudgetError

import torch
from peft import LoraConfig, PeftModel, get_peft_model
from sklearn.model_selection import GroupShuffleSplit
from torch.nn import functional as F
from transformers import get_linear_schedule_with_warmup

from benchmark_writing_checkpoints import cefr_metrics, load, load_modernbert, save
from data import LEVELS, ROOT, cefr_band
from writing_candidate_models import WEIGHTS, digest

SEED = 20261209
COHORT_SHA = "81c876e9c600c78b2e6e3ebbdac4425e694c11a1176840aab75ff541cdea85bb"
LIMIT = 768
EPOCHS = 4
BATCH = 4
LR = 1e-4
EXTERNAL_PINS = {
    "icle500-original.zip": "fb22d215dc29af4e4c3bec8d5b48da52384a2881f9aa5d2132e3c2abbddc2f43",
    "icle-original-labels.tab": "a7eb31bc7fb60681f522946e8a745ca6a4b4704f041e6c41a08cd68ab25a4ada",
    "cefr-asag-original.zip": "4fcd6e4ad14befb231a4f91e1b2612b5d9d5f45ed1e159fc80e818955d9a2efb",
}


def adjacent_margin_loss(logits, labels):
    bands = torch.arange(logits.shape[1], device=logits.device)
    adjacent = (bands - labels.unsqueeze(-1)).abs() == 1
    nearest = logits.masked_fill(~adjacent, -torch.inf).amax(dim=-1)
    correct = logits.gather(1, labels.unsqueeze(-1)).squeeze(-1)
    return F.relu(.6 + nearest - correct).mean()


class ModernBertPreview:
    def __init__(self, adapter, device="cpu"):
        manifest = load(adapter / "pilot.json")
        self.adapter_sha256 = digest(adapter / "adapter_model.safetensors")
        if (manifest["parent"] != WEIGHTS["cefr"][1] or manifest["adapter"] != self.adapter_sha256
                or manifest["cohort"] != COHORT_SHA or manifest["limit"] != LIMIT):
            raise ValueError("ModernBERT pilot provenance mismatch")
        self.device = device
        base, self.tokenizer = load_modernbert(device)
        self.model = PeftModel.from_pretrained(base, adapter).merge_and_unload().eval()
        self.manifest = {"max_input_length": LIMIT}
        extra_source = manifest.get("extra_source")
        self.run_name = ("modernbert-external-lora" if isinstance(extra_source, dict) else
                         "modernbert-wi-multilingual-lora" if extra_source else "modernbert-wi-vietnamese-lora")

    def classify(self, text):
        inputs = self.tokenizer(text, return_tensors="pt", truncation=False)
        if inputs.input_ids.size(1) > LIMIT:
            raise InputBudgetError("Bài viết vượt giới hạn của mô hình.")
        with torch.inference_mode():
            return LEVELS[int(self.model(**inputs.to(self.device)).logits.argmax(-1).item())]


def measure(rows, classify):
    results = []
    for row in rows:
        started = perf_counter()
        try:
            prediction = classify(row["text"])
        except InputBudgetError:
            prediction = "failed"
        results.append(dict(id=row["id"], band=row["band"], prediction=prediction,
                            seconds=perf_counter() - started))
    return dict(rows=results, metrics=cefr_metrics(results))


def other_learners(corpus, frozen):
    if digest(corpus) != frozen["source_sha256"]:
        raise ValueError("Additional learners must come from the same official W&I release")
    with corpus.open(encoding="utf-8-sig", newline="") as stream:
        rows = [dict(id=row["public_essay_id"], writer=row["public_user_id"], split=row["split"],
                     text=row["text"], band=cefr_band(row["humannotator_cefr_level"]))
                for row in csv.DictReader(stream, delimiter="\t")
                if row["language"] != "Vietnamese" and row["is_final_version"] == "TRUE"
                and row["humannotator_cefr_level"] not in ("", "NA")]
    rows.sort(key=lambda row: (row["split"], row["id"]))
    assert Counter(row["split"] for row in rows) == {"train": 3713, "dev": 477, "test": 452}
    official = rows + frozen["essays"]
    groups = {split: {r["writer"] for r in official if r["split"] == split} for split in ("train", "dev", "test")}
    if sum(map(len, groups.values())) != len(set.union(*groups.values())):
        raise ValueError("A writer occurs in more than one official split")
    return rows


def external_learners(directory, frozen):
    files = {name: directory / name for name in EXTERNAL_PINS}
    if any(digest(path) != EXTERNAL_PINS[name] for name, path in files.items()):
        raise ValueError("External CEFR release hash mismatch")
    with files["icle-original-labels.tab"].open(encoding="utf-8-sig", newline="") as stream:
        metadata = {row["filename"]: row for row in csv.DictReader(stream, delimiter="\t")}
    sources = {"icle": [], "asag": []}
    with ZipFile(files["icle500-original.zip"]) as archive:
        for member in sorted(archive.namelist()):
            if not (member.startswith("Texts/") and member.endswith(".txt")):
                continue
            identifier = Path(member).stem.split("_")[1]
            reference = metadata[identifier]
            label = (reference.get("CEFRMFRM") or "").strip()
            if not re.fullmatch("[ABC][12]\\+?", label):
                continue
            heading, _, text = archive.read(member).decode("utf-8-sig").partition("\n")
            assert heading.startswith("Title:") and text.strip()
            sources["icle"].append((identifier, reference["prompt"], text, label))

    with ZipFile(files["cefr-asag-original.zip"]) as archive:
        for member in sorted(archive.namelist()):
            if not ("/labelled/" in member and member.endswith(".xml")):
                continue
            body = ET.fromstring(archive.read(member)).find("./text/body")
            question = body.find("./div[@type='question']/p")
            answer = body.find("./div[@type='answer']")
            grade = body.find("./div[@type='grading']/label[@subtype='majority-vote']/span")
            label = grade.text.strip()
            if not re.fullmatch("[ABC][12]\\+?", label):
                continue
            text = "\n".join("".join(part.itertext()).strip() for part in answer.findall("p"))
            sources["asag"].append((Path(member).stem, "".join(question.itertext()), text, label))

    seen = {" ".join(row["text"].lower().split()) for row in frozen["essays"]}
    rows = []
    for source, records in sources.items():
        unique = []
        for identifier, prompt, text, label in records:
            key = " ".join(text.lower().split())
            if key not in seen and len(key.split()) >= 20:
                seen.add(key)
                unique.append((identifier, " ".join(prompt.lower().split()), text.strip(), label))
        fit, heldout = next(GroupShuffleSplit(n_splits=1, test_size=.20, random_state=SEED).split(
            unique, groups=[entry[1] for entry in unique]))
        assert not {unique[i][1] for i in fit} & {unique[i][1] for i in heldout}
        for split, indexes in (("train", fit), ("test", heldout)):
            for i in indexes:
                identifier, prompt, text, label = unique[i]
                rows.append(dict(id=f"{source}:{identifier}", writer=f"{source}:{prompt}", source=source,
                                 split=split, text=text, band=cefr_band(label)))
    return rows


def training_split(frozen, extra):
    rows = frozen["essays"]
    train = [row for row in rows if row["split"] == "train"]
    fit, validation = next(GroupShuffleSplit(n_splits=1, test_size=.22, random_state=SEED).split(
        train, groups=[row["writer"] for row in train]))
    assert not {train[i]["writer"] for i in fit} & {train[i]["writer"] for i in validation}
    original_size = len(train)
    fit = fit.tolist()
    if extra:
        exclusions = {train[i]["writer"] for i in validation}
        heldout_texts = {" ".join(row["text"].lower().split())
                         for row in [train[i] for i in validation] + rows + extra if row["split"] != "train"
                         or row["writer"] in exclusions}
        fit = [i for i in fit if " ".join(train[i]["text"].lower().split()) not in heldout_texts]
        train += [row for row in extra if row["split"] == "train" and row["writer"] not in exclusions
                  and " ".join(row["text"].lower().split()) not in heldout_texts]
        fit += list(range(original_size, len(train)))
    return train, fit, validation.tolist(), original_size


def evaluate_pilot(output, rows, extra):
    best_dir = output / "adapter"
    reloaded = ModernBertPreview(best_dir)
    scores = {split: measure([row for row in rows if row["split"] == split], reloaded.classify)
              for split in ("dev", "test")}
    save(output / "evaluation.json", scores)
    for split, score in scores.items():
        print(f"{split}: macro-F1={score['metrics']['macro_f1']:.3f}, accuracy={score['metrics']['accuracy']:.3f}", flush=True)
    if extra:
        candidate = ModernBertPreview(best_dir, "cuda")
        baseline = Adapter(ROOT / "artifacts/cefr-my-first-run", "cefr", "cuda")
        report = {}
        for split in ("dev", "test"):
            selected = [row for row in extra if row["split"] == split]
            if not selected:
                continue
            report[split] = dict(modernbert=measure(selected, candidate.classify), deberta=measure(selected, baseline.classify))
            print(f"Other learners {split}: ModernBERT {report[split]['modernbert']['metrics']['macro_f1']:.3f}, "
                  f"DeBERTa {report[split]['deberta']['metrics']['macro_f1']:.3f}", flush=True)
        save(output / "evaluation-other-learners.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--corpus", type=Path, help="Add non-Vietnamese learners from the exact frozen W&I release")
    parser.add_argument("--parent-adapter", type=Path, help="Refine a prior pilot adapter on Vietnamese train only")
    parser.add_argument("--external", type=Path, help="Use the pinned original ICLE500 and CEFR-ASAG releases")
    parser.add_argument("--boundary-trial", choices=("control", "adjacent-margin"),
                        help="Compare Vietnamese-only continuation arms from the same adapter")
    args = parser.parse_args()
    if args.corpus and (args.parent_adapter or args.external):
        parser.error("Separate the multilingual W&I pilot from the adaptation runs")
    if args.external and not args.parent_adapter:
        parser.error("External adaptation requires a frozen W&I parent")
    if args.boundary_trial and (not args.parent_adapter or args.external or args.corpus):
        parser.error("The boundary pilot requires a parent and only the frozen Vietnamese data")
    if digest(args.dataset) != COHORT_SHA:
        raise ValueError("Use the frozen Vietnamese WI snapshot")
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    torch.set_num_threads(4)
    torch.manual_seed(SEED)
    torch.cuda.reset_peak_memory_stats()
    args.output.mkdir(parents=True, exist_ok=False)
    started = perf_counter()
    frozen = load(args.dataset)
    extra = (external_learners(args.external, frozen) if args.external else
             other_learners(args.corpus, frozen) if args.corpus else [])
    train, fit, validation, original_size = training_split(frozen, extra)
    base, tokenizer = load_modernbert("cuda")
    parent = None
    if args.parent_adapter:
        parent = load(args.parent_adapter / "pilot.json")
        if (parent["parent"] != WEIGHTS["cefr"][1] or parent["cohort"] != COHORT_SHA
                or parent["adapter"] != digest(args.parent_adapter / "adapter_model.safetensors")
                or parent["validation_ids"] != [train[i]["id"] for i in validation]):
            raise ValueError("Refinement parent does not match the base, cohort and inner validation")
        model = PeftModel.from_pretrained(base, args.parent_adapter, is_trainable=True)
    else:
        targets = [f"model.layers.{layer}.attn.{projection}"
                   for layer in range(base.config.num_hidden_layers - 6, base.config.num_hidden_layers)
                   for projection in ("Wqkv", "Wo")]
        model = get_peft_model(base, LoraConfig(r=8, lora_alpha=16, lora_dropout=.05,
                                             target_modules=targets, modules_to_save=["classifier"]))
    trained = [param for param in model.parameters() if param.requires_grad]
    assert 0 < sum(param.numel() for param in trained) < 500000
    tokens = [tokenizer(row["text"], truncation=False) for row in train]
    lengths = [len(row["input_ids"]) for row in tokens]
    fit = [i for i in fit if lengths[i] <= LIMIT]
    labels = torch.tensor([LEVELS.index(row["band"]) for row in train], device="cuda")
    support = Counter(LEVELS.index(train[i]["band"]) for i in fit)
    weights = torch.tensor([max(1, support[i]) ** -.35 for i in range(len(LEVELS))], device="cuda")
    epochs = 3 if extra or args.boundary_trial else 2 if parent else EPOCHS
    rate = 1e-5 if args.boundary_trial else 4e-5 if args.external else 2e-5 if parent else LR
    optimizer = torch.optim.AdamW(trained, lr=rate, weight_decay=.01)
    steps = (len(fit) + BATCH - 1) // BATCH * epochs
    scheduler = get_linear_schedule_with_warmup(optimizer, steps // 10, steps)
    history = []
    best = (-1., -1.)
    best_dir = args.output / "adapter"

    def classify(text):
        batch = tokenizer(text, return_tensors="pt", truncation=False)
        if batch.input_ids.size(1) > LIMIT:
            raise InputBudgetError("Over 768 tokens")
        with torch.inference_mode():
            return LEVELS[int(model(**batch.to("cuda")).logits.argmax(-1).item())]

    def select(epoch):
        model.eval()
        metrics = measure([train[i] for i in validation], classify)["metrics"]
        target_f1 = [metrics["f1_by_band"][band] for band in ("A2", "B1", "B2") if band in metrics["f1_by_band"]]
        score = (sum(target_f1) / len(target_f1), -metrics["severe"])
        history.append(dict(epoch=epoch, score=score, metrics=metrics))
        print(f"ModernBERT {epoch}/{epochs}: inner macro-F1={score[0]:.3f}, severe={-score[1]:.3f}", flush=True)
        return score

    if args.external or args.boundary_trial:
        select(0)
    elif parent:
        best, best_epoch = select(0), 0
        model.save_pretrained(best_dir, save_embedding_layers=False)

    for epoch in range(1, epochs + 1):
        model.train()
        shuffled = torch.tensor(fit)[torch.randperm(len(fit))]
        if extra:
            # Similar lengths in each batch avoid wasting GPU work on padding.
            sorted_groups = torch.cat([torch.tensor(sorted(group.tolist(), key=lengths.__getitem__))
                                       for group in shuffled.split(128)])
            batches = list(sorted_groups.split(BATCH))
            batches = [batches[i] for i in torch.randperm(len(batches))]
        else:
            batches = shuffled.split(BATCH)
        for step, indexes in enumerate(batches, 1):
            batch = tokenizer.pad([tokens[i] for i in indexes], pad_to_multiple_of=8, return_tensors="pt").to("cuda")
            y = labels[indexes.to("cuda")]
            optimizer.zero_grad(set_to_none=True)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                logits = model(**batch).logits.float()
                distance = ((F.one_hot(y, len(LEVELS)).float().cumsum(-1) -
                             logits.softmax(-1).cumsum(-1)) ** 2).mean()
                if extra:
                    multiplier = 1. + (2. if args.external else 1.) * (indexes.to("cuda") < original_size).float()
                    sample_weights = weights[y] * multiplier
                    loss = (sample_weights * F.cross_entropy(logits, y, reduction="none")).sum() / sample_weights.sum()
                    loss += .3 * distance
                else:
                    loss = F.cross_entropy(logits, y, weight=weights) + .3 * distance
                if args.boundary_trial == "adjacent-margin":
                    loss += .25 * adjacent_margin_loss(logits, y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(trained, 1., error_if_nonfinite=True)
            optimizer.step()
            scheduler.step()
            if extra and step % 250 == 0:
                print(f"ModernBERT epoch {epoch}/{epochs}, batch {step}/{len(batches)}", flush=True)
        score = select(epoch)
        if score > best:
            best, best_epoch = score, epoch
            model.save_pretrained(best_dir, save_embedding_layers=False)

    training = dict(parent=WEIGHTS["cefr"][1], cohort=COHORT_SHA, limit=LIMIT, seed=SEED,
                    boundary_trial=args.boundary_trial, learning_rate=rate, epochs=epochs,
                    extra_source=dict(EXTERNAL_PINS) if args.external else
                    frozen["source_sha256"] if extra else parent["extra_source"] if parent else None,
                    external_support=dict(Counter(train[i]["source"] for i in fit if i >= original_size))
                    if args.external else None,
                    parent_adapter=parent["adapter"] if parent else None,
                    fit_vietnamese=sum(i < original_size for i in fit),
                    adapter=digest(best_dir / "adapter_model.safetensors"), best_epoch=best_epoch,
                    fit_ids=[train[i]["id"] for i in fit], validation_ids=[train[i]["id"] for i in validation],
                    trainable=sum(param.numel() for param in trained), fit_support=dict(support), epoch_history=history,
                    elapsed_s=perf_counter() - started, peak_cuda_reserved_mib=torch.cuda.max_memory_reserved() / 2**20)
    save(best_dir / "pilot.json", training)
    del model, base, trained, optimizer, scheduler
    torch.cuda.empty_cache()
    evaluate_pilot(args.output, frozen["essays"], extra)


if __name__ == "__main__":
    main()
