"""Run the installed sentence corrector and the frozen selector in an isolated process."""
import argparse
from collections import Counter
from contextlib import redirect_stdout
from functools import lru_cache
import io
import json
import os
from pathlib import Path
import re
from time import perf_counter
from unittest.mock import patch

import joblib
from selector_data import BUNDLE, DEST, ROOT, SETTINGS, W, dataset, read, sha, write
from train_gec_selector import candidates, offline


def checked_selector():
    protocol = read(DEST/"training-protocol.json")
    trained = read(DEST/"trained.json")
    if (sha(DEST/"training-protocol.json") != trained["protocol"] or sha(DEST/"freeze.json") != protocol["split"]
            or sha(DEST/"selector.joblib") != trained["model"]
            or sha(ROOT/"train_gec_selector.py") != protocol["script"]
            or sha(ROOT/"audit_gector_topk.py") != protocol["proposal_code"]):
        raise ValueError("Unverified selector")
    return joblib.load(DEST/"selector.joblib")


def engine():
    from writing_approved import DEFAULT_CEFR, load_profile
    from approved_article.local_decode import install
    from approved_article.request_reuse import install as reuse
    cfg = read(SETTINGS)["approvedProfile"]
    system, feedback = load_profile(cfg, DEFAULT_CEFR)
    args = cfg["latencyOptimization"]
    if (sha(ROOT/"approved_article/local_decode.py") != args["sourceSha256"]
            or sha(ROOT/"approved_article/request_reuse.py") != cfg["requestReuse"]["sourceSha256"]):
        raise ValueError("Unverified optimizations")
    install(system, feedback, BUNDLE, args)
    reuse(system)
    system.gec.run_name += "+request-reuse-v1+len-v1"
    system.guard_version += "+request-reuse-v1"
    # Cache on CPU only within this process. The spelling resolver below never pools distinct essays.
    ann = system.gec.ann
    ann.parse = lru_cache(512)(ann.parse)
    return system


def postprocess(system, source, proposed):
    from gec_postedit import add_rule_fixes
    from gec_safety import correction_rejection_reason
    core = re.sub(r"\b(do|does|did|is|are|was|were|has|have|had|ca|could|wo|would|should|must|need|dare|sha|ai|might|may)\s*n\s*(['’])\s*t\b",
                  r"\1n\2t", proposed.strip(), flags=re.IGNORECASE)
    if not core:
        return source, "incomplete"
    if correction_rejection_reason(source, core) in (None, "nonword"):
        core, _ = system.edit_guard(source, core)
        core = add_rule_fixes(core)
    return (source, "rejected") if correction_rejection_reason(source, core) else (core, "ok")


def deployed(system, texts, essay_ids):
    from approved_article import refinement
    correct = refinement.resolve
    def isolated(parse, rows, _, by_row):
        return correct(parse, rows, essay_ids, by_row)
    with redirect_stdout(io.StringIO()), patch.object(refinement,"resolve",isolated):
        raw = system.gec.correct_batch(texts)
    return [(out, *(postprocess(system, text, out) if status == "ok" else (text, status)))
            for text, (out,status) in zip(texts, raw, strict=True)]


def reviewed(rows):
    # The historical subset is for checking regressions only, never for choosing a threshold.
    if rows == "viet":
        base = W/"benchmark-v3/data.json"
        if sha(base) != "81c876e9c600c78b2e6e3ebbdac4425e694c11a1176840aab75ff541cdea85bb":
            raise ValueError("Vietnamese data changed")
        return [dict(id=x["id"], text=x["text"], essay=x["essay_id"]) for x in read(base)["edits"]]
    return [dict(id=r["id"], words=r["words"], essay=r.get("essay",r["id"])) for r in dataset(rows)]


def extract(system, selector, verbs, name, rows, index, cpu_check):
    import numpy as np
    import torch
    from gec_evaluation import m2_block
    from approved_article.proposals import parse
    g = system.gec
    model = g.model.model
    texts = [r["text"] if "text" in r else g.detok(r["words"]) for r in rows]
    essay_ids = [r["essay"] for r in rows]
    if any(not s.strip() for s in texts):
        raise ValueError("Blank source")
    if cpu_check:
        model.cpu()
        g.model.device = model.device
        control = deployed(system,texts,essay_ids)
    if model.device.type != "cuda":
        model.cuda()
        g.model.device = model.device
    with torch.inference_mode():
        active = deployed(system,texts,essay_ids)
    if cpu_check and active != control:
        raise ValueError(f"CPU/CUDA control mismatch in {name} batch {index}")
    records, positions, batch = [], [], []
    for j, (s, (raw, approved, status)) in enumerate(zip(texts,active,strict=True)):
        words = [t.text for t in g.ann.nlp.make_doc(s) if not t.is_space]
        base = parse(m2_block(g.ann,s,approved)) if approved != s else []
        if base:
            positions.append(j)
            batch.append(words)
        records.append(dict(id=rows[j]["id"], source=s, words=words, raw=raw, approved=approved, status=status,
                            base=base, proposals=[]))
    features, order = [], []
    for j, choices in zip(positions,candidates(model,g.tokenizer,batch,verbs),strict=True):
        if choices is None:
            continue
        for event, x in choices.items():
            features.append(x)
            order.append((j,event,x[1]))
    if features:
        probs = selector.predict_proba(np.asarray(features,dtype=np.float32))[:,1]
        for (j,event,rank), p in zip(order,probs,strict=True):
            records[j]["proposals"].append([*event,float(p),rank])
    return records


def run_one(system, selector, verbs, name):
    rows = reviewed(name)
    path = DEST/f"observed-{name}.private.jsonl"
    meta = DEST/f"observed-{name}.json"
    pin = dict(script=sha(Path(__file__)), trained=sha(DEST/"trained.json"), freeze=sha(DEST/"freeze.json"),
               run=system.gec.run_name, guard=system.guard_version, n=len(rows))
    if meta.exists():
        if read(meta)["pin"] != pin or sha(path) != read(meta)["sha"]:
            raise ValueError("Observation checkpoint changed")
        return
    start = perf_counter()
    size = 16
    statuses = Counter()
    if path.exists():
        raise ValueError("Do not overwrite a partial replay")
    with path.open("x",encoding="utf-8") as out:
        for i in range(0,len(rows),size):
            batch = rows[i:i+size]
            values = extract(system, selector, verbs, name, batch, i, i==0)
            statuses.update(r["status"] for r in values)
            for r in values:
                out.write(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n")
            out.flush()
            if not i % 256:
                print(name,i+len(batch),round(perf_counter()-start,2),flush=True)
    write(meta,dict(pin=pin,sha=sha(path),status=statuses,cpu_exact=min(size,len(rows)),seconds=perf_counter()-start))
    print(name,"completed",len(rows),flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("groups", nargs="+", choices=("select","learner","cweb","viet"))
    args = parser.parse_args()
    offline()
    selector = checked_selector()
    import torch
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    print("Loading isolated approved profile",flush=True)
    system = engine()
    from gector import load_verb_dict
    verbs = load_verb_dict(str(BUNDLE/"verb-form-vocab.txt"))
    for name in args.groups:
        if name != "select" and not (DEST/"chosen.json").is_file():
            raise ValueError("Lock the working point before running reporting sets")
        run_one(system,selector,verbs,name)
    print("Peak CUDA MiB",torch.cuda.max_memory_reserved()/2**20)


if __name__ == "__main__":
    main()
