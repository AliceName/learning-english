"""Re-extract human train labels on the exact Moses + spaCy + ERRANT surface used in evaluation."""
from collections import Counter
from pathlib import Path
from time import perf_counter
from selector_data import DEST, ROOT, dataset, sha, read, write
from evaluate_gec_selector import evaluation_tools, signature, canonical

ALIGNED = DEST/"aligned"


def align(ann, detok, items):
    # Batch only spaCy parsing. ERRANT alignment and grouping still run independently per pair.
    surfaces = [(detok(r["words"]),detok(r["refs"][0])) for r in items]
    texts = list(dict.fromkeys(s for pair in surfaces for s in pair))
    docs = dict(zip(texts,ann.nlp.pipe(texts, batch_size=96), strict=True))
    for r,(source,target) in zip(items,surfaces,strict=True):
        doc = docs[source]
        if source.strip()!=source or not source:
            raise ValueError("Unexpected input")
        words = [t.text for t in doc]
        if any(t.is_space for t in doc):
            raise ValueError("Unexpected whitespace token")
        gold = []
        if source != target:
            gold = [[e.o_start,e.o_end," ".join(t.text for t in e.c_toks)]
                    for e in ann.annotate(doc,docs[target]) if e.type not in {"noop","UNK"}]
        if r["clean"] and gold:
            raise ValueError("Label drift on clean sentence")
        yield dict(id=r["id"], words=words, gold=gold, clean=r["clean"])


def main():
    ALIGNED.mkdir(exist_ok=True)
    if (ALIGNED/"freeze.json").exists():
        raise ValueError("Locked training set already exists")
    start = perf_counter()
    rows = dataset("fit")
    ann, detok = evaluation_tools()
    import importlib.metadata
    stats, records = Counter(), []
    for off in range(0,len(rows),512):
        for i,new in enumerate(align(ann, detok, rows[off:off+512]), off):
            old = rows[i]
            stats["updated_tokens"] += old["words"] != new["words"]
            stats["changed_spans"] += old["gold"] != new["gold"]
            for v, example in (("old",old),("aligned",new)):
                stats[v+"_punct_insertions"] += sum(a==b and bool(t) and not any(c.isalnum() for c in t)
                                                    for a,b,t in example["gold"])
            if i % 101 == 0:
                independent = canonical(ann,detok(old["words"]),detok(old["refs"][0]))
                if (signature(independent) != set(map(tuple,new["gold"]))
                        or independent.splitlines()[0][2:].split() != new["words"]):
                    raise ValueError(f"Canonical alignment differs at {i}")
                stats["independent_checks"] += 1
            records.append(new)
        if off % 2048 == 0:
            print(len(records), flush=True)
    if stats["aligned_punct_insertions"] < 100 or len(records)!=len(rows):
        raise ValueError("Insufficient evidence of punctuation alignment")
    fit = ALIGNED/"fit.private.json"
    write(fit,records)
    freeze=read(DEST/"freeze.json")
    freeze.update(parent_split=sha(DEST/"freeze.json"), aligned_script=sha(Path(__file__)), alignment=stats,
                  errant=importlib.metadata.version("errant"), spacy=importlib.metadata.version("spacy"))
    freeze["counts"]["fit"]["sha"]=sha(fit)
    write(ALIGNED/"freeze.json",freeze)
    print(stats,round(perf_counter()-start,1),flush=True)


if __name__=="__main__":
    main()
