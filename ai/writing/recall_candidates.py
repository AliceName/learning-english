"""Second-pass GECToR on vetoed outputs. Map only unchanged regions back to source coordinates."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

import joblib
import numpy as np
import evaluate_gec_selector as ev
from selector_data import BUNDLE, sha, read, write
from veto_policy import decide, locked, observed, veto
from recall_data import HOME, PREV, ALIGNED, FRESH, parent
from train_gec_selector import candidates, offline

HISTORY = ("select","viet","dev")
ALL = HISTORY + FRESH


def source_rows(name):
    if name not in ALL:
        raise ValueError("Unknown cohort")
    folder = HOME if name in FRESH else PREV if name=="dev" else ALIGNED
    rows = observed(name, folder)
    info = read(folder/f"observed-{name}.json")
    if name in HISTORY and info["sha"]!=parent()["results"][name]["observations"]:
        raise ValueError("Historic control changed")
    if sha(ALIGNED/"trained.json")!=info["pin"]["trained"]:
        raise ValueError("Wrong parent")
    return rows,info


def coordinates(words,plan):
    """None is a new token. Disallow intersecting edits and ambiguous insertion gaps."""
    tokens = list(words)
    mapping = list(range(len(words)))
    for a,b,value in sorted(plan,reverse=True):
        tokens[a:b] = value.split()
        mapping[a:b] = [None]*len(value.split())
    return tokens, mapping


def restore(edit, mapping, original_size):
    a,b,value = edit
    if a<0 or b<a or b>len(mapping):
        return None
    if a==b:
        left = mapping[a-1] if a else -1
        right = mapping[a] if a<len(mapping) else original_size
        if left is None or right is None or right!=left+1:
            return None
        return right,right,value
    span = mapping[a:b]
    if None in span or span != list(range(span[0],span[0]+len(span))):
        return None
    return span[0],span[-1]+1,value


def transforms(ann,detok,row,cut):
    surface = decide(ann,detok,row,cut)
    current = ev.base_keys(row)
    keep = current if surface==row["approved"] else veto(row,cut)
    if surface==row["source"]:
        keep = ()
    if not keep or row["status"]!="ok" or any(c in {"UNK","noop"} for _,_,c,_ in row["base"]):
        return surface,keep,None
    tokens,mapping = coordinates(row["words"],keep)
    if tokens != [t.text for t in ann.nlp.make_doc(surface) if not t.is_space]:
        return surface,keep,None
    return surface,keep,(tokens,mapping)


def generate(name,model,tokenizer,verbs,selector,ann,detok):
    path = HOME/f"pass-{name}.private.jsonl"
    info_file = HOME/f"pass-{name}.json"
    if info_file.exists():
        load(name)
        return
    if name!="select" and not (HOME/"choice.json").exists():
        raise ValueError("Lock before reporting")
    from collections import Counter
    rows,meta = source_rows(name)
    cut = locked()["chosen"]["cut"]
    stats=Counter()
    records, tasks = [], []
    for i,row in enumerate(rows):
        surface,keep,alignment = transforms(ann,detok,row,cut)
        record = dict(id=row["id"],surface=surface,keep=keep,second=[],diagnostic=[])
        records.append(record)
        if alignment is not None:
            words,mapping = alignment
            tasks.append((i,words,mapping,False))
            stats["rechecked"]+=1
        elif name=="select" and not row["base"] and row["status"]=="ok":
            # Only to diagnose the inaccessible error budget, never eligible to edit.
            tasks.append((i,row["words"],list(range(len(row["words"]))),True))
            stats["unchanged_diagnostic"]+=1
    values,keys=[],[]
    for task,options in zip(tasks,candidates(model,tokenizer,[r[1] for r in tasks],verbs,batch_size=16),strict=True):
        i,words,mapping,diagnostic = task
        if options is None:
            stats["over_limit"]+=1
            continue
        for action,x in options.items():
            e = restore(action,mapping,len(rows[i]["words"]))
            if e is None:
                continue
            if diagnostic:
                records[i]["diagnostic"].append(e)
                continue
            if any(ev.conflict(e,prior) for prior in ev.base_keys(rows[i])):
                continue
            keys.append((i,e,int(x[1])))
            values.append(x)
    if values:
        probabilities=selector.predict_proba(np.asarray(values,dtype=np.float32))[:,1]
        for (i,e,rank),probability in zip(keys,probabilities,strict=True):
            records[i]["second"].append([*e,float(probability),rank])
    with path.open("x",encoding="utf-8") as out:
        for r in records:
            out.write(json.dumps(r,ensure_ascii=False,separators=(",",":"))+"\n")
    info=dict(n=len(rows),script=sha(Path(__file__)),source=meta["sha"],data=sha(HOME/"freeze.json"),
              veto=sha(PREV/"veto-lock.json"),sha=sha(path),stats=stats,opportunities=len(keys))
    write(info_file,info)
    print(name,len(rows),stats,len(keys),flush=True)


def load(name):
    rows,meta = source_rows(name)
    info = read(HOME/f"pass-{name}.json")
    path = HOME/f"pass-{name}.private.jsonl"
    if (sha(path)!=info["sha"] or info["script"]!=sha(Path(__file__)) or info["source"]!=meta["sha"]
            or info["data"]!=sha(HOME/"freeze.json") or info["veto"]!=sha(PREV/"veto-lock.json")):
        raise ValueError("Changed proposals")
    records=[json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    for row,record in zip(rows,records,strict=True):
        if row["id"]!=record["id"]:
            raise ValueError("Input order changed")
    return rows,records,meta


def run(names):
    parent()
    offline()
    import torch
    from writing_candidate_models import load_gector
    torch.backends.cuda.matmul.allow_tf32=False
    torch.backends.cudnn.allow_tf32=False
    torch.set_num_threads(4)
    ann,detok=ev.evaluation_tools()
    model,tokenizer=load_gector(BUNDLE,"cuda")
    from gector import load_verb_dict
    verbs=load_verb_dict(str(BUNDLE/"verb-form-vocab.txt"))
    selector=joblib.load(ALIGNED/"selector.joblib")
    for name in names:
        generate(name,model,tokenizer,verbs,selector,ann,detok)
    print("peak_MiB",torch.cuda.max_memory_reserved()/2**20)


if __name__=="__main__":
    run(sys.argv[1:])
