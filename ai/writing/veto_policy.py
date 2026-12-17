"""A deletion-only filter of existing suggestions. No human labels are used at decision time."""
from collections import Counter
from itertools import product
from pathlib import Path
from unittest.mock import patch

import evaluate_gec_selector as ev
from selector_keep_policy import load_blocks
from veto_data import OUT, ALIGNED, parents, read, write, sha, dataset

SINGLE = (.10, .20, .30, .40, .50, .60, .70)
MULTI = (.05, .10, .15, .20, .25, .30, .35)
FIXED = (.30, .30)
PROTECTED = frozenset({"SPELL","PREP"})
SCOPE = {
    "reference": "Use the frozen top-10 classifier. Disable additions. Retain SPELL, PREP, unscored edits and sentences deleting the.",
    "fixed": FIXED,
    "grid": [SINGLE, MULTI],
    "selection": "On select, require P and F0.5 >= installed, clean touched <= previous balanced, recall loss <= 1.5 pp vs installed. Maximize F0.5, then fewer clean changes, then recall. If none, report fixed as ineligible.",
    "accept": "On dev and reserved separately require P and F0.5 >= installed, recall loss <= 1.5 pp, fewer clean sentences touched than installed, zero additions, zero SPELL/PREP losses. Retain the two historical deletions.",
    "comparison": "For a gain over balanced require F0.5 >= balanced and no more clean changes on both. Report fixed regardless. Do not choose using reporting scores.",
    "uncertainty": "Paired bootstrap by writer, 2000 samples. CWEB sensitivity only, fixed pooled references by sentence."
}


def protected(label):
    return bool(PROTECTED.intersection(label.split(":")))


def veto(row, thresholds):
    current = ev.base_keys(row)
    if not current or row["status"] != "ok" or row["source"] == row["approved"]:
        return current
    if any(not text and any(w.lower()=="the" for w in row["words"][a:b]) for a,b,text in current):
        return current
    scores = {(a,b,text):p for a,b,text,p,_ in row["proposals"]}
    cut = thresholds[0 if len(current) == 1 else 1]
    return tuple(e for e,(_,_,category,_) in zip(current,row["base"],strict=True)
                 if protected(category) or category in {"UNK","noop"} or not scores.get(e,1.0) < cut)


def decide(ann, detok, row, thresholds):
    return ev.accepted(ann, detok, row, veto(row,thresholds))


def observed(name, directory):
    with patch.object(ev, "DEST", directory):
        rows = ev.observed(name)
    if directory == ALIGNED:
        expected = parents()["results"][name]["sha"]["observations"]
        if sha(directory/f"observed-{name}.private.jsonl") != expected:
            raise ValueError("Unexpected archived predictions")
    return rows


def eligible(m, base, old):
    return (m["changes"] > 0 and m["precision"] >= base["precision"] and m["f05"] >= base["f05"]
            and m["clean"] <= old["clean"] and m["recall"] >= base["recall"]-.015)


def select():
    report = parents()
    lock = OUT/"veto-lock.json"
    if lock.exists() or any((OUT/n/"results.json").exists() for n in ("dev","reserved")):
        raise ValueError("Already chosen")
    config = dict(spec=SCOPE, script=sha(Path(__file__)), data=sha(OUT/"freeze.json"),
                  parent=sha(ALIGNED/"selector.joblib"), selection=sha(ALIGNED/"chosen.json"))
    write(OUT/"veto-protocol.json", config)
    ref = ALIGNED/"select/ref.m2"
    if sha(ref) != report["results"]["select"]["sha"]["ref.m2"]:
        raise ValueError("Unexpected selection reference")
    table = {pair: Counter() for pair in product(SINGLE,MULTI)}
    table[(0.,0.)] = Counter()
    ann,detok = ev.evaluation_tools()
    rows = observed("select",ALIGNED)
    for row,label,block in zip(rows,dataset("select"),load_blocks(ref),strict=True):
        if row["id"] != label["id"] or row["source"] != detok(label["words"]):
            raise ValueError("Out-of-order sample")
        gold = ev.signature(block)
        before = ev.base_keys(row)
        cache = {}
        for cut, tot in table.items():
            plan = veto(row,cut)
            if plan not in cache:
                result = ev.accepted(ann,detok,row,plan)
                edits = set(before if result == row["approved"] else plan)
                tp,fp,fn = ev.counts(edits,gold)
                cache[plan] = dict(tp=tp,fp=fp,fn=fn,clean=int(label["clean"] and result!=row["source"]),
                                   changes=int(result!=row["approved"]))
            tot.update(cache[plan])
    def summary(cut,c):
        return dict(ev.metrics(c["tp"],c["fp"],c["fn"]),clean=c["clean"],changes=c["changes"],cut=cut)
    base = report["lock"]["control"]
    old = report["lock"]["selected"]
    if any(table[0.,0.][k] != base[k] for k in ("tp","fp","fn","clean")):
        raise ValueError("Selection baseline shifted")
    scores = [summary(k,v) for k,v in table.items() if k!=(0.,0.)]
    usable = [m for m in scores if eligible(m,base,old)]
    fixed = summary(FIXED,table[FIXED])
    chosen = max(usable,key=lambda m:(m["f05"],-m["clean"],m["recall"])) if usable else fixed
    write(OUT/"grid.json",scores)
    write(lock,dict(chosen=chosen, fixed=fixed, valid=len(usable),grid=sha(OUT/"grid.json"),
                    protocol=sha(OUT/"veto-protocol.json")))
    print("Eligible",len(usable),"fixed",fixed,"chosen",chosen)


def locked():
    parents()
    lock = read(OUT/"veto-lock.json")
    config = read(OUT/"veto-protocol.json")
    if (sha(OUT/"veto-protocol.json") != lock["protocol"] or sha(OUT/"grid.json") != lock["grid"]
            or sha(Path(__file__)) != config["script"] or sha(OUT/"freeze.json") != config["data"]
            or sha(ALIGNED/"selector.joblib") != config["parent"] or sha(ALIGNED/"chosen.json") != config["selection"]):
        raise ValueError("Selector protocol drift")
    return lock


if __name__ == "__main__":
    select()
