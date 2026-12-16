"""Freeze unused W&I sentences. Decode both frozen parent outputs without seeing any labels."""
from collections import Counter
import json
from pathlib import Path
import sys
from unittest.mock import patch

from selector_data import (PINS, ROOT, W, CORPUS, DEST, SETTINGS, BUNDLE, read, write, sha, key,
                           identities, dataset, old_keys, parse, blocks, wi, tsv)
from run_aligned_selector import ALIGNED
import replay_gec_selector as replay
from train_gec_selector import offline


OUT = W / "gector-veto-20261213"
PREVIOUS = ROOT.parents[1] / "reports/bo-chon-gec-2026-12-13.json"
PREVIOUS_SHA = "38803d2196f5f8dd17c7fb83ecd022492a776fa72104e920f9498c7b083bb8be"
GROUPS = ("dev", "reserved")


def parents():
    if sha(PREVIOUS) != PREVIOUS_SHA:
        raise ValueError("Unexpected previous report")
    report = read(PREVIOUS)
    for name, pin in report["code"].items():
        if sha(ROOT/name) != pin:
            raise ValueError(f"Prior experiment changed: {name}")
    if (sha(SETTINGS) != report["active_sha"] or read(ALIGNED/"chosen.json") != report["lock"]
            or sha(ALIGNED/"selector.joblib") != report["aligned_train"]["model"]
            or sha(ALIGNED/"freeze.json") != report["protocol"]["split"]
            or sha(DEST/"freeze.json") != report["inputs"]["parent_split"]):
        raise ValueError("Unexpected service settings, model or threshold")
    return report


def collect():
    forbidden = old_keys()
    used = {name: dataset(name) for name in ("fit","select","learner","cweb")}
    train_authors = {r["user"] for name in ("fit","select") for r in used[name]}
    used_authors = train_authors | {r["user"] for r in used["learner"]}
    train_prompts = {r["prompt"] for r in used["fit"]}
    for records in used.values():
        for row in records:
            forbidden.update(identities(row))
    # Exclude corrected forms of the final dev references as well as their sources.
    final = next(p for p in PINS if "final-versions-dev" in p.name)
    for block in blocks(final):
        forbidden.update(identities(parse(block, "final")))
    meta = {r["public_essay_id"]:r for r in tsv(CORPUS.read_text(encoding="utf-8-sig"))}
    for split, name in zip(("dev","train"), GROUPS, strict=True):
        rows, excluded = [], Counter()
        ids = wi(split).with_suffix(".ids").read_text(encoding="utf-8-sig").splitlines()
        for i,(essay,block) in enumerate(zip(ids,blocks(wi(split)),strict=True)):
            item = meta[essay]
            if item["split"] != split or item["is_first_version"].upper() != "TRUE":
                raise ValueError("Unexpected essay metadata")
            author, prompt = item["public_user_id"], item["public_prompt_id"]
            if author in train_authors or (split=="train" and author in used_authors):
                excluded["author"] += 1
                continue
            row = parse(block, f"wi-{split}-{i}")
            keys = identities(row)
            if not key(" ".join(row["words"])) or keys & forbidden:
                excluded["duplicate_or_empty"] += 1
                continue
            row.update(user=author,prompt=prompt,essay=essay,unseen_author=author not in used_authors)
            rows.append(row)
            forbidden.update(keys)
        authors = {r["user"] for r in rows}
        tasks = {r["prompt"] for r in rows}
        if not rows or authors & train_authors or (name=="reserved" and authors & used_authors):
            raise ValueError("Invalid holdout")
        yield name, rows, dict(source=split,available=len(ids),excluded=excluded,n=len(rows),
            clean=sum(r["clean"] for r in rows),writers=len(authors),new_writers=len(authors-used_authors),
            new_writer_sentences=sum(r["unseen_author"] for r in rows),essays=len({r["essay"] for r in rows}),
            prompts=len(tasks),prompts_in_fit=len(tasks & train_prompts))
        used_authors.update(authors)


def prepare():
    parents()
    for path,pin in PINS.items():
        if sha(path) != pin:
            raise ValueError(f"Input changed: {path.name}")
    OUT.mkdir(exist_ok=True)
    if (OUT/"freeze.json").exists():
        raise ValueError("Locked holdout already exists")
    summary = {}
    for name, rows, stats in collect():
        path = OUT/f"{name}.private.json"
        write(path,rows)
        summary[name] = dict(**stats,sha=sha(path))
        print(name,stats,flush=True)
    write(OUT/"freeze.json",dict(previous=PREVIOUS_SHA,script=sha(Path(__file__)),groups=summary))


def holdout(name):
    lock = read(OUT/"freeze.json")
    file = OUT/f"{name}.private.json"
    if (lock["script"] != sha(Path(__file__)) or lock["previous"] != PREVIOUS_SHA
            or sha(file) != lock["groups"][name]["sha"]):
        raise ValueError("Changed holdout")
    return read(file)


def replay_new():
    import joblib
    parents()
    offline()
    import torch
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    torch.set_num_threads(4)
    model = joblib.load(ALIGNED/"selector.joblib")
    system = replay.engine()
    from gector import load_verb_dict
    verbs = load_verb_dict(str(BUNDLE/"verb-form-vocab.txt"))
    # replay.run_one records the training digest relative to its output folder.
    with patch.object(replay,"DEST",OUT), patch.object(replay,"dataset",holdout):
        write(OUT/"trained.json",read(ALIGNED/"trained.json"))
        if sha(OUT/"trained.json") != sha(ALIGNED/"trained.json"):
            raise ValueError("Training information drift")
        for name in GROUPS:
            replay.run_one(system,model,verbs,name)
    print("peak_MiB",torch.cuda.max_memory_reserved()/2**20,flush=True)


if __name__ == "__main__":
    for action in sys.argv[1:]:
        {"freeze":prepare, "replay":replay_new}[action]()
