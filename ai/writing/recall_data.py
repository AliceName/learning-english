"""Lock fresh sentence sets and collect only installed GECToR predictions in a private folder."""
from collections import Counter
from pathlib import Path
import sys
from unittest.mock import patch
import joblib

from selector_data import (H, ROOT, BUNDLE, CORPUS, W, WI, PINS, sha, read, write,
                           tsv, key, dataset, parse, blocks, identities, old_keys)
from veto_data import OUT as PREV, ALIGNED, holdout
from veto_policy import locked
from train_gec_selector import offline
import replay_gec_selector as replay

HOME = W/"gector-recall-20261213"
REPORT = ROOT.parents[1]/"reports/thu-hoi-gec-2026-12-13.json"
DIGEST = "349c3e43881eb33d0e369fabb88777754da709431f8318ab5991353d791d0694"
WI_FINAL = WI/"user-prompt-final-versions/en-writeandimprove2024-final-versions-train-sentences.m2"
FRESH = ("learners","web")
SOURCES = {
    WI_FINAL:"6cccfd523510869be258c9d0acf57daebe369c49dfad810f390b1fcf32e70878",
    WI_FINAL.with_suffix(".ids"):"68968c7fe9e11f8d3b879e3a05b120b95911e3f93c678484cf6fca454e4c3110",
    H/"CWEB-G.dev.m2":"76ca55795a76c32916d84bb13174d4701031d78fa1c88989bddf1d8aee8b6592",
    H/"CWEB-S.dev.m2":"aaf1bdeeb0271675ae75804fcdd73058e4069de36c7870fd384f9b40aefcc50d",
}


def parent():
    if sha(REPORT) != DIGEST:
        raise ValueError("Previous evidence changed")
    prev = read(REPORT)
    if any(sha(ROOT/f)!=h for f,h in prev["scripts"].items()) or locked()!=prev["selection"]:
        raise ValueError("Previous code or veto changed")
    return prev


def partitions():
    old = old_keys()
    writers, earlier, tasks, pairs = set(),set(),set(),set()
    for name in ("fit","select","learner","cweb","dev","reserved"):
        for r in holdout(name) if name in ("dev","reserved") else dataset(name):
            old.update(identities(r))
            if name in ("fit","select"):
                writers.add(r["user"])
                tasks.add(r["prompt"])
            elif "user" in r:
                earlier.add(r["user"])
                pairs.add((r["user"],r["prompt"]))
    # Explicitly exclude all previous test references, not only the subsets scored.
    for path in (H/"CWEB-G.test.m2",H/"CWEB-S.test.m2",next(p for p in PINS if "final-versions-dev" in p.name)):
        for block in blocks(path):
            old.update(identities(parse(block,"",path.parent==H)))
    meta = {r["public_essay_id"]:r for r in tsv(CORPUS.read_text(encoding="utf-8-sig"))}
    seen = set()
    for name in FRESH:
        rows, counts = [], Counter()
        for path in ([WI_FINAL] if name=="learners" else [p for p in SOURCES if p.parent==H]):
            texts = blocks(path)
            ids = path.with_suffix(".ids").read_text(encoding="utf-8-sig").splitlines() if name=="learners" else [None]*len(texts)
            for i,(block,essay) in enumerate(zip(texts,ids,strict=True)):
                if essay is not None:
                    m = meta[essay]
                    if m["split"]!="train" or m["is_final_version"].upper()!="TRUE":
                        raise ValueError("Unexpected W&I data")
                    u,p = m["public_user_id"],m["public_prompt_id"]
                    if u in writers:
                        counts["author"]+=1
                        continue
                r = parse(block,f"{path.stem}:{i+1}",name=="web")
                if essay is not None:
                    r.update(essay=essay,user=u,prompt=p)
                keys = identities(r)
                if not key(" ".join(r["words"])) or keys & old:
                    counts["old_or_empty"]+=1
                elif keys & seen:
                    counts["duplicate"]+=1
                else:
                    seen.update(keys)
                    rows.append(r)
        summary = dict(excluded=counts,n=len(rows),clean=sum(r["clean"] for r in rows))
        if name=="learners":
            users = {r["user"] for r in rows}
            prompts = {r["prompt"] for r in rows}
            if users & writers:
                raise ValueError("Author leak")
            summary.update(users=len(users),authors_in_previous_reports=len(users&earlier),
                           prompts=len(prompts),prompts_in_fit_or_selection=len(tasks&prompts),
                           essays=len({r["essay"] for r in rows}),
                           sentences_with_previous_author_prompt=sum((r["user"],r["prompt"]) in pairs for r in rows))
        yield name,rows,summary


def freeze():
    parent()
    for path,pin in {**PINS,**SOURCES}.items():
        if sha(path)!=pin:
            raise ValueError(path.name)
    HOME.mkdir(exist_ok=False)
    record = dict(source={p.name:h for p,h in SOURCES.items()},previous=DIGEST,script=sha(Path(__file__)),groups={})
    for name,rows,summary in partitions():
        f=HOME/f"{name}.private.json"
        write(f,rows)
        record["groups"][name]=dict(**summary,sha=sha(f))
        print(name,summary,flush=True)
    write(HOME/"freeze.json",record)
    write(HOME/"trained.json",read(ALIGNED/"trained.json"))


def data(name):
    lock=read(HOME/"freeze.json")
    f=HOME/f"{name}.private.json"
    if sha(Path(__file__))!=lock["script"] or sha(f)!=lock["groups"][name]["sha"]:
        raise ValueError("Holdout changed")
    return read(f)


def run():
    prev=parent()
    offline()
    import torch
    torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False
    torch.set_num_threads(4)
    if sha(ALIGNED/"selector.joblib")!=prev["classifier"] or sha(HOME/"trained.json")!=sha(ALIGNED/"trained.json"):
        raise ValueError("Weights changed")
    selector=joblib.load(ALIGNED/"selector.joblib")
    system=replay.engine()
    from gector import load_verb_dict
    verbs=load_verb_dict(str(BUNDLE/"verb-form-vocab.txt"))
    with patch.object(replay,"DEST",HOME),patch.object(replay,"dataset",data):
        for name in FRESH:
            replay.run_one(system,selector,verbs,name)
    print("peak_MiB",torch.cuda.max_memory_reserved()/2**20)


if __name__=="__main__":
    for arg in sys.argv[1:]:
        {"freeze":freeze,"run":run}[arg]()
