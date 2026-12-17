"""Disjoint author/essay subsets for selector fitting, threshold calibration and evaluation."""
import json
import random
from train_qwen_gec import ROOT,DEV,EXPECTED,sha,write
from prepare_clang8 import exclusion_keys

OUT=ROOT/'.cache/prepared/gec-ensemble-20261212-v2'
REPORT=ROOT.parent.parent/'reports/gec-ensemble-20261212'

def main():
    assert sha(DEV)==EXPECTED['dev'];OUT.mkdir(exist_ok=False);REPORT.mkdir(exist_ok=True)
    rows=[json.loads(x) for x in DEV.read_text(encoding='utf-8').splitlines()]
    old=json.loads((ROOT/'artifacts/qwen-gec-dpo-pilot-20261212-v1/evaluation-step-128/report.json').read_text(encoding='utf-8'))
    ids=set(old['sample_ids']);users={r['user_id'] for r in rows if r['id'] in ids};essays={r['essay_id'] for r in rows if r['id'] in ids}
    protected={bytes.fromhex(x) for x in (ROOT/'.cache/prepared/qwen-target70-20261212-v2/reserved-test-exclusion-keys.txt').read_text().splitlines()}
    eligible=[r for r in rows if r['user_id'] not in users and r['essay_id'] not in essays
              and len(r['text'].encode('utf-8'))+1<=384 and len(r['corrected_text'].encode('utf-8'))+1<=384
              and not (exclusion_keys(r['text'])|exclusion_keys(r['corrected_text']))&protected]
    authors=sorted({r['user_id'] for r in eligible});random.Random(20261212).shuffle(authors)
    n=len(authors);parts={'fit':set(authors[:n//2]),'calibration':set(authors[n//2:3*n//4]),'evaluation':set(authors[3*n//4:])}
    seen=set();stats={}
    for name,group in parts.items():
        candidates=[r for r in eligible if r['user_id'] in group];chosen=[]
        for edited in (True,False):
            pool=[r for r in candidates if (r['text']!=r['corrected_text'])==edited];random.Random(70).shuffle(pool)
            count=300 if name=='fit' else 150
            unique=[]
            for r in pool:
                keys=exclusion_keys(r['text'])|exclusion_keys(r['corrected_text'])
                if not keys&seen:unique.append(r);seen.update(keys)
                if len(unique)==count:break
            if len(unique)<count:raise ValueError(f'Insufficient disjoint {name} examples: {len(unique)}/{count}')
            chosen+=unique
        with (OUT/f'{name}.jsonl').open('w',encoding='utf-8') as f:
            for r in chosen:f.write(json.dumps(r,ensure_ascii=False)+'\n')
        stats[name]=dict(rows=len(chosen),authors=len({r['user_id'] for r in chosen}),edited=sum(r['text']!=r['corrected_text'] for r in chosen))
    qwen=ROOT/'artifacts/qwen-gec-dpo-pilot-20261212-v1/checkpoint-128'
    byt5=ROOT/'artifacts/gec-wi24-bea19-base-3ep-20261117'
    manifest=dict(status='prepared',dev_sha256=EXPECTED['dev'],sample_seed=20261212,splits=stats,
                  models=dict(qwen=str(qwen),qwen_adapter_sha256=sha(qwen/'adapter_model.safetensors'),
                              byt5=str(byt5),byt5_adapter_sha256=sha(byt5/'best/adapter_model.safetensors')),
                  files={p.name:sha(p) for p in OUT.iterdir()},
                  limitations=['Generator checkpoints previously used full dev loss; these are new selector-disjoint development subsets, not an independent generator test.',
                               'All 256 legacy diagnostic authors/essays excluded. Selector fit/calibration/evaluation author-disjoint.',
                               'Reserved test references are not used for training or threshold selection.'])
    write(OUT/'manifest.json',manifest);write(REPORT/'data-manifest.json',manifest)
    print(json.dumps(manifest,indent=2))

if __name__=='__main__':main()
