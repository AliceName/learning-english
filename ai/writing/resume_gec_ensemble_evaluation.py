"""Resume evaluation after Windows default-encoding failure, without refitting the selector."""
import os
os.environ['PYTHONUTF8']='1'
import json
import subprocess
import sys
from train_qwen_gec import ROOT,sha,write
from fit_gec_selector import DATA,REPORT,read_cache,get_records,score,gold_keys
from gec_edit_ensemble import identity

def main():
    lock=json.loads((REPORT/'selector-lock.json').read_text(encoding='utf-8'))
    assert sha(REPORT/'selector.joblib')==lock['classifier_sha256']
    assert sha(ROOT/'gec_edit_ensemble.py')==lock['core_source_sha256']
    search=json.loads((REPORT/'threshold-search.json').read_text(encoding='utf-8'))
    import errant
    import joblib
    nlp=errant.load('en');model=joblib.load(REPORT/'selector.joblib')
    checked=[]
    for folder in [REPORT/'calibration-qwen']+sorted(REPORT.glob('calibration-selector-*')):
        old=json.loads((folder/'report.json').read_text(encoding='utf-8'))
        proc=subprocess.run([sys.executable,'-m','errant.commands.compare_m2','-hyp',str(folder/'hypothesis.m2'),
                             '-ref',str(folder/'reference.m2')],capture_output=True,text=True,encoding='utf-8',check=True)
        values=next(l.split() for l in proc.stdout.splitlines() if len(l.split())==6 and all(x.isdigit() for x in l.split()[:3]))
        actual=dict(zip(('tp','fp','fn'),map(int,values[:3])))
        assert all(actual[k]==old['metrics'][k] for k in actual),'Calibration changed under UTF-8; do not change lock automatically'
        checked.append(dict(folder=str(folder),metrics=actual,unchanged=True))
    write(REPORT/'utf8-calibration-verification.json',checked)
    q=read_cache(REPORT/'qwen-proposals.jsonl');b=read_cache(REPORT/'byt5-proposals.jsonl')
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'));path=DATA/'evaluation.jsonl'
    assert sha(path)==manifest['files'][path.name]
    rows=[json.loads(x) for x in path.read_text(encoding='utf-8').splitlines()]
    records=get_records(nlp,rows,q,b);results={}
    for method in ('qwen','byt5','agreement','union'):
        folder=REPORT/f'evaluation-{method}-utf8'
        if (folder/'report.json').exists():r=json.loads((folder/'report.json').read_text(encoding='utf-8'))
        else:r=score(nlp,records,q,b,method,folder)
        results[method]=r
        print(json.dumps({'method':method,'metrics':r['metrics']}),flush=True)
    for label,method,threshold in [('selected',lock['method'],lock['threshold'] or 0),
                                   ('selector_unselected_candidate','selector',max(search['actual_reports'],key=lambda r:r['metrics']['f05'])['threshold'])]:
        folder=REPORT/f'evaluation-{label}-utf8'
        if (folder/'report.json').exists():r=json.loads((folder/'report.json').read_text(encoding='utf-8'))
        else:r=score(nlp,records,q,b,method,folder,threshold,model)
        results[label]=r
        print(json.dumps({'method':label,'metrics':r['metrics']}),flush=True)
    total=covered=possible=0
    for rec in records:
        gold=gold_keys(nlp,rec['row']);total+=len(gold);covered+=len(gold&{identity(e) for e in rec['edits']})
        possible+=sum(any(max(g[0],e['start'])<=min(g[1],e['end']) for e in rec['edits']) for g in gold)
    write(REPORT/'comparison.json',dict(selection=lock,results=results,exact_reference_edit_proposal_coverage=covered/total if total else 0,
          optimistic_span_coverage_upper_bound=possible/total if total else 0,reference_edit_count=total,exact_covered=covered,
          recovered_from='Windows cp1258 decode failure; calibration counts verified unchanged under PYTHONUTF8=1; no refit or reselection',
          limitations=['New subsets are selector-disjoint development data, not independent generator tests.',
                       'Unmatched natural proposals are not negative semantic gold labels.',
                       'Unselected candidate is diagnostic only; the calibration lock remains unchanged.']))
    print('development evaluation completed',flush=True)

if __name__=='__main__':main()
