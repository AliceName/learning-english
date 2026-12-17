"""Read-only, paired CEFR inference across historical sources. No fitting or service calls."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parent
WORK = ROOT / ".cache/writing-checkpoints-20261209"
SCALE = WORK / "large-training-20261210"
OUT = WORK / "transfer-audit-20261212"
INSTALLED = ROOT / "artifacts/cefr-my-first-run"
PARENT = WORK / "target90-20261210/margin"
PINS = {
    "installed": (INSTALLED / "best/adapter_model.safetensors",
                  "1c51e4e33b2cc423ba8dd6372cb0ff6c1eeffb9e2c4911045998a796c188e161"),
    "parent": (PARENT / "best/adapter_model.safetensors",
               "3d93d5ba3337f7c55d652b0cfb386231f34ed77a8ed3340fdb7ce7c78e493aff"),
    "large": (SCALE / "cefr-large.safetensors",
              "e63f7d675211db09584b2a3fc662b4c75cc12257236ee1315183301378acf562"),
}
SOURCE = {
    "wi504": (ROOT / "data/prepared/cefr-test.jsonl",
              "14de577938d936818d6626131f9e35a62ecf3fa755adb8123eb148a2fd7ce5ef"),
    "external934": (WORK / "rare-cefr-20261210/cefr-test.jsonl",
                    "64b1dfb2fda1ef97b68942232d98eb844baf03c6c805f436194c6aa9979799cf"),
    "zaebuc689": (WORK / "cefr-fresh-20261210/cohort.private.json",
                  "81984ad164312ae552219bdde7084d12238e938a21e196bf3f288176e0e21f53"),
    "viet29": (WORK / "benchmark-v3/data.json",
               "81c876e9c600c78b2e6e3ebbdac4425e694c11a1176840aab75ff541cdea85bb"),
}
BANDS = ["A1", "A2", "B1", "B2", "C1", "C2"]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def lines(path):
    return [json.loads(s) for s in path.read_text(encoding="utf-8-sig").splitlines()]


def inputs():
    for path, pin in [*PINS.values(), *SOURCE.values()]:
        if digest(path) != pin:
            raise ValueError(f"Changed input {path.name}")
    sets = {k: lines(p) if p.suffix == ".jsonl" else load(p) for k, (p, _) in SOURCE.items()}
    viet = sets["viet29"]["essays"]
    sets["viet29"] = [r for r in viet if r["split"] == "dev"]
    assert list(map(len, sets.values())) == [504, 934, 689, 29]
    assert len({r["id"] for group in sets.values() for r in group}) == 2156
    subsets = {r["id"]: r for r in sets["wi504"]}
    test = [r for r in viet if r["split"] == "test"]
    assert len(test) == 52 and all((subsets[r["id"]]["text"], subsets[r["id"]]["cefr"]) ==
                                   (r["text"], r["band"]) for r in test)
    return sets


def main():
    if not __debug__:
        raise RuntimeError("Enable input checks")
    sets = inputs()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      HF_HOME=str(ROOT / ".cache/huggingface"), TOKENIZERS_PARALLELISM="false")
    import torch
    from peft import get_peft_model_state_dict, set_peft_model_state_dict
    from safetensors.torch import load_file
    from transformers import AutoTokenizer
    from inference import Adapter
    from data import LEVELS

    torch.set_num_threads(4)
    torch.manual_seed(42)
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    model = Adapter(INSTALLED, "cefr", "cpu")
    ref = load(PARENT / "run.json")
    assert model.adapter_sha256 == PINS["installed"][1]
    assert ref["base_revision"] == model.manifest["base_revision"]
    # Experimental adapters use data.LEVELS, which also determines the base head's id2label.
    assert list(LEVELS) == model.manifest["labels"] == BANDS
    assert [model.model.config.id2label[k] for k in range(6)] == BANDS
    assert ref["model_id"] == model.manifest["model_id"]
    assert ref["max_input_length"] == model.manifest["max_input_length"] == 512
    assert model.manifest.get("cefr_input_mode", "essay") == ref["cefr_input_mode"] == "essay"
    tok = model.tokenizer
    second = AutoTokenizer.from_pretrained(PARENT / "best", use_fast=False, local_files_only=True)
    rows = [r for group in sets.values() for r in group]
    encoded = tok([r["text"] for r in rows], truncation=False)["input_ids"]
    assert encoded == second([r["text"] for r in rows], truncation=False)["input_ids"]
    width = 512 - tok.num_special_tokens_to_add(pair=False)
    windows, owners = [], []
    for idx, (r, ids) in enumerate(zip(rows, encoded, strict=True)):
        raw = tok(r["text"], add_special_tokens=False)["input_ids"]
        assert tok.build_inputs_with_special_tokens(raw) == ids
        for offset in range(0, max(1, len(raw)), width - 128):
            part = raw[offset:offset + width]
            windows.append(dict(input_ids=tok.build_inputs_with_special_tokens(part),
                                token_type_ids=tok.create_token_type_ids_from_sequences(part)))
            owners.append(idx)
            if offset + width >= len(raw):
                break
    order = sorted(range(len(windows)), key=lambda i: len(windows[i]["input_ids"]))
    net = model.model.cuda().eval()
    assert next(net.parameters()).dtype == torch.float32
    print("Verified input tokens", len(rows), "essays", len(windows), "windows", flush=True)
    OUT.mkdir(exist_ok=True)
    for arm, (path, sha) in PINS.items():
        start = perf_counter()
        weights = load_file(path)
        if arm != "installed":
            status = set_peft_model_state_dict(net, dict(weights))
            assert not status.unexpected_keys
        restored = get_peft_model_state_dict(net)
        assert restored.keys() == weights.keys()
        assert all(torch.equal(t.cpu(), weights[k]) for k, t in restored.items())
        logits = [[] for _ in rows]
        net.eval()
        with torch.inference_mode():
            for j in range(0, len(order), 6):
                batch = order[j:j+6]
                packed = tok.pad([windows[i] for i in batch], padding=True, return_tensors="pt").to("cuda")
                values = net(**packed).logits.float().cpu()
                for wi, value in zip(batch, values, strict=True):
                    logits[owners[wi]].append(value)
                if j % 600 == 0:
                    print(arm, j, "/", len(order), flush=True)
        probs = torch.stack([torch.stack(v).mean(0) for v in logits]).softmax(-1)
        assert probs.isfinite().all()
        records = [dict(id=r["id"], tokens=len(ids), probabilities=p)
                   for r, ids, p in zip(rows, encoded, probs.tolist(), strict=True)]
        output = dict(arm=arm, adapter=sha, sources={k: v[1] for k, v in SOURCE.items()},
                      device=torch.cuda.get_device_name(), dtype="float32", batch=6, overlap=128,
                      script=digest(Path(__file__)), torch=torch.__version__, seconds=perf_counter()-start,
                      peak_mib=torch.cuda.max_memory_reserved() / 2**20, records=records)
        (OUT / f"{arm}.private.json").write_text(json.dumps(output), encoding="utf-8")
        print("Saved", arm, round(output["seconds"], 1), "seconds", output["peak_mib"], "MiB", flush=True)


if __name__ == "__main__":
    main()
