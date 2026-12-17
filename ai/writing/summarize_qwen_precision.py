"""Collect completed controlled precision trials without changing serving."""
import json
from train_qwen_gec import ROOT, write

def main():
    report=ROOT.parent.parent/'reports/qwen-gec-precision-20261212'
    parent=json.loads((ROOT/'artifacts/qwen-gec-1p5b-e2-pilot-20261211-r2/run.json').read_text(encoding='utf-8'))
    runs={name:json.loads((ROOT/f'artifacts/qwen-gec-precision-{name}-20261212-v2/run.json').read_text(encoding='utf-8'))
          for name in ('control','curated')}
    assert all(r['completed'] for r in runs.values())
    assert runs['control']['initial_adapter_tensor_sha256']==runs['curated']['initial_adapter_tensor_sha256']
    result=dict(kind='controlled_precision_trial_on_reused_dev_not_independent_test',
                parent=dict(metrics=parent['evaluation']['metrics'],no_edit_accuracy=parent['evaluation']['no_edit_accuracy']),
                trials={n:{k:r[k] for k in ('branch','global_steps','train_metrics','evaluations','selected','decision')}
                        for n,r in runs.items()},deployment='none',
                limitations=['Small reused dev; both candidate selection and data design used dev observations.',
                             'Supplemental examples are agent authored and reviewed, not expert validated.',
                             'Independent benchmark still required for generalization claims.'])
    write(report/'comparison.json',result)
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
