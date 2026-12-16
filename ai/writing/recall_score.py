"""Paired exact-edit scoring. Always count the full input, even if GECToR declined a sentence."""
from collections import Counter, defaultdict
from pathlib import Path
import sys

import evaluate_gec_selector as ev
from selector_data import W, read, write, sha, dataset
from selector_keep_policy import fixed_gold, load_blocks
from recall_data import HOME, PREV, FRESH, data, parent
from recall_candidates import load, ALL
from recall_policy import apply, pick, options, choice, ARMS, verify


def references(name,ann,detok):
    verify()
    if name not in FRESH:
        raise ValueError("Use existing references")
    path=HOME/f"{name}.ref.m2"
    if path.exists():
        raise ValueError("References already prepared")
    blocks=[]
    for r in data(name):
        source=detok(r["words"])
        items=[ev.canonical(ann,source,detok(words)) for words in r["refs"]]
        blocks.append(ev.join_refs(items))
    path.write_text("\n\n".join(blocks)+"\n\n",encoding="utf-8")
    write(HOME/f"{name}.ref.json",dict(n=len(blocks),sha=sha(path),protocol=sha(HOME/"protocol.json")))
    print("Reference alignment complete",name,len(blocks),flush=True)


def inputs(name):
    if name in FRESH:
        path=HOME/f"{name}.ref.m2"
        info=read(HOME/f"{name}.ref.json")
        if info["protocol"]!=sha(HOME/"protocol.json") or info["sha"]!=sha(path):
            raise ValueError("Changed references")
        return data(name),path
    past=parent()["results"][name]
    path=PREV/name/"ref.m2"
    if sha(path)!=past["hashes"]["ref.m2"]:
        raise ValueError("Historical reference drift")
    if name=="viet":
        file=W/"benchmark-v3/data.json"
        if sha(file)!="81c876e9c600c78b2e6e3ebbdac4425e694c11a1176840aab75ff541cdea85bb":
            raise ValueError("Changed VN cohort")
        rows=[dict(id=r["id"],user=r["user_id"],source=r["text"],clean=r["text"]==r["corrected_text"])
              for r in read(file)["edits"]]
    elif name=="dev":
        from veto_data import holdout
        rows=holdout("dev")
    else:
        rows=dataset("select")
    return rows,path


def checked_add(ann,detok,row,record,cut,offers):
    chosen=pick(offers,len(record["keep"]),cut)
    surface=apply(ann,detok,row,record,chosen)
    if surface==record["surface"]:
        return surface,None
    if (not record["keep"] or row["source"] in (record["surface"],row["approved"])
            or row["status"]!="ok" or chosen is None):
        raise ValueError("Opened an untouched sentence")
    return surface,chosen


def eligibility(metrics, audit):
    now=metrics["recall"]
    return dict(recall_above_current=now["recall"]>metrics["current"]["recall"],
                recall_above_veto=now["recall"]>metrics["veto"]["recall"],
                precision=now["precision"]>=metrics["current"]["precision"],
                f05=now["f05"]>=metrics["current"]["f05"],
                no_added_on_clean=audit["added_on_clean"]==0,
                no_new_clean_sentences=audit["new_clean_sentences"]==0)


def score(name,ann,detok):
    lock=choice()
    cut=lock["selected"]["params"]
    ablate=[cut[0],"source",*cut[2:]]
    folder=HOME/name
    folder.mkdir(exist_ok=True)
    if (folder/"summary.json").exists():
        raise ValueError("Reporting set already scored")
    rows,records,meta=load(name)
    labels,reference=inputs(name)
    refs=load_blocks(reference)
    controls={a:load_blocks(PREV/name/f"{a}.m2") for a in ("current","veto")} if name not in FRESH else {}
    blocks={a:[] for a in ARMS}
    if name=="viet":
        blocks["raw"]=[]
    clean,raw_changed,audit=Counter(),Counter(),Counter()
    transitions={a:Counter() for a in ("current","veto","source")}
    samples={a:defaultdict(lambda:[[0,0,0],[0,0,0]]) for a in transitions}
    fixed={a:[Counter() for _ in fixed_gold(refs[0])] for a in ARMS}
    types=defaultdict(Counter)
    cases=[]
    for i,(row,record,d,ref) in enumerate(zip(rows,records,labels,refs,strict=True)):
        src=row["source"]
        if row["id"]!=d["id"] or src!=(d["source"] if name=="viet" else detok(d["words"])):
            raise ValueError("Source mismatch")
        kept=set(map(tuple,record["keep"]))
        support=options(row,record)
        expanded,e=checked_add(ann,detok,row,record,cut,support)
        original,first=checked_add(ann,detok,row,record,ablate,support)
        surfaces=dict(current=row["approved"],veto=record["surface"],source=original,recall=expanded)
        if name=="viet":
            surfaces["raw"]=row["raw"]
        cache={}
        for a,s in surfaces.items():
            if s not in cache:
                cache[s]=ev.canonical(ann,src,s)
            block=cache[s]
            if block.splitlines()[0]!=ref.splitlines()[0] or (a in controls and ev.signature(controls[a][i])!=ev.signature(block)):
                raise ValueError("Archived correction or reference changed")
            blocks[a].append(block)
        preds={a:ev.signature(blocks[a][-1]) for a in ARMS}
        if preds["veto"]!=kept and not any(c in ("UNK","noop") for _,_,c,_ in row["base"]):
            raise ValueError("Veto was not preserved")
        for a,event in (("recall",e),("source",first)):
            if preds[a] != preds["veto"] | ({event} if event else set()):
                raise ValueError("Unexpected realignment")
        if not preds["veto"]<=preds["current"]:
            raise ValueError("Unexpected veto change")
        gold=fixed_gold(ref)
        hit=set.union(*gold)
        group=d.get("user",d["id"])
        if d["clean"]:
            clean["n"]+=1
            for a,p in preds.items():
                clean[a]+=int(bool(p))
                raw_changed[a]+=int(surfaces[a]!=src)
        audit.update(added_on_clean=int(bool(e) and d["clean"]),
                     new_clean_sentences=int(d["clean"] and surfaces["veto"]==src and expanded!=src),
                     new_any_sentences=int(surfaces["veto"]==src and expanded!=src),
                     extra=int(bool(e)),additional_match=int(e in hit),
                     extra_only_from_context=int(bool(e) and e not in {(a,b,v) for a,b,v,*_ in row["proposals"]}))
        if e:
            cat=next((line.split("|||")[1] for line in blocks["recall"][-1].splitlines()[1:]
                      if line.startswith(f"A {e[0]} {e[1]}|||") and line.split("|||")[2]==e[2]),"other")
            types["matched" if e in hit else "unmatched"][cat]+=1
            cases.append(dict(index=i,added=e,matched=e in hit,clean=d["clean"],category=cat))
        for a in transitions:
            gained=preds["recall"]-preds[a]
            lost=preds[a]-preds["recall"]
            transitions[a].update(changed=int(preds[a]!=preds["recall"]),gained=len(gained&hit),
                                  new_nonmatch=len(gained-hit),lost=len(lost&hit),avoided=len(lost-hit))
        for j,target in enumerate(gold):
            for a,p in preds.items():
                t,f,n=ev.counts(p,target)
                fixed[a][j].update(tp=t,fp=f,fn=n)
                for k in transitions:
                    if a in (k,"recall"):
                        counts=samples[k][group][int(a=="recall")]
                        counts[0]+=t
                        counts[1]+=f
                        counts[2]+=n
        if i%2048==0:
            print(name,"aligned",i,flush=True)
    if audit["new_any_sentences"]:
        raise ValueError("Newly opened sentences")
    scores,hashes={},{}
    for a,items in blocks.items():
        path=folder/f"{a}.m2"
        path.write_text("\n\n".join(items)+"\n\n",encoding="utf-8")
        # Identical hypotheses need only one ERRANT invocation.
        digest=sha(path)
        same=next((k for k,h in hashes.items() if h==digest),None)
        scores[a]=scores[same] if same else ev.score_files(path,reference,folder/f"{a}.txt")["overall"]
        hashes[a]=digest
    fixed_stats={a:[ev.metrics(**values) for values in items] for a,items in fixed.items()}
    if name!="web" and any(fixed_stats[a][0]!=scores[a] for a in ARMS):
        raise ValueError("ERRANT parity failed")
    if name not in FRESH:
        prior=parent()["results"][name]["metrics"]
        if (any(prior[k]!=scores[k] for k in ("current","veto"))
                or (name=="viet" and scores["raw"]!=prior["before_last_guard"])):
            raise ValueError("Unstable controls")
    if name=="select" and any(scores["recall"][k]!=lock["selected"][k] for k in ("tp","fp","fn")):
        raise ValueError("Locked score changed")
    two_the={}
    if name=="viet":
        for index,pos in ((44,27),(105,24)):
            two_the[index]=all((pos,pos+1,"") in ev.signature(arm[index-1]) for arm in (refs,*blocks.values()))
    write(folder/"changes.private.json",cases)
    write(folder/"summary.json",dict(name=name,n=len(rows),lock=sha(HOME/"choice.json"),
            protocol=sha(HOME/"protocol.json"),reference=sha(reference),observations=meta["sha"],
            pools=sha(HOME/f"pass-{name}.json"),hypotheses=hashes,changes=sha(folder/"changes.private.json"),
            status=meta["status"],cpu_parity=meta["cpu_exact"],clean=clean,including_formatting=raw_changed,
            audit=audit,types=types,transitions=transitions,metrics=scores,fixed=fixed_stats,two_the=two_the,
            bootstrap={k:ev.bootstrap(v) for k,v in samples.items()},criteria=eligibility(scores,audit)))
    print("Completed",name,scores["recall"],audit,flush=True)


if __name__=="__main__":
    ann,detok=ev.evaluation_tools()
    for item in sys.argv[1:]:
        job,name=item.split("/")
        if name not in ALL:
            raise ValueError(name)
        {"ref":references,"score":score}[job](name,ann,detok)
