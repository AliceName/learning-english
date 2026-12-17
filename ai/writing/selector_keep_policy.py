"""Secondary pre-reporting policy. Suppress a risky sole suggestion, never add an edit."""
from collections import Counter, defaultdict
import argparse
from pathlib import Path

from evaluate_gec_selector import (NOOP, DEST, observed, propose, read, write, sha,
                                   counts, signature, metrics, score_files, bootstrap)
from selector_data import VIET, W, dataset

GRID = [.005,.01,.02,.03,.04,.05,.06,.08,.10,.12,.15,.18,.20,.25,.30,.35,.40,.45,.50,.55,.60,.65,.70,.75,.80]


def abstain(r, threshold):
    return len(r["base"]) == 1 and not propose(r,threshold,1.01)


def load_blocks(path):
    return path.read_text(encoding="utf-8-sig").strip().split("\n\n")


def lock():
    if (DEST/"safety-lock.json").exists() or any((DEST/n/"summary.json").exists() for n in ["learner","viet","cweb"]):
        raise ValueError("Do not choose thresholds after reporting")
    rows = observed("select")
    data = dataset("select")
    refs = load_blocks(DEST/"select/ref.m2")
    table = []
    rule = dict(scope="Revert the sole deployed edit if the selector scores it below the threshold; protect deletions of the. No additions.",
                primary="Minimize changed clean select sentences under precision, recall, F0.5 gates; then maximize F0.5, then recall.",
                requirements="select precision and F0.5 at least incumbent; absolute recall loss <= 0.025; clean changes strictly lower. If none feasible show best F0.5 under recall constraint as failed diagnostic.",
                report="Both reporting sets must preserve precision and F0.5 and lose <= 0.025 recall with zero newly changed clean sentences. Report two known deletions.",
                grid=GRID, script=sha(Path(__file__)), selection=sha(DEST/"chosen.json"), dev=sha(DEST/"select/summary.json"))
    write(DEST/"safety-protocol.json",rule)
    for t in [0.0,*GRID]:
        pool = Counter()
        for r,d,ref in zip(rows,data,refs,strict=True):
            if r["id"] != d["id"]:
                raise ValueError("Bad alignment")
            skip = abstain(r,t)
            pred = set() if skip else {(a,b,v) for a,b,_,v in r["base"]}
            tp,fp,fn = counts(pred,signature(ref))
            pool.update(tp=tp,fp=fp,fn=fn,clean=int(d["clean"] and r["source"]!=r["approved"] and not skip),reverted=int(skip))
        table.append(dict(metrics(pool["tp"],pool["fp"],pool["fn"]),threshold=t,clean=pool["clean"],reverted=pool["reverted"]))
    base = table[0]
    if any(base[k] != read(DEST/"chosen.json")["control"][k] for k in ["tp","fp","fn","clean"]):
        raise ValueError("Inconsistent control")
    trials = [p for p in table[1:] if p["reverted"] and p["recall"] >= base["recall"]-.025]
    valid = [p for p in trials if p["precision"] >= base["precision"] and p["f05"] >= base["f05"] and p["clean"]<base["clean"]]
    winner = max(valid,key=lambda p:(-p["clean"],p["f05"],p["recall"])) if valid else max(trials,key=lambda p:p["f05"])
    write(DEST/"safety-grid.json",table)
    result = dict(selected=winner,control=base,eligible=len(valid),grid_sha=sha(DEST/"safety-grid.json"),spec=sha(DEST/"safety-protocol.json"))
    write(DEST/"safety-lock.json",result)
    print(result)


def fixed_gold(block):
    out = defaultdict(set)
    for line in block.splitlines()[1:]:
        sp,cat,value,_,_,coder = line.split("|||")
        group = out[int(coder)]
        if cat not in ("noop","UNK"):
            a,b = map(int,sp[2:].split())
            group.add((a,b,value))
    return [out[k] for k in sorted(out)]


def apply(name):
    folder = DEST/name
    rule = read(DEST/"safety-protocol.json")
    point = read(DEST/"safety-lock.json")
    if (sha(Path(__file__)) != rule["script"] or sha(DEST/"chosen.json") != rule["selection"]
           or sha(DEST/"safety-protocol.json") != point["spec"] or sha(DEST/"safety-grid.json") != point["grid_sha"]):
        raise ValueError("Policy drift")
    report = read(folder/"summary.json")
    for file in ["ref.m2","current.m2","selected.m2"]:
        if sha(folder/file) != report["hashes"][file]:
            raise ValueError("Paired set changed")
    rows = observed(name)
    refs = load_blocks(folder/"ref.m2")
    current = load_blocks(folder/"current.m2")
    if name == "viet":
        data = [dict(id=r["id"],clean=r["text"]==r["corrected_text"],user=r["user_id"])
                for r in read(W/"benchmark-v3/data.json")["edits"]]
    else:
        data = dataset(name)
    nref = len(fixed_gold(refs[0]))
    sums = [[0,0,0] for _ in range(nref)]
    groups = defaultdict(lambda:[[0,0,0],[0,0,0]])
    outputs, log = [], []
    stats = Counter()
    for i,(r,d,ref,old) in enumerate(zip(rows,data,refs,current,strict=True)):
        skip = abstain(r,point["selected"]["threshold"])
        if r["id"] != d["id"] or (skip and r["approved"]==r["source"]):
            raise ValueError("Unsafe revert or bad alignment")
        new = old.splitlines()[0]+"\n"+NOOP if skip else old
        outputs.append(new)
        gold = fixed_gold(ref)
        a,b = signature(old),signature(new)
        if len(gold)!=nref or not b.issubset(a):
            raise ValueError("Unexpected references or new edits")
        union = set.union(*gold)
        if skip:
            log.append(dict(id=r["id"],index=i,removed=sorted(a),matched=bool(a & union),clean=d["clean"]))
        stats.update(reverted=int(skip),prevented=int(skip and d["clean"]),
                     changed_clean=int(d["clean"] and not skip and r["approved"]!=r["source"]),
                     lost_match=len((a-b)&union),removed_unmatched=len((a-b)-union))
        for j,t in enumerate(gold):
            for arm,pred in enumerate((a,b)):
                for k,value in enumerate(counts(pred,t)):
                    groups[d.get("user",d["id"])][arm][k]+=value
                    if arm==1:
                        sums[j][k]+=value
    hyp = folder/"safety.m2"
    hyp.write_text("\n\n".join(outputs)+"\n\n",encoding="utf-8")
    score = score_files(hyp,folder/"ref.m2",folder/"safety.txt")["overall"]
    if name=="select" and any(score[k]!=point["selected"][k] for k in ("tp","fp","fn")):
        raise ValueError("Development count mismatch")
    known = {}
    if name=="viet":
        for index,pos in [(44,27),(105,24)]:
            e = (pos,pos+1,"")
            known[index] = all(e in signature(blocks[index-1]) for blocks in (refs,current,outputs,load_blocks(folder/"selected.m2")))
    result = dict(score=score, changes=stats, fixed=[metrics(*triple) for triple in sums], historical_the=known,
                  bootstrap=bootstrap(groups),sha=sha(hyp), lock=sha(DEST/"safety-lock.json"))
    write(folder/"safety-differences.private.json",log)
    write(folder/"safety.json",result)
    print(name,score,stats,known)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("groups",nargs="+",choices=["lock","select","cweb","learner","viet"])
    for group in parser.parse_args().groups:
        lock() if group=="lock" else apply(group)
