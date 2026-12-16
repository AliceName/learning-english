"""Select a rule on the old private selection set. No holdout labels enter decoding."""
from pathlib import Path
from collections import Counter
from itertools import product
import math
import sys

import evaluate_gec_selector as ev
from selector_data import ROOT, read, write, sha, dataset
from selector_keep_policy import load_blocks
from recall_data import HOME, PREV, parent
from recall_candidates import load

GRID = list(product((.40,.45,.50,.55,.60,.65,.70),("source","either","agree"),(1,2),("all","word")))
ARMS = ("current","veto","source","recall")
PROTOCOL = {
    "select":"Maximize recall, then precision and F0.5 on 2054 select sentences. Preserve veto F0.5 and installed precision. No extra clean edits. Require gain over veto. If none qualify retain veto and mark failure.",
    "accept":"Both new sets must improve recall vs installed and veto, retain installed precision and F0.5, introduce no newly changed clean sentences or extra edits on clean inputs vs veto. Retain two historical the deletions. Compare against veto F0.5 separately.",
    "cohorts":"W&I final train excluding training/threshold authors and all previously used sentence forms, and unused CWEB dev after excluding previous article training and reports. Regression only: W&I dev, Vietnamese and selection.",
    "constraints":"Frozen veto. Only one additional non-deletion, no conflicts with installed edits, no editing untouched sentences, require text safety and exact span realignment. Preserve the-deletion sentences.",
    "eligibility":"cut on best selector score, source only / either / both passes with support >=0.1, minimum surviving edits, allow punctuation or words only.",
    "grid":GRID,
    "ablation":"At the selected cutoff and scope consider only the source pass, without requiring confirmation.",
    "uncertainty":"Paired bootstrap by author or CWEB sentence, fixed pooled references, 2000 draws."
}


def code():
    return {p:sha(ROOT/p) for p in ("recall_candidates.py","recall_policy.py","recall_data.py","recall_score.py")}


def protocol():
    return dict(parameters=PROTOCOL,code=code(),veto=sha(PREV/"veto-lock.json"),
                freeze=sha(HOME/"freeze.json"),ref=sha(PREV/"select/ref.m2"))


def lock_protocol():
    parent()
    if (HOME/"protocol.json").exists():
        raise ValueError("Already locked")
    write(HOME/"protocol.json",protocol())


def verify():
    import json
    if read(HOME/"protocol.json")!=json.loads(json.dumps(protocol())):
        raise ValueError("Protocol changed")


def options(row, record):
    """Collect an edit and its evidence without reading any reference label."""
    keep = tuple(map(tuple,record["keep"]))
    if not keep or row["status"]!="ok" or record["surface"]==row["source"]:
        return []
    base = ev.base_keys(row)
    if (any(c in {"UNK","noop"} for _,_,c,_ in row["base"]) or
            any(not v and "the" in {s.lower() for s in row["words"][a:b]} for a,b,v in base)):
        return []
    scores = {}
    for j,pool in enumerate((row["proposals"],record["second"])):
        for a,b,v,p,_ in pool:
            e = (a,b,v)
            if not math.isfinite(p) or p<.1 or not v or not (0<=a<=b<=len(row["words"])) or b-a>1:
                continue
            old = " ".join(row["words"][a:b])
            if (any(ch.isdigit() for ch in v+old) or old==v or len(v.split())!=1
                    or (old.istitle() and a>0 and old.lower()!=v.lower())
                    or (v.istitle() and a>0 and old.lower()!=v.lower())
                    or any(ev.conflict(e,f) for f in base)):
                continue
            if a==b and v not in ev.INSERTABLE and v not in (",",".","?","!"):
                continue
            scores.setdefault(e,[0.,0.])[j]=p
    return [(e,*ps) for e,ps in scores.items() if max(ps)>=.4]


def pick(offers, n, params):
    cut, mode, anchors, family = params
    if n < anchors:
        return None
    ranked = []
    for e,p,q in offers:
        if family=="word" and not e[2].isalpha():
            continue
        if mode=="agree" and min(p,q)<.10:
            continue
        strength = p if mode=="source" else max(p,q)
        if strength>=cut:
            ranked.append((strength,p,q,e))
    return max(ranked)[-1] if ranked else None


def apply(ann,detok,row,record,edit):
    current = record["surface"]
    keep = tuple(map(tuple,record["keep"]))
    if edit is None or not keep or not edit[2] or current==row["source"] or row["status"]!="ok":
        return current
    if any(ev.conflict(edit,e) for e in ev.base_keys(row)):
        return current
    # A failed add must fall back to the veto result, never to a pre-veto output.
    base = dict(row,approved=current,base=[[a,b,"kept",v] for a,b,v in keep])
    return ev.accepted(ann,detok,base,(*keep,edit))


def coverage(stats,gold,row,record):
    """Oracle counts diagnose availability, never used by the selector."""
    base = set(ev.base_keys(row))
    kept = set(map(tuple,record["keep"]))
    first = {(a,b,t) for a,b,t,*_ in row["proposals"]}|set(map(tuple,record["diagnostic"]))
    second = {(a,b,t) for a,b,t,*_ in record["second"]}
    missed = gold-base
    spans = {e[:2] for e in first|second}
    stats.update(gold=len(gold),missed_installed=len(missed),missed_veto=len(gold-kept),
        lost_to_veto=len((gold&base)-kept),source_match=len(missed&first),new_context_match=len((missed-first)&second),
        right_span_wrong_replacement=sum(e[:2] in spans for e in missed-first-second),
        missing_span=sum(e[:2] not in spans for e in missed-first-second),
        missed_on_ineligible_sentences=len(missed) if not kept else 0,
        accessible=len(missed & {e for e,_,_ in options(row,record)}))


def select():
    verify()
    if (HOME/"choice.json").exists():
        raise ValueError("Thresholds already locked")
    previous = parent()["results"]["select"]
    if sha(PREV/"select/ref.m2") != previous["hashes"]["ref.m2"]:
        raise ValueError("Selection labels changed")
    control = previous["metrics"]["current"]
    veto = previous["metrics"]["veto"]
    rows,records,_=load("select")
    ann,detok=ev.evaluation_tools()
    ref = load_blocks(PREV/"select/ref.m2")
    stats,baseline=Counter(),Counter()
    grid = {params:Counter() for params in GRID}
    for row,record,d,block in zip(rows,records,dataset("select"),ref,strict=True):
        if d["id"]!=row["id"]:
            raise ValueError("Unpaired dev sample")
        gold = ev.signature(block)
        coverage(stats,gold,row,record)
        keep = set(map(tuple,record["keep"]))
        a,b,c = ev.counts(keep,gold)
        baseline.update(tp=a,fp=b,fn=c)
        pool = options(row,record)
        if not pool:
            continue
        cache = {}
        for params,totals in grid.items():
            e = pick(pool,len(keep),params)
            if e is None:
                continue
            if e not in cache:
                cache[e] = apply(ann,detok,row,record,e)!=record["surface"]
            if cache[e]:
                totals.update(match=int(e in gold),nonmatch=int(e not in gold),clean=int(d["clean"]))
    if any(baseline[k]!=veto[k] for k in baseline):
        raise ValueError("Veto output drift")
    table=[]
    for params,counts in grid.items():
        a,b=counts["match"],counts["nonmatch"]
        score=ev.metrics(veto["tp"]+a,veto["fp"]+b,veto["fn"]-a)
        table.append(dict(params=params,**score,match=a,nonmatch=b,new_on_clean=counts["clean"]))
    allowed=[s for s in table if s["match"] and s["precision"]>=control["precision"]
             and s["f05"]>=veto["f05"] and not s["new_on_clean"]]
    best=max(allowed,key=lambda x:(x["recall"],x["precision"],x["f05"])) if allowed else dict(
        params=(1.01,"source",1,"all"),**veto,match=0,nonmatch=0,new_on_clean=0)
    write(HOME/"grid.json",table)
    write(HOME/"choice.json",dict(selected=best,eligible=len(allowed),coverage=stats,protocol=sha(HOME/"protocol.json"),
                                 grid=sha(HOME/"grid.json"),pool=sha(HOME/"pass-select.json")))
    print("coverage",stats,"eligible",len(allowed),"best",best,flush=True)


def choice():
    verify()
    lock=read(HOME/"choice.json")
    if any(sha(HOME/f)!=lock[k] for f,k in (("grid.json","grid"),("protocol.json","protocol"),("pass-select.json","pool"))):
        raise ValueError("Selection changed")
    return lock


if __name__=="__main__":
    for task in sys.argv[1:]:
        {"freeze":lock_protocol,"select":select}[task]()
