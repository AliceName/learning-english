"""Replay the prior locked controls. Score only learner-visible hints after the per-essay cap."""
from collections import Counter,defaultdict
from pathlib import Path
import sys

from guided_feedback import DIRECT,LIMIT,SENTENCE_CUTS,focus,prioritize
from recall_candidates import load
from recall_score import inputs
from recall_data import HOME,PREV,ALIGNED,parent
from selector_data import W,ROOT,SETTINGS,sha,read,write
from selector_keep_policy import fixed_gold,load_blocks
from evaluate_gec_selector import signature,metrics

OUT=W/"guided-20261213"
REPORT=ROOT.parents[1]/"reports"
PRIOR=REPORT/"recall-gec-2026-12-13.json"
BASE="ba4dfe6b47edabd1f1bbb2088a9528a170fdb463eda6ae765cff1a6875ac30bf"
VIET=W/"benchmark-v3/data.json"
VIET_PIN="81c876e9c600c78b2e6e3ebbdac4425e694c11a1176840aab75ff541cdea85bb"
NAMES=("select","viet","dev","learners","web")


def verify():
    if sha(PRIOR)!=BASE or sha(VIET)!=VIET_PIN:
        raise ValueError("Historical snapshot changed")
    base=read(PRIOR)
    if (sha(SETTINGS)!=base["profile"] or base["classifier"]!=sha(ALIGNED/"selector.joblib")
            or parent()["selection"]["chosen"]!=base["veto"]):
        raise ValueError("Parent drift")
    return base


def collect(name,base):
    labels,ref=inputs(name)
    rows,records,info=load(name)
    expected=base["results"][name]
    m2=HOME/name/"veto.m2"
    if (sha(m2)!=expected["hypotheses"]["veto"] or sha(ref)!=expected["reference"]
            or info["sha"]!=expected["observations"] or sha(HOME/f"pass-{name}.json")!=expected["pools"]):
        raise ValueError("Unexpected reference or output")
    if name=="viet":
        for d,r in zip(labels,read(VIET)["edits"],strict=True):
            if d["id"]!=r["id"]:
                raise ValueError("VN order mismatch")
            d["essay"]=r["essay_id"]
    result=[]
    for i,(row,d,record,original,gold) in enumerate(zip(rows,labels,records,load_blocks(m2),load_blocks(ref),strict=True)):
        if row["id"]!=d["id"] or record["id"]!=row["id"]:
            raise ValueError("ID mismatch")
        prior=signature(original)
        if not prior.issubset(set(map(tuple,record["keep"]))):
            raise ValueError("Prior edits changed")
        result.append((d.get("essay",d["id"]),row,prior,d["clean"],set.union(*fixed_gold(gold))))
    return result


def ratio(num,den):
    return num/den if den else None


def evaluate(rows,cut):
    groups=defaultdict(list)
    prior=Counter()
    for i,(essay,row,kept,clean,gold) in enumerate(rows):
        groups[essay].append(focus(i,row,kept,cut))
        prior.update(edits=len(kept),matches=len(gold&kept),flagged=bool(kept),
                     marked_clean=bool(kept) and clean,gold=len(gold),clean=clean)
    n=len(rows)-prior["clean"]
    direct,review,all_items,uncapped=Counter(),Counter(),Counter(),Counter()
    for items in groups.values():
        visible=prioritize(items)
        for item in items:
            if item:
                uncapped.update(total=1,hit=not rows[item.index][3])
        all_items.update(essays_with_feedback=int(bool(visible)))
        direct.update(essays_with_direct=int(any(c.direct for c in visible)))
        for item in visible:
            _,row,kept,clean,gold=rows[item.index]
            assert item.edit in kept
            all_items.update(flagged=1,flagged_clean=clean,flagged_with_error=not clean)
            if item.direct:
                direct.update(count=1,matched=item.edit in gold,on_clean=clean)
            else:
                review.update(count=1,with_error=not clean,same_span=any(e[:2]==item.edit[:2] for e in gold))
    tp=direct["matched"]
    edit=metrics(tp,direct["count"]-tp,prior["gold"]-tp)
    tp=all_items["flagged_with_error"]
    sentence=metrics(tp,all_items["flagged_clean"],n-tp)
    return dict(n=len(rows),units=len(groups),prior=prior,threshold=cut,direct=dict(direct),review=dict(review),
                visible=dict(all_items),direct_edit=edit,flagged_sentence=sentence,
                direct_clean_rate=ratio(direct["on_clean"],prior["clean"]),
                review_sentence_precision=ratio(review["with_error"],review["count"]),
                uncapped_sentence=metrics(uncapped["hit"],uncapped["total"]-uncapped["hit"],n-uncapped["hit"]))


def pins():
    return dict(sha=sha(Path(__file__)),policy_sha=sha(ROOT/"guided_feedback.py"),report=BASE,
                direct=DIRECT,cap=LIMIT,selector=sha(ALIGNED/"selector.joblib"),veto=sha(PREV/"veto-lock.json"))


def check_lock():
    lock=read(OUT/"locked.json")
    if pins()!=lock["pins"] or sha(OUT/"selection.json")!=lock["selection"]:
        raise ValueError("Guidance changed")
    return lock


def select():
    if (OUT/"locked.json").exists():
        raise ValueError("Already selected")
    OUT.mkdir(exist_ok=True)
    rows=collect("select",verify())
    trials=[evaluate(rows,c) for c in SENTENCE_CUTS]
    allowed=[r for r in trials if r["review_sentence_precision"] is not None and
             r["review_sentence_precision"]>=.90 and r["direct_edit"]["precision"]>=.90
             and r["direct_clean_rate"]<=.03]
    winner=max(allowed,key=lambda r:(r["flagged_sentence"]["recall"],r["flagged_sentence"]["precision"])) if allowed else trials[-1]
    write(OUT/"selection.json",trials)
    lock=dict(pins=pins(),eligible=len(allowed),cut=winner["threshold"],selection=sha(OUT/"selection.json"),
              criterion="Maximize visible sentence recall on select at >=90% direct and review precision, <=3% direct changes on clean sentences. Ineligible if none qualify.",
              gates="Display direct precision and review sentence precision >=90%, sentence recall >=70% after cap, direct error on clean <=3%. No automatic release.")
    write(OUT/"locked.json",lock)
    print(lock["eligible"],lock["cut"],winner)


def report():
    base=verify()
    lock=check_lock()
    results={}
    for name in NAMES:
        s=evaluate(collect(name,base),lock["cut"])
        s["unit"]="sentence" if name=="web" else "essay"
        s["gates"]=dict(direct=s["direct_edit"]["precision"]>=.90, review=(s["review_sentence_precision"] or 0)>=.90,
                        recall=s["flagged_sentence"]["recall"]>=.70,clean=s["direct_clean_rate"]<=.03)
        results[name]=s
        print(name,s["direct"],s["review"],s["visible"],s["gates"],flush=True)
    write(REPORT/"writing-guided-2026-12-13.json",dict(locked=lock,results=results,
        historical=True,serving_changed=False,profile=base["profile"],cefr_not_retrained=True,
        viet_raw=base["results"]["viet"]["metrics"]["raw"],viet_guarded=base["results"]["viet"]["metrics"]["current"]))


if __name__=="__main__":
    for job in sys.argv[1:]:
        {"select":select,"report":report}[job]()
