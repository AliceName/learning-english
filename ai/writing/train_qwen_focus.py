"""Compare broad uniform and token-edit-focused DPO; not an EPO reproduction."""
import argparse
import json
import math
import random
from difflib import SequenceMatcher
from pathlib import Path
from train_qwen_gec import ROOT,SNAPSHOT,DEV,EXPECTED,prompt,evaluate,sha,write
from train_qwen_precision import SHARDED

DATA=ROOT/'.cache/prepared/qwen-broad-preferences-20261212-v4'
PARENT=ROOT/'artifacts/qwen-gec-dpo-pilot-20261212-v1/checkpoint-128'
BASE_REPORT=ROOT/'artifacts/qwen-gec-dpo-pilot-20261212-v1/evaluation-step-128/report.json'

def edit_weights(a,b,focus):
    wa=[1.]*len(a);wb=[1.]*len(b)
    if focus:
        for tag,i,j,k,l in SequenceMatcher(None,a,b,autojunk=False).get_opcodes():
            if tag=='equal':continue
            for weights,start,end in ((wa,i,j),(wb,k,l)):
                for q in range(start,end):weights[q]=2.
                if start<len(weights):weights[start]=4.
    return wa,wb

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);ap.add_argument('--smoke',action='store_true')
    ap.add_argument('--mode',choices=['uniform','focus'],required=True)
    args=ap.parse_args()
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    assert manifest['status']=='prepared_train_only'
    assert sha(DATA/'preferences.jsonl')==manifest['files']['preferences.jsonl'] and sha(DEV)==EXPECTED['dev']
    args.output.mkdir(parents=True,exist_ok=False)
    import torch
    import torch.nn.functional as F
    from transformers import AutoTokenizer,AutoModelForCausalLM,BitsAndBytesConfig,set_seed,get_linear_schedule_with_warmup
    from peft import PeftModel,prepare_model_for_kbit_training
    set_seed(42);torch.set_num_threads(2)
    tok=AutoTokenizer.from_pretrained(SNAPSHOT,local_files_only=True);tok.pad_token=tok.eos_token
    data=[json.loads(l) for l in (DATA/'preferences.jsonl').read_text(encoding='utf-8').splitlines()]
    encoded=[]
    for row in data:
        pre=prompt(tok,row['text']);item={}
        for name in ('chosen','rejected'):
            target=tok(row[name],add_special_tokens=False)['input_ids']+[tok.eos_token_id]
            if len(pre)+len(target)>512:raise ValueError('Overlength preference')
            item[name]=(pre+target,len(pre))
        a=item['chosen'][0][len(pre):];b=item['rejected'][0][len(pre):]
        wa,wb=edit_weights(a,b,args.mode=='focus')
        item['chosen']+= (wa,);item['rejected']+=(wb,)
        encoded.append(item)
    if args.smoke:
        # Stress both long pairs and identity pairs within the existing small memory budget.
        order=sorted(range(len(encoded)),key=lambda i:len(encoded[i]['chosen'][0])+len(encoded[i]['rejected'][0]),reverse=True)[:3]
        preserve=next(i for i,r in enumerate(data) if r['group']=='preserve')
        if preserve not in order:order.append(preserve)
        encoded=[encoded[i] for i in order];data=[data[i] for i in order]
    steps=2 if args.smoke else 256;accum=1 if args.smoke else 4
    cfg=dict(kind='preference_smoke' if args.smoke else 'broad_preference_comparison',mode=args.mode,completed=False,release_eligible=False,
             train_pairs=len(encoded),train_sha256=sha(DATA/'preferences.jsonl'),parent=str(PARENT),
             parent_adapter_sha256=sha(PARENT/'adapter_model.safetensors'),script_sha256=sha(__file__),
             helper_sha256=sha(ROOT/'train_qwen_gec.py'),dev_sha256=EXPECTED['dev'],
             train_manifest_sha256=sha(DATA/'manifest.json'),test_manifest_sha256=manifest['test_manifest_sha256'],test_used_for_selection=False,
             learning_rate=5e-6,beta=.1,chosen_nll_weight=.1,steps=steps,gradient_accumulation=accum,
             dropout_policy='disabled for both frozen reference and policy likelihoods',seed=42,
             sampling='fixed shuffled schedule; preserve pairs weight 3, correction pairs weight 1',
             edit_weights=dict(nonedit=1,edit=2 if args.mode=='focus' else 1,pivot=4 if args.mode=='focus' else 1),
             evaluations=[],goals=dict(correction_precision=.70,correction_recall=.70),goal_status='not_measured_on_reserved_test')
    quant=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float32)
    base=AutoModelForCausalLM.from_pretrained(SHARDED,local_files_only=True,quantization_config=quant,
                                            device_map={'':'cuda:0'},torch_dtype=torch.float32,attn_implementation='eager')
    base=prepare_model_for_kbit_training(base,use_gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':False})
    model=PeftModel.from_pretrained(base,PARENT,is_trainable=True);model.config.use_cache=False
    from training_state import adapter_tensor_hash
    cfg['initial_adapter_tensor_sha256']=adapter_tensor_hash(model)
    for module in model.modules():
        if isinstance(module,torch.nn.Dropout):module.p=0
    def likelihood(item):
        ids,prefix,weights=item
        tokens=torch.tensor([ids],device='cuda')
        logits=model(input_ids=tokens,attention_mask=torch.ones_like(tokens),use_cache=False).logits
        # Only completion targets contribute. Shift aligns token t with prediction t-1.
        logp=F.log_softmax(logits[0,prefix-1:-1].float(),dim=-1)
        target=tokens[0,prefix:]
        selected=logp.gather(-1,target[:,None]).squeeze(-1)
        return (selected*torch.tensor(weights,device='cuda')).sum(),selected.sum(),len(target)
    print(json.dumps({'stage':'reference_cache','pairs':len(encoded)}),flush=True)
    model.eval();reference=[]
    with torch.no_grad():
        for i,item in enumerate(encoded):
            chosen,_,_=likelihood(item['chosen']);rejected,_,_=likelihood(item['rejected'])
            reference.append(float(chosen-rejected))
            if (i+1)%32==0:print(json.dumps({'stage':'reference_cache','cached':i+1,'total':len(encoded)}),flush=True)
    write(args.output/'reference-margins.json',reference)
    model.train()
    parameters=[p for p in model.parameters() if p.requires_grad]
    optimizer=torch.optim.AdamW(parameters,lr=5e-6,weight_decay=.01)
    scheduler=get_linear_schedule_with_warmup(optimizer,4 if not args.smoke else 0,steps)
    # Schedule is fixed before the first optimizer update and independent of dev scores.
    schedule=[];rng=random.Random(42)
    weighted=[i for i,r in enumerate(data[:len(encoded)]) for _ in range(3 if r['group']=='preserve' else 1)]
    while len(schedule)<steps*accum:
        order=weighted[:];rng.shuffle(order);schedule.extend(order)
    start=0
    write(args.output/'run.json',cfg)
    parent=json.loads(BASE_REPORT.read_text(encoding='utf-8'));ids=parent['sample_ids']
    import hashlib
    if hashlib.sha256('\n'.join(ids).encode()).hexdigest()!='35f07e6b83cae9cc12aa839dcd75b66f5536918b22c5f8434f58648db150a909':
        raise ValueError('Dev diagnostic IDs changed')
    byid={r['id']:r for r in [json.loads(l) for l in DEV.read_text(encoding='utf-8').splitlines()]}
    evalrows=[byid[x] for x in ids]
    for step in range(start,steps):
        optimizer.zero_grad(set_to_none=True);total_loss=0.;wins=0
        for j in range(accum):
            idx=schedule[step*accum+j];item=encoded[idx]
            chosen,raw_chosen,n=likelihood(item['chosen']);rejected,_,_=likelihood(item['rejected'])
            gap=chosen-rejected-reference[idx]
            loss=-F.logsigmoid(.1*gap)+.1*(-raw_chosen/n)
            if not torch.isfinite(loss):raise ValueError('Non-finite preference loss')
            total_loss+=loss.item();wins+=float(gap.detach()>0)
            (loss/accum).backward()
        norm=torch.nn.utils.clip_grad_norm_(parameters,1.)
        if not torch.isfinite(norm):raise ValueError('Non-finite gradient')
        optimizer.step();scheduler.step()
        if (step+1)%4==0 or args.smoke:
            print(json.dumps({'step':step+1,'total_steps':steps,'loss':total_loss/accum,'preference_win_fraction':wins/accum,'grad_norm':float(norm)}),flush=True)
        if args.smoke or (step+1)%128==0:
            checkpoint=args.output/f'checkpoint-{step+1}';model.save_pretrained(checkpoint);tok.save_pretrained(checkpoint)
            if not args.smoke:
                try:
                    r=evaluate(model,tok,evalrows,args.output/f'evaluation-step-{step+1}')
                    from qwen_detection_scores import score_detection
                    score_detection(args.output/f'evaluation-step-{step+1}')
                    cfg['evaluations'].append(dict(step=step+1,metrics=r['metrics'],no_edit_accuracy=r['no_edit_accuracy'],report=str(args.output/f'evaluation-step-{step+1}/report.json')))
                finally:model.train();model.config.use_cache=False
            write(args.output/'run.json',cfg)
    from safetensors.torch import load_file
    tensors=load_file(str(checkpoint/'adapter_model.safetensors'))
    assert tensors and all(torch.isfinite(v).all() for v in tensors.values())
    m=parent['metrics']
    valid=[e for e in cfg['evaluations'] if e['metrics']['f05']>m['f05'] and e['metrics']['precision']>=m['precision']
           and e['no_edit_accuracy']>=parent['no_edit_accuracy'] and e['metrics']['recall']>=m['recall']]
    cfg.update(completed=True,global_steps=steps,selected=max(valid,key=lambda e:e['metrics']['f05']) if valid else None,
               decision='retain_parent_if_no_qualified_candidate',peak_cuda_mib=torch.cuda.max_memory_allocated()/2**20)
    write(args.output/'run.json',cfg)
    print(json.dumps({'stage':'completed','selected':cfg['selected'],'peak_cuda_mib':cfg['peak_cuda_mib']}),flush=True)

if __name__=='__main__':main()
