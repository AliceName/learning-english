"""Select on the reserved W&I train partition. Evaluate the selected threshold with ERRANT."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import product
from pathlib import Path
import json
import os
from time import perf_counter

from selector_data import DEST, ROOT, SEED, SETTINGS, VIET, W, dataset, read, sha, write
from train_gec_selector import POLICY
from audit_gec import metrics, score_files
from gec_evaluation import m2_block

NOOP = "A -1 -1|||noop|||-NONE-|||REQUIRED|||-NONE-|||0"
INSERTABLE = frozenset("a an the at by in of from on to for as with into about than is are was were be been has have had do does did".split())


def observed(name):
    meta = read(DEST/f"observed-{name}.json")
    path = DEST/f"observed-{name}.private.jsonl"
    pin = meta["pin"]
    if (sha(path) != meta["sha"] or pin["script"] != sha(ROOT/"replay_gec_selector.py") or
            pin["trained"] != sha(DEST/"trained.json") or pin["freeze"] != sha(DEST/"freeze.json")):
        raise ValueError("Replay drift")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()]
    if len(rows) != pin["n"]:
        raise ValueError("Incomplete replay")
    return rows


def signature(block):
    result = set()
    for line in block.rstrip().splitlines()[1:]:
        span, cat, value, *_ = line.split("|||")
        if cat in ("noop", "UNK"):
            continue
        a,b = map(int,span[2:].split())
        result.add((a,b,value))
    return result


def conflict(e,f):
    a,b = e[:2]
    x,y = f[:2]
    return max(a,x) <= min(b,y) if a==b or x==y else max(a,x) < min(b,y)


def base_keys(r):
    return tuple((a,b,text) for a,b,_,text in r["base"])


def propose(r, hold, add):
    """Keep is a real action. An unchanged reference is never needed to enforce the safety property."""
    current = base_keys(r)
    if not current or r["status"] != "ok" or r["source"] == r["approved"]:
        return current
    words = r["words"]
    if any(not replacement and "the" in [s.lower() for s in words[a:b]] for a,b,replacement in current):
        return current
    scores = {(a,b,t):p for a,b,t,p,_ in r["proposals"]}
    kept = tuple(e for e in current if scores.get(e, 1.0) >= hold)
    if not kept or add > 1:
        return kept
    # No new deletion, proper name, digit or content word. Do not overwrite guarded edits.
    offers = [(p,e) for e,p in scores.items() if p >= add and e[2] in INSERTABLE
              and (e[0]==e[1] or (e[1]==e[0]+1 and words[e[0]] in INSERTABLE))
              and not any(conflict(e, old) for old in current)]
    if offers:
        kept = (*kept, max(offers)[1])
    return kept


def accepted(ann, detok, r, plan):
    from gec_postedit import keep_safe_edits, add_rule_fixes
    from gec_safety import correction_rejection_reason
    source, incumbent = r["source"], r["approved"]
    if plan == base_keys(r):
        return incumbent
    if not plan:
        return source
    tokens = r["words"].copy()
    for a,b,value in sorted(plan,reverse=True):
        tokens[a:b] = value.split()
    proposal = detok(tokens)
    if not proposal or correction_rejection_reason(source,proposal):
        return incumbent
    safe, dropped = keep_safe_edits(source,proposal)
    if dropped or safe != proposal or add_rule_fixes(safe) != safe:
        return incumbent
    if signature(m2_block(ann,source,safe)) != set(plan):
        return incumbent
    return safe


def canonical(ann, source, target):
    if target == source:
        words = [t.text for t in ann.nlp.make_doc(source) if not t.is_space]
        return "S " + " ".join(words) + "\n" + NOOP
    return m2_block(ann,source,target).strip()


def references(name, ann, detok, observations):
    # Re-extract from both human targets in exactly the tokenization used for the hypotheses.
    if name == "viet":
        gold = VIET.read_text(encoding="utf-8-sig").strip().split("\n\n")
        rows = read(W/"benchmark-v3/data.json")["edits"]
        for r, v, block in zip(observations, rows, gold, strict=True):
            if r["id"] != v["id"] or r["source"] != v["text"] or block != canonical(ann,v["text"],v["corrected_text"]):
                raise ValueError("Historical replay is not aligned")
            yield [block], v["text"] == v["corrected_text"], v["user_id"]
        return
    for r, v in zip(observations,dataset(name),strict=True):
        if r["id"] != v["id"] or r["source"] != detok(v["words"]):
            raise ValueError("Unaligned input")
        yield [canonical(ann,r["source"],detok(words)) for words in v["refs"]], v["clean"], v.get("user",v["id"])


def join_refs(blocks):
    lines = [blocks[0].splitlines()[0]]
    for j,block in enumerate(blocks):
        src,*edits = block.splitlines()
        if src != lines[0]:
            raise ValueError("Source mismatch")
        lines.extend(line.rsplit("|||",1)[0] + "|||" + str(j) for line in edits)
    return "\n".join(lines)


def counts(pred,gold):
    return (len(pred & gold),len(pred - gold),len(gold - pred))


def evaluation_tools():
    import errant
    from sacremoses import MosesDetokenizer
    import torch
    torch.set_num_threads(4)
    ann = errant.load("en")
    ann.parse = lru_cache(384)(ann.parse)
    return ann, MosesDetokenizer(lang="en").detokenize


def select():
    if (DEST/"chosen.json").exists():
        raise ValueError("Selection already locked")
    if POLICY != read(DEST/"training-protocol.json")["policy"]:
        raise ValueError("Threshold policy drift")
    ann, detok = evaluation_tools()
    rows = observed("select")
    policies = list(product(POLICY["keep_thresholds"], POLICY["add_thresholds"]))
    totals = {pair: Counter() for pair in policies}
    originals = Counter()
    for j,(r,(refs,clean,_)) in enumerate(zip(rows,references("select",ann,detok,rows),strict=True)):
        truth = signature(refs[0])
        base = set(base_keys(r))
        tp,fp,fn = counts(base,truth)
        originals.update(tp=tp,fp=fp,fn=fn,clean=int(clean and r["approved"] != r["source"]))
        cache = {base_keys(r):(r["approved"],base), ():(r["source"],set())}
        for pair in policies:
            plan = propose(r,*pair)
            if plan not in cache:
                result = accepted(ann,detok,r,plan)
                cache[plan] = result, (base if result == r["approved"] else set(plan))
            result, proposed = cache[plan]
            a,b,c = counts(proposed,truth)
            totals[pair].update(tp=a,fp=b,fn=c,clean=int(clean and result != r["source"]),
                               interventions=int(result != r["approved"]))
        if j % 512 == 0:
            print("Select", j, flush=True)
    def summarise(c):
        return dict(metrics(c["tp"],c["fp"],c["fn"]), clean=c["clean"], interventions=c["interventions"])
    control = summarise(originals)
    table = [dict(summarise(value), hold=t[0],add=t[1]) for t,value in totals.items()]
    allowed = [x for x in table if x["interventions"] and x["clean"] <= control["clean"]
               and x["precision"] >= control["precision"] and x["recall"] >= control["recall"] - .025]
    write(DEST/"selection.json",table)
    if not allowed:
        raise ValueError("No eligible selector")
    best = max(allowed,key=lambda x:(x["f05"],-x["clean"],x["precision"]))
    lock = dict(control=control, selected=best, eligible=len(allowed), policies=len(table),
                selection=sha(DEST/"selection.json"),observations=sha(DEST/"observed-select.json"),
                training=sha(DEST/"trained.json"), evaluator=sha(Path(__file__)),settings=sha(SETTINGS),
                reporting="ERRANT 3 exact span and replacement, pooled best annotator; sensitivity by fixed annotator")
    write(DEST/"chosen.json",lock)
    print(lock)


def bootstrap(grouped):
    """Paired resampling by W&I writer or CWEB sentence. Fixed-reference counts, not best-of-two."""
    import numpy as np
    totals = np.array(list(grouped.values()),dtype=np.int64)
    rng = np.random.default_rng(SEED)
    intervals = []
    for _ in range(20):
        draws = rng.integers(0,len(totals),size=(100,len(totals)))
        pairs = totals[draws].sum(axis=1)
        tp,fp,fn = pairs.transpose(2,0,1)
        f = 5*tp/np.maximum(1,5*tp+4*fp+fn)
        intervals.extend((f[:,1]-f[:,0]).tolist())
    return dict(groups=len(grouped),replicates=len(intervals),f05_delta_95=np.quantile(intervals,[.025,.975]).tolist())


def report(name):
    chosen = read(DEST/"chosen.json")
    code = sha(Path(__file__))
    if code != chosen["evaluator"]:
        # A post-lock validation-only erratum. Neither model, hypothesis nor scorer changed.
        amendment = read(DEST/"validation-amendment.json")
        if (amendment["previous"] != chosen["evaluator"] or amendment["revised"] != code
                or amendment["lock"] != sha(DEST/"chosen.json")):
            raise ValueError("Untracked change to scorer")
    if (sha(SETTINGS) != chosen["settings"]
            or sha(DEST/"trained.json") != chosen["training"] or sha(DEST/"selection.json") != chosen["selection"]):
        raise ValueError("Evaluation changed after threshold lock")
    rows = observed(name)
    ann, detok = evaluation_tools()
    fit = chosen["selected"]
    refs, before, after, raw = [], [], [], []
    stats = Counter()
    diffs = []
    groups = defaultdict(lambda: [[0,0,0],[0,0,0]])
    start = perf_counter()
    for i,(r,(gold,clean,group)) in enumerate(zip(rows,references(name,ann,detok,rows),strict=True)):
        source = r["source"]
        current = r["approved"]
        selected = accepted(ann,detok,r,propose(r,fit["hold"],fit["add"]))
        if current == source and selected != source:
            raise ValueError("Changed a previously untouched sentence")
        old_block = canonical(ann,source,current)
        new_block = canonical(ann,source,selected) if selected != current else old_block
        if len({b.splitlines()[0] for b in [old_block,new_block,*gold]}) != 1:
            raise ValueError("Misaligned canonical reference")
        refs.append(gold)
        before.append(old_block)
        after.append(new_block)
        if name=="viet":
            raw.append(canonical(ann,source,r["raw"]))
        a,b = signature(old_block),signature(new_block)
        # ERRANT span correction drops UNK. Keep the full raw hypothesis in the M2 file.
        if a != {(start,end,v) for start,end,cat,v in r["base"] if cat not in ("UNK","noop")}:
            raise ValueError("Deployed edit mismatch")
        targets = [signature(block) for block in gold]
        hit = set.union(*targets)
        for arm,pred in enumerate([a,b]):
            for t in targets:
                for j,value in enumerate(counts(pred,t)):
                    groups[group][arm][j] += value
        stats.update(clean=int(clean),old_changed=int(clean and source!=current),new_changed=int(clean and source!=selected),
                     new_clean_edits=len(b-a) if clean else 0, prevented=int(clean and source==selected!=current),
                     introduced=int(clean and source==current!=selected), changed=int(current!=selected),
                     restored=int(source==selected!=current), additional_match=len((b-a)&hit),
                     added_unmatched=len((b-a)-hit), lost_match=len((a-b)&hit), removed_unmatched=len((a-b)-hit),
                     canonical_clean_difference=int(clean != (not hit)))
        the = {e for e in a & hit if not e[2] and e[1]==e[0]+1 and r["words"][e[0]].lower()=="the"}
        stats.update(the_hits=len(the),the_lost=len(the-b))
        if current != selected:
            diffs.append(dict(index=i, id=r["id"], clean=clean, removed=sorted(a-b), added=sorted(b-a),
                              lost=len((a-b)&hit), gained=len((b-a)&hit), refs=[sorted(t) for t in targets]))
        if i % 1024 == 0:
            print(name,"scoring",i,flush=True)
    folder = DEST/name
    folder.mkdir(exist_ok=True)
    def save_m2(arm,items):
        path = folder/f"{arm}.m2"
        path.write_text("".join(item+"\n\n" for item in items),encoding="utf-8")
        return path
    joint = save_m2("ref",[join_refs(items) for items in refs])
    arms = {"current":before,"selected":after}
    if raw:
        arms["before_final_guard"] = raw
    scores = {}
    for arm, output in arms.items():
        hyp = save_m2(arm,output)
        scores[arm] = score_files(hyp,joint,folder/f"{arm}.txt")["overall"]
    fixed = []
    for j in range(len(refs[0])):
        pair = {}
        for arm,output in [("current",before),("selected",after)]:
            triples = [counts(signature(item),signature(v[j])) for item,v in zip(output,refs,strict=True)]
            pair[arm] = metrics(*(sum(c) for c in zip(*triples,strict=True)))
        fixed.append(pair)
    if len(fixed)==1 and any(fixed[0][a]!=scores[a] for a in ("current","selected")):
        raise ValueError("ERRANT parity failure")
    if name=="select":
        for arm,lock in (("current","control"),("selected","selected")):
            if any(scores[arm][k] != chosen[lock][k] for k in ("tp","fp","fn")):
                raise ValueError("Disagreement with selection counts")
    write(folder/"differences.private.json",diffs)
    result = dict(name=name,n=len(rows),observed=read(DEST/f"observed-{name}.json"),scores=scores,
                  fixed=fixed,changes=stats,bootstrap=bootstrap(groups),seconds=round(perf_counter()-start,2),
                  hashes={p.name:sha(p) for p in folder.glob("*.m2")},locked=sha(DEST/"chosen.json"))
    write(folder/"summary.json",result)
    print(name,scores,stats,flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("names",nargs="+",choices=["lock","select","viet","cweb","learner"])
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONUTF8="1")
    for item in parser.parse_args().names:
        select() if item=="lock" else report(item)
