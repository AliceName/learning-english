"""Evaluate locked selector once using cached Qwen and ByT5 reserved-test proposals."""
import json
import subprocess
import sys
import shutil
from train_qwen_gec import ROOT,sha,write
from fit_gec_selector import REPORT,read_cache,get_records,output_one

def main():
    lock=json.loads((REPORT/'selector-lock.json').read_text(encoding='utf-8'))
    assert sha(REPORT/'selector.joblib')==lock['classifier_sha256']
    assert sha(ROOT/'gec_edit_ensemble.py')==lock['core_source_sha256']
    parent=REPORT.parent/'qwen-gec-broad-20261212'
    original_lock=json.loads((parent/'locked-selection.json').read_text(encoding='utf-8'))
    assert original_lock['adapter_sha256']==lock['models']['qwen_adapter_sha256']
    base_dir=parent/'reserved-test'
    raw=json.loads((base_dir/'predictions.json').read_text(encoding='utf-8'))
    q={r['id']:dict(source=r['text'],prediction=r['prediction']) for r in raw}
    b=read_cache(REPORT/'byt5-reserved.jsonl')
    assert all(r['adapter_sha256']==lock['models']['byt5_adapter_sha256'] for r in b.values())
    rows=[dict(id=r['id'],text=r['text'],corrected_text=r['corrections'][0],corrections=r['corrections']) for r in raw]
    import errant
    import joblib
    from gec_evaluation import m2_block,ERRANT_PROTOCOL
    from qwen_detection_scores import score_detection
    from evaluate_gec_decoding import f_scores
    annotator=errant.load('en');model=joblib.load(REPORT/'selector.joblib')
    records=get_records(annotator,rows,q,b);results={}
    for name in ('qwen','byt5','ensemble'):
        # Fixed inputs and selector: regenerate interrupted scoring without refitting.
        dest=REPORT/f'reserved-{name}';dest.mkdir(exist_ok=True)
        shutil.copyfile(base_dir/'reference.m2',dest/'reference.m2')
        hyps=[];predictions=[];n_correct=kept=0
        method=lock['method'] if name=='ensemble' else name
        for rec in records:
            r=rec['row'];out=output_one(rec,q,b,method,lock['threshold'] or 0,model)
            hyps.append(m2_block(annotator,r['text'],out['prediction']))
            predictions.append(dict(id=r['id'],source=r['text'],**out))
            if any(' '.join(t.split())==' '.join(r['text'].split()) for t in r['corrections']):
                n_correct+=1;kept+=' '.join(out['prediction'].split())==' '.join(r['text'].split())
        (dest/'hypothesis.m2').write_text(''.join(hyps),encoding='utf-8')
        p=subprocess.run([sys.executable,'-m','errant.commands.compare_m2','-hyp',str(dest/'hypothesis.m2'),'-ref',str(dest/'reference.m2')],
                          capture_output=True,text=True,encoding='utf-8',check=True)
        (dest/'errant.txt').write_text(p.stdout,encoding='utf-8')
        values=next(l.split() for l in p.stdout.splitlines() if len(l.split())==6 and all(x.isdigit() for x in l.split()[:3]))
        metrics=f_scores(*map(int,values[:3]));detection=score_detection(dest)
        report=dict(method=method,metrics=metrics,detection=detection,n=len(rows),protocol=ERRANT_PROTOCOL,
                    proposer_coverage=dict(qwen_incomplete=sum(r['incomplete'] for r in raw),
                         qwen_overlength=sum(r['overlength'] for r in raw),
                         byt5_incomplete=sum(r['incomplete'] for r in b.values()),byt5_overlength=sum(r['overlength'] for r in b.values())),
                    source_unchanged_in_any_reference_n=n_correct,no_edit_kept=kept,
                    no_edit_accuracy=kept/n_correct if n_correct else None,
                    correction_goal_70_70=all(metrics[k]>=.7 for k in ('precision','recall')),
                    span_detection_goal_70_70=all(detection['span_detection'][k]>=.7 for k in ('precision','recall')),
                    limitations=['ERRANT multi-reference correction, not official CoNLL M2 scorer.',
                                 'Reference non-matches may include valid alternatives; mixed edits require context review.',
                                 'Both generator checkpoints and selector threshold were locked before this comparison.'])
        write(dest/'predictions.json',predictions);write(dest/'report.json',report);results[name]=report
        print(json.dumps({'stage':'reserved_scored','method':name,'metrics':metrics}),flush=True)
    # Ensure reuse of the frozen Qwen baseline did not change the evaluation recipe.
    baseline=json.loads((base_dir/'report.json').read_text(encoding='utf-8'))['correction']
    assert all(results['qwen']['metrics'][k]==baseline[k] for k in ('tp','fp','fn'))
    write(REPORT/'reserved-comparison.json',dict(completed=True,selection=lock,results=results,
          deployment='none',test_used_for_training_or_threshold_selection=False,
          final_input_and_reference_provenance=str(base_dir/'protocol.json')))
    print(json.dumps({'stage':'completed','report':str(REPORT/'reserved-comparison.json')}),flush=True)

if __name__=='__main__':main()
