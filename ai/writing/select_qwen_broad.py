"""Select solely on dev before the first reserved-test inference."""
import json
from train_qwen_gec import ROOT,sha,write

REPORT=ROOT.parent.parent/'reports/qwen-gec-broad-20261212'
PARENT=ROOT/'artifacts/qwen-gec-dpo-pilot-20261212-v1/checkpoint-128'

def main():
    runs={m:json.loads((ROOT/f'artifacts/qwen-gec-broad-{m}-20261212-v1/run.json').read_text(encoding='utf-8')) for m in ('uniform','focus')}
    assert all(r['completed'] for r in runs.values())
    assert runs['uniform']['initial_adapter_tensor_sha256']==runs['focus']['initial_adapter_tensor_sha256']
    candidates=[dict(r['selected'],mode=m) for m,r in runs.items() if r.get('selected')]
    selected=max(candidates,key=lambda x:x['metrics']['f05']) if candidates else None
    checkpoint=ROOT/f"artifacts/qwen-gec-broad-{selected['mode']}-20261212-v1/checkpoint-{selected['step']}" if selected else PARENT
    lock=dict(checkpoint=str(checkpoint.resolve()),adapter_sha256=sha(checkpoint/'adapter_model.safetensors'),
              selected=selected,selection='dev only; independent test predictions not available at selection time',
              selected_parent_if_no_qualification=selected is None)
    write(REPORT/'locked-selection.json',lock)
    write(REPORT/'comparison.json',dict(parent=str(PARENT),trials=runs,selection=lock,deployment='none'))
    print(json.dumps(lock,indent=2))

if __name__=='__main__':main()
