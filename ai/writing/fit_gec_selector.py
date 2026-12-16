"""Train an edit accept/reject selector; keep unmatched natural proposals unlabelled."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from train_qwen_gec import ROOT,sha,write
from prepare_clang8 import exclusion_keys
from gec_edit_ensemble import extract,union,identity,features,choose,apply

DATA=ROOT/'.cache/prepared/gec-ensemble-20261212-v2'
REPORT=ROOT.parent.parent/'reports/gec-ensemble-20261212'

def read_cache(path):
    found={}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        r=json.loads(line);assert r['id'] not in found;found[r['id']]=r
    return found

def edit_id(source,e):
    return hashlib.sha256((source+'\n'+json.dumps(identity(e),ensure_ascii=False)).encode()).hexdigest()

def gold_keys(annotator,row):
    return {identity(e) for e in extract(annotator,row['text'],row['corrected_text'],'reference')}

def get_records(annotator,rows,q,b):
    result=[]
    for r in rows:
        assert q[r['id']]['source']==b[r['id']]['source']==r['text']
        edits=union(annotator,r['text'],{'qwen':q[r['id']]['prediction'],'byt5':b[r['id']]['prediction']})
        result.append(dict(row=r,edits=edits,features=[features(r['text'],e) for e in edits]))
    return result

def output_one(record,q,b,method,threshold=0,model=None):
    r=record['row'];edits=record['edits'];scores=[]
    if method in ('qwen','byt5'):return {'prediction':(q if method=='qwen' else b)[r['id']]['prediction'],'selected':[],'review_required':False}
    if method=='selector':
        scores=model.predict_proba(record['features'])[:,1].tolist() if edits else []
    elif method=='agreement':scores=[1. if len(e['origins'])==2 else -1. for e in edits]
    elif method=='union':scores=[1. if 'qwen' in e['origins'] else .9 for e in edits]
    else:raise ValueError(method)
    selected,rejected=choose(edits,scores,threshold)
    mixed=len({tuple(e['origins']) for e in selected})>1
    selected_keys={identity(e) for e in selected}
    complete_sets=[{identity(e) for e in edits if origin in e['origins']} for origin in ('qwen','byt5')]
    partial=bool(selected) and selected_keys not in complete_sets
    return dict(prediction=apply(r['text'],selected),selected=selected,rejected=rejected,
                review_required=mixed or partial or any(abs(e['classifier_score']-threshold)<.08 for e in selected),
                note='Mixed-model composition and classifier scores do not certify semantic correctness.')

def score(annotator,records,q,b,method,dest,threshold=0,model=None):
    from gec_evaluation import m2_block,ERRANT_PROTOCOL
    from evaluate_gec_decoding import run_errant
    dest.mkdir(parents=True,exist_ok=False);refs=[];hyps=[];predictions=[];correct=kept=exact=0
    for rec in records:
        r=rec['row'];out=output_one(rec,q,b,method,threshold,model);pred=out['prediction']
        refs.append(m2_block(annotator,r['text'],r['corrected_text']));hyps.append(m2_block(annotator,r['text'],pred))
        if r['text']==r['corrected_text']:
            correct+=1;kept+=' '.join(pred.split())==' '.join(r['text'].split())
        exact+=' '.join(pred.split())==' '.join(r['corrected_text'].split())
        predictions.append(dict(id=r['id'],source=r['text'],reference=r['corrected_text'],**out))
    metrics,types,groups=run_errant(refs,hyps,dest)
    from qwen_detection_scores import score_detection
    detection=score_detection(dest)
    report=dict(method=method,threshold=threshold,metrics=metrics,no_edit_accuracy=kept/correct if correct else None,
                no_edit_n=correct,no_edit_kept=kept,sentence_accuracy=exact/len(records),n=len(records),
                protocol=ERRANT_PROTOCOL,detection=detection,categories=groups,
                sample_ids_sha256=hashlib.sha256('\n'.join(x['row']['id'] for x in records).encode()).hexdigest(),
                limitations=['Reference-matching metrics do not prove that every unmatched edit is linguistically wrong.',
                             'No production promotion; mixed edits are experimental suggestions requiring context review.'])
    write(dest/'report.json',report);write(dest/'predictions.json',predictions)
    return report

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--reviews',type=Path);args=ap.parse_args()
    if (REPORT/'selector-lock.json').exists():raise FileExistsError('Selector is locked; use a new version to retrain')
    import errant
    import joblib
    import numpy as np
    from sklearn.pipeline import make_pipeline
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.linear_model import LogisticRegression
    annotator=errant.load('en');manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    splits={}
    for split in ('fit','calibration','evaluation'):
        path=DATA/f'{split}.jsonl';assert sha(path)==manifest['files'][path.name]
        splits[split]=[json.loads(x) for x in path.read_text(encoding='utf-8').splitlines()]
    q=read_cache(REPORT/'qwen-proposals.jsonl');b=read_cache(REPORT/'byt5-proposals.jsonl')
    for cache,name in ((q,'qwen'),(b,'byt5')):
        assert all(r['adapter_sha256']==manifest['models'][f'{name}_adapter_sha256'] for r in cache.values())
    # Only fit rows are read for fitting. Evaluation records are processed after the lock below.
    fit=get_records(annotator,splits['fit'],q,b);cal=get_records(annotator,splits['calibration'],q,b)
    reviews={}
    if args.reviews:
        reviews={r['edit_id']:r['decision'] for r in map(json.loads,args.reviews.read_text(encoding='utf-8').splitlines())}
        if any(x not in ('accept','reject','needs_context') for x in reviews.values()):raise ValueError('Unknown review decision')
    X=[];y=[];weights=[];queue=[];label_counts={}
    for rec in fit:
        r=rec['row'];gold=gold_keys(annotator,r)
        for e,f in zip(rec['edits'],rec['features']):
            eid=edit_id(r['text'],e);decision=reviews.get(eid)
            if decision in ('accept','reject'):
                X.append(f);y.append(int(decision=='accept'));weights.append(1.)
            elif decision=='needs_context':continue
            elif identity(e) in gold:
                X.append(f);y.append(1);weights.append(1.)
            else:
                queue.append(dict(edit_id=eid,source=r['text'],reference=r['corrected_text'],edit=e,
                                  decision='unreviewed',label='unmatched_not_automatically_wrong'))
    actual_positive=len(y)
    forbidden=set().union(*(exclusion_keys(r[k]) for split in ('calibration','evaluation') for r in splits[split] for k in ('text','corrected_text')))
    curated=ROOT/'.cache/prepared/qwen-broad-preferences-20261212-v4/preferences.jsonl'
    negative_count=0
    for p in map(json.loads,curated.read_text(encoding='utf-8').splitlines()):
        if p['group']!='preserve' or p['text']!=p['chosen']:continue
        if (exclusion_keys(p['text'])|exclusion_keys(p['rejected']))&forbidden:continue
        for e in extract(annotator,p['text'],p['rejected'],'authored_reject'):
            # Authored no-error sources have explicitly dispreferred variants. These labels
            # mean unnecessary/harmful for minimal editing, not "every paraphrase is ungrammatical".
            for origins in (['qwen'],['byt5'],['qwen','byt5']):
                synthetic=dict(e,origins=origins)
                X.append(features(p['text'],synthetic));y.append(0);weights.append(1/3)
            negative_count+=1
    if len(set(y))!=2 or actual_positive<20 or negative_count<20:raise ValueError('Insufficient supervised selector examples')
    model=make_pipeline(DictVectorizer(sparse=True),LogisticRegression(C=.25,max_iter=2000,random_state=42))
    totals={label:sum(w for target,w in zip(y,weights) if target==label) for label in (0,1)}
    balanced=np.array([w*sum(totals.values())/(2*totals[target]) for target,w in zip(y,weights)])
    model.fit(X,y,logisticregression__sample_weight=balanced)
    joblib.dump(model,REPORT/'selector.joblib')
    with (REPORT/'review-queue-fit.jsonl').open('w',encoding='utf-8') as f:
        for r in queue:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    base=score(annotator,cal,q,b,'qwen',REPORT/'calibration-qwen')
    for rec in cal:
        rec['scores']=model.predict_proba(rec['features'])[:,1].tolist() if rec['edits'] else []
        rec['gold']=gold_keys(annotator,rec['row'])
    grid=[]
    for threshold in np.linspace(0,1,21):
        tp=fp=fn=kept=correct=0
        for rec in cal:
            es,_=choose(rec['edits'],rec['scores'],float(threshold));chosen={identity(e) for e in es};gold=rec['gold']
            tp+=len(chosen&gold);fp+=len(chosen-gold);fn+=len(gold-chosen)
            if rec['row']['text']==rec['row']['corrected_text']:correct+=1;kept+=not es
        den=1.25*tp+fp+.25*fn
        grid.append(dict(threshold=float(threshold),proxy_f05=1.25*tp/den if den else 0))
    tested=[]
    for item in sorted(grid,key=lambda x:x['proxy_f05'],reverse=True)[:3]:
        tested.append(score(annotator,cal,q,b,'selector',REPORT/f"calibration-selector-{item['threshold']:.2f}",item['threshold'],model))
    qualified=[r for r in tested if r['metrics']['f05']>base['metrics']['f05'] and r['metrics']['precision']>=base['metrics']['precision']
               and r['metrics']['recall']>=base['metrics']['recall'] and r['no_edit_accuracy']>=base['no_edit_accuracy']]
    best=max(qualified,key=lambda r:r['metrics']['f05']) if qualified else None
    lock=dict(method='selector' if best else 'qwen',threshold=best['threshold'] if best else None,
              classifier_sha256=sha(REPORT/'selector.joblib'),models=manifest['models'],data_manifest_sha256=sha(DATA/'manifest.json'),
              core_source_sha256=sha(ROOT/'gec_edit_ensemble.py'),fitter_source_sha256=sha(__file__),
              selection='calibration only; evaluation/test labels not used',calibration_baseline=base['metrics'],
              chosen_calibration=best['metrics'] if best else base['metrics'],
              semantic_certification=False,label_policy='Natural unmatched edits are review-only, not negative labels.',
              training=dict(reference_supported_positive=actual_positive,authored_negative_edits=negative_count,unlabelled_queue=len(queue)))
    write(REPORT/'selector-lock.json',lock);write(REPORT/'threshold-search.json',dict(proxy_grid=grid,actual_reports=tested))
    evaluation=get_records(annotator,splits['evaluation'],q,b);results={}
    for method in ('qwen','byt5','agreement','union'):
        results[method]=score(annotator,evaluation,q,b,method,REPORT/f'evaluation-{method}')
    results['selected']=score(annotator,evaluation,q,b,lock['method'],REPORT/'evaluation-selected',lock['threshold'] or 0,model)
    # Exact matches measure direct edit coverage, not a true oracle: edits can merge.
    # Inclusive span overlap is a deliberately optimistic coverage bound, not an achieved score.
    total=covered=possible=0
    for rec in evaluation:
        gold=gold_keys(annotator,rec['row']);total+=len(gold);covered+=len(gold&{identity(e) for e in rec['edits']})
        possible+=sum(any(max(g[0],e['start'])<=min(g[1],e['end']) for e in rec['edits']) for g in gold)
    write(REPORT/'comparison.json',dict(selection=lock,results=results,exact_reference_edit_proposal_coverage=covered/total if total else 0,
          optimistic_span_coverage_upper_bound=possible/total if total else 0,reference_edit_count=total,exact_covered=covered,
          limitations=['Evaluation subset is selector-disjoint development data; base generators previously saw dev loss.',
                       'Only the proposed edit pool can be selected. Missing proposals cannot be recovered by this classifier.',
                       'Reference matching and authored negatives are imperfect substitutes for expert semantic review.']))
    print(json.dumps({'stage':'completed','selection':lock,'exact_reference_edit_proposal_coverage':covered/total if total else 0,
                      'results':{k:v['metrics'] for k,v in results.items()}},indent=2),flush=True)

if __name__=='__main__':main()
