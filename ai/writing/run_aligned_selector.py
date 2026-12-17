"""Re-run the selector after fixing a token-boundary mismatch. No change to the serving profile."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from time import perf_counter
import json
from unittest.mock import patch

import joblib
import numpy as np
from selector_data import ROOT, BUNDLE, DEST, read, write, sha
from align_selector_training import ALIGNED
import train_gec_selector as trainer
import evaluate_gec_selector as evaluation
import selector_keep_policy as safety


def aligned_fit(name):
    info = read(ALIGNED/"freeze.json")
    path = ALIGNED/"fit.private.json"
    if (name != "fit" or info["parent_split"] != sha(DEST/"freeze.json")
            or info["aligned_script"] != sha(ROOT/"align_selector_training.py")
            or info["counts"]["fit"]["sha"] != sha(path)):
        raise ValueError("Unverified aligned fit input")
    return read(path)


@contextmanager
def separate_outputs():
    # The three original programs use a run-local DEST. Keep the original data loader
    # for all selection and reporting references. Only fit uses the realigned labels.
    with ExitStack() as stack:
        for module in (trainer, evaluation, safety):
            stack.enter_context(patch.object(module,"DEST",ALIGNED))
        stack.enter_context(patch.object(trainer,"dataset",aligned_fit))
        yield


def rescore(name, model, tokenizer, verbs, selector):
    # Read the frozen approved predictions. No decoding or scoring against reference labels here.
    with patch.object(evaluation,"DEST",DEST):
        rows = evaluation.observed(name)
    path = ALIGNED/f"observed-{name}.private.jsonl"
    meta = ALIGNED/f"observed-{name}.json"
    original = read(DEST/meta.name)
    start = perf_counter()
    if meta.exists():
        if read(meta)["inputs"] != sha(DEST/meta.name):
            raise ValueError("Observation changed")
        evaluation.observed(name)
        return
    active = [r for r in rows if r["base"]]
    # The exact same tags must occur on both passes. Keep batch boundaries to avoid padding drift.
    predictions = []
    for off in range(0,len(rows),16):
        group = [r for r in rows[off:off+16] if r["base"]]
        predictions.extend(trainer.candidates(model,tokenizer,[r["words"] for r in group],verbs,batch_size=16))
    options, features = [], []
    for r, generated in zip(active,predictions,strict=True):
        generated = generated or {}
        previous = {(a,b,t):rank for a,b,t,_,rank in r["proposals"]}
        if previous != {k:x[1] for k,x in generated.items()}:
            raise ValueError("Decoded proposals changed")
        r["proposals"] = []
        for key,x in generated.items():
            options.append((r,key,x[1]))
            features.append(x)
    if features:
        values = selector.predict_proba(np.asarray(features,dtype=np.float32))[:,1]
        for (r,key,rank),p in zip(options,values,strict=True):
            r["proposals"].append([*key,float(p),rank])
    with path.open("w",encoding="utf-8") as file:
        for r in rows:
            file.write(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n")
    pin = dict(original["pin"], trained=sha(ALIGNED/"trained.json"), freeze=sha(ALIGNED/"freeze.json"),
               alignment_runner=sha(Path(__file__)))
    write(meta,dict(pin=pin, sha=sha(path), status=original["status"], cpu_exact=original["cpu_exact"],
                    inputs=sha(DEST/meta.name),seconds=perf_counter()-start))
    print("Rescored",name,len(rows),len(options),flush=True)


def main():
    trainer.offline()
    spec = ALIGNED/"protocol.json"
    protocol = dict(code={f:sha(ROOT/f) for f in ("align_selector_training.py","run_aligned_selector.py",
                    "train_gec_selector.py","replay_gec_selector.py","evaluate_gec_selector.py","selector_keep_policy.py")},
                    freeze=sha(ALIGNED/"freeze.json"), prior=sha(DEST/"training-protocol.json"),
                    reason="W&I whitespace train tags did not match the spaCy deployed token boundaries.",
                    reporting="CWEB scores still unopened. Learner and Vietnamese historical comparisons seen.",
                    policy=trainer.POLICY,secondary_grid=safety.GRID)
    if spec.exists() and read(spec)!=protocol:
        raise ValueError("Aligned protocol changed")
    if not spec.exists():
        if (DEST/"cweb/summary.json").exists():
            raise ValueError("Reporting outcomes already open")
        write(spec,protocol)
    with separate_outputs():
        if not (ALIGNED/"trained.json").exists():
            trainer.train()
        import torch
        import gc
        gc.collect()
        torch.cuda.empty_cache()
        from writing_candidate_models import load_gector
        torch.backends.cuda.matmul.allow_tf32=False
        torch.backends.cudnn.allow_tf32=False
        torch.set_num_threads(4)
        weights = ALIGNED/"selector.joblib"
        trained = read(ALIGNED/"trained.json")
        if sha(weights)!=trained["model"] or sha(ALIGNED/"training-protocol.json")!=trained["protocol"]:
            raise ValueError("Unverified aligned selector")
        selector = joblib.load(weights)
        model,tokenizer = load_gector(BUNDLE,"cuda")
        from gector import load_verb_dict
        verbs = load_verb_dict(str(BUNDLE/"verb-form-vocab.txt"))
        rescore("select",model,tokenizer,verbs,selector)
        if not (ALIGNED/"chosen.json").exists():
            evaluation.select()
        if not (ALIGNED/"select/summary.json").exists():
            evaluation.report("select")
        if not (ALIGNED/"safety-lock.json").exists():
            safety.lock()
            safety.apply("select")
        print("Both working points locked",flush=True)
        for group in ["cweb","learner","viet"]:
            rescore(group,model,tokenizer,verbs,selector)
        print("Peak CUDA MiB",torch.cuda.max_memory_reserved()/2**20,flush=True)


if __name__ == "__main__":
    main()
