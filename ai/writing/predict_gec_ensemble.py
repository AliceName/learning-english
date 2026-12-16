"""Cache proposals sequentially; neither generator receives reference corrections."""
import argparse
import json
from pathlib import Path
from train_qwen_gec import ROOT,SNAPSHOT,prompt,sha,write
from train_qwen_precision import SHARDED

DATA=ROOT/'.cache/prepared/gec-ensemble-20261212-v2'
REPORT=ROOT.parent.parent/'reports/gec-ensemble-20261212'

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--model',choices=['qwen','byt5'],required=True)
    ap.add_argument('--reserved',action='store_true');args=ap.parse_args()
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'));spec=manifest['models']
    adapter=Path(spec[args.model]);weight=adapter/('adapter_model.safetensors' if args.model=='qwen' else 'best/adapter_model.safetensors')
    assert sha(weight)==spec[f'{args.model}_adapter_sha256']
    rows=[]
    if args.reserved:
        # Open only after selector is locked. Reuse the exact already-frozen Qwen test inputs.
        assert (REPORT/'selector-lock.json').exists()
        path=REPORT.parent/'qwen-gec-broad-20261212/reserved-test/predictions.json'
        original=json.loads(path.read_text(encoding='utf-8'))
        rows=[dict(id=r['id'],text=r['text'],split='reserved') for r in original]
    else:
        for split in ('fit','calibration','evaluation'):
            path=DATA/f'{split}.jsonl';assert sha(path)==manifest['files'][path.name]
            rows.extend(dict(id=r['id'],text=r['text'],split=split) for r in map(json.loads,path.read_text(encoding='utf-8').splitlines()))
    out=REPORT/(f'{args.model}-reserved.jsonl' if args.reserved else f'{args.model}-proposals.jsonl')
    cached={}
    if out.exists():
        for line in out.read_text(encoding='utf-8').splitlines():
            r=json.loads(line);assert r['id'] not in cached;cached[r['id']]=r
    for row in rows:
        if row['id'] in cached:assert cached[row['id']]['source']==row['text']
    pending=[r for r in rows if r['id'] not in cached]
    if not pending:
        write(out.with_suffix('.manifest.json'),dict(completed=True,model=args.model,n=len(rows),adapter_sha256=spec[f'{args.model}_adapter_sha256'],predictions_sha256=sha(out),source_only_model_input=True))
        print(json.dumps({'model':args.model,'cached':len(rows),'stage':'already_complete'}),flush=True);return
    import torch
    from peft import PeftModel
    from transformers import AutoTokenizer,AutoModelForCausalLM,BitsAndBytesConfig
    torch.set_num_threads(2)
    if args.model=='qwen':
        tok=AutoTokenizer.from_pretrained(SNAPSHOT,local_files_only=True);tok.pad_token=tok.eos_token
        quant=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float32)
        base=AutoModelForCausalLM.from_pretrained(SHARDED,local_files_only=True,quantization_config=quant,
                                                device_map={'':'cuda:0'},torch_dtype=torch.float32,attn_implementation='eager')
        model=PeftModel.from_pretrained(base,adapter).eval()
    else:
        from modeling import load_base
        from training_state import validate_loadable_run
        run=validate_loadable_run(adapter,'gec');tok=AutoTokenizer.from_pretrained(adapter/'best',use_fast=False,local_files_only=True)
        model=PeftModel.from_pretrained(load_base(run['model_id'],'gec',torch.float32,revision=run['base_revision'],device='cuda'),adapter/'best').eval()
    model.config.use_cache=True
    with out.open('a',encoding='utf-8',newline='\n') as f:
        for i,row in enumerate(pending):
            if args.model=='qwen':
                seq=prompt(tok,row['text']);ids=torch.tensor([seq],device='cuda');start=len(seq)
            else:
                seq=tok(row['text'])['input_ids'];ids=torch.tensor([seq],device='cuda');start=0
            overlength=len(seq)>(2048 if args.model=='qwen' else 384)
            incomplete=False
            if overlength:prediction=row['text']
            else:
                with torch.inference_mode():
                    gen=model.generate(input_ids=ids,attention_mask=torch.ones_like(ids),do_sample=False,num_beams=1,
                                       max_new_tokens=384,use_cache=True,pad_token_id=tok.pad_token_id,eos_token_id=tok.eos_token_id)
                new=gen[0,start:].tolist();prediction=' '.join(tok.decode(new,skip_special_tokens=True).split())
                incomplete=tok.eos_token_id not in new
                if incomplete or not prediction:prediction=row['text']
            result=dict(id=row['id'],split=row['split'],source=row['text'],prediction=prediction,
                        incomplete=incomplete,overlength=overlength,model=args.model,adapter_sha256=spec[f'{args.model}_adapter_sha256'])
            f.write(json.dumps(result,ensure_ascii=False)+'\n');f.flush()
            if (i+1)%16==0:print(json.dumps({'model':args.model,'generated':len(cached)+i+1,'total':len(rows)}),flush=True)
    write(out.with_suffix('.manifest.json'),dict(completed=True,model=args.model,n=len(rows),adapter_sha256=spec[f'{args.model}_adapter_sha256'],
          predictions_sha256=sha(out),source_only_model_input=True,generation=dict(do_sample=False,num_beams=1,max_new_tokens=384,batch_size=1)))
    print(json.dumps({'stage':'completed','model':args.model,'rows':len(rows)}),flush=True)

if __name__=='__main__':main()
