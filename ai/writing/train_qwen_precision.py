"""Controlled warm-start calibration; no production integration."""
import argparse
import json
import math
from pathlib import Path
from train_qwen_gec import ROOT, SNAPSHOT, MODEL, REVISION, DEV, EXPECTED, sha, write, prompt, evaluate

PARENT=ROOT/'artifacts/qwen-gec-1p5b-e2-pilot-20261211-r2'
DATA=ROOT/'.cache/prepared/qwen-gec-precision-20261212-v3'
SHARDED=ROOT/'.cache/qwen-1p5b-sharded-989aa798-v1'

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--branch',choices=['control','curated'],required=True)
    ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--smoke',action='store_true')
    ap.add_argument('--resume',action='store_true')
    args=ap.parse_args()
    parent=json.loads((PARENT/'run.json').read_text(encoding='utf-8'))
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    train=DATA/f'{args.branch}.jsonl'
    assert parent['completed'] and sha(PARENT/'adapter/adapter_model.safetensors')==parent['adapter_sha256']
    assert sha(train)==manifest['files'][train.name] and sha(DEV)==EXPECTED['dev']
    if args.output.exists() and not args.resume: raise FileExistsError(args.output)
    args.output.mkdir(parents=True,exist_ok=args.resume)
    import torch
    from transformers import AutoTokenizer,AutoModelForCausalLM,BitsAndBytesConfig,Trainer,TrainingArguments,TrainerCallback,set_seed
    from peft import PeftModel,prepare_model_for_kbit_training
    set_seed(42);torch.set_num_threads(2)
    tok=AutoTokenizer.from_pretrained(SNAPSHOT,local_files_only=True);tok.pad_token=tok.eos_token
    rows=[json.loads(x) for x in train.read_text(encoding='utf-8').splitlines()]
    encoded=[]
    for r in rows:
        pre=prompt(tok,r['text']);target=tok(r['corrected_text'],add_special_tokens=False)['input_ids']+[tok.eos_token_id]
        if len(pre)+len(target)>512: raise ValueError('Overlength calibration row: no silent truncation')
        encoded.append(dict(input_ids=pre+target,attention_mask=[1]*(len(pre)+len(target)),labels=[-100]*len(pre)+target))
    if args.smoke:encoded=sorted(encoded,key=lambda r:len(r['input_ids']),reverse=True)[:16]
    ids=parent['evaluation']['sample_ids'];byid={r['id']:r for r in [json.loads(x) for x in DEV.read_text(encoding='utf-8').splitlines()]}
    evalrows=[byid[x] for x in ids]
    cfg=dict(kind='smoke' if args.smoke else 'qwen_precision_calibration',branch=args.branch,completed=False,release_eligible=False,
             model=MODEL,revision=REVISION,parent=str(PARENT),parent_adapter_sha256=parent['adapter_sha256'],
             train_sha256=sha(train),dev_sha256=EXPECTED['dev'],rows=len(encoded),learning_rate=2e-5,
             max_steps=2 if args.smoke else 512,seed=42,batch_size=1,gradient_accumulation=1 if args.smoke else 16,
             script_sha256=sha(__file__),helper_sha256=sha(ROOT/'train_qwen_gec.py'),
             sharded_equivalence_sha256=sha(SHARDED/'equivalence.json'),
             sample_ids_sha256=parent['sample_ids_sha256'],evaluations=[],
             selection_gate='F0.5 >= parent, precision > parent, no-edit accuracy > parent, recall >= parent - 0.05; dev-only exploratory')
    if args.resume:
        old=json.loads((args.output/'run.json').read_text(encoding='utf-8'))
        for k in ('train_sha256','dev_sha256','parent_adapter_sha256','script_sha256','helper_sha256'):
            assert old[k]==cfg[k],k
        cfg['evaluations']=old['evaluations']
    write(args.output/'run.json',cfg)
    quant=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float32)
    base=AutoModelForCausalLM.from_pretrained(SHARDED,local_files_only=True,quantization_config=quant,
                                            device_map={'':'cuda:0'},torch_dtype=torch.float32,attn_implementation='eager')
    base=prepare_model_for_kbit_training(base,use_gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':False})
    model=PeftModel.from_pretrained(base,PARENT/'adapter',is_trainable=True)
    model.config.use_cache=False
    from training_state import adapter_tensor_hash
    cfg['initial_adapter_tensor_sha256']=adapter_tensor_hash(model)
    print(json.dumps({'stage':'training','branch':args.branch,'rows':len(encoded),'initial_adapter_tensor_sha256':cfg['initial_adapter_tensor_sha256']}),flush=True)
    write(args.output/'run.json',cfg)
    class Collator:
        def __call__(self,items):
            assert len(items)==1
            return {k:torch.tensor([v],dtype=torch.long) for k,v in items[0].items()}
    class Diagnostic(TrainerCallback):
        def on_save(self,arguments,state,control,model=None,**kwargs):
            if args.smoke:return
            was_training=model.training
            try:
                dest=args.output/f'evaluation-step-{state.global_step}'
                if dest.exists():raise FileExistsError(dest)
                report=evaluate(model,tok,evalrows,dest)
                cfg['evaluations'].append(dict(step=state.global_step,report=str(dest/'report.json'),metrics=report['metrics'],no_edit_accuracy=report['no_edit_accuracy']))
                write(args.output/'run.json',cfg)
            finally:
                model.config.use_cache=False;model.train(was_training)
    training=TrainingArguments(output_dir=str(args.output),max_steps=cfg['max_steps'],
        per_device_train_batch_size=1,gradient_accumulation_steps=cfg['gradient_accumulation'],learning_rate=2e-5,
        optim='adamw_torch',weight_decay=.01,lr_scheduler_type='linear',warmup_ratio=.03,
        gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':False},fp16=False,bf16=False,
        logging_steps=1 if args.smoke else 10,save_strategy='steps',save_steps=1 if args.smoke else 128,
        save_total_limit=None,report_to=[],dataloader_num_workers=0,seed=42,data_seed=42,
        remove_unused_columns=False,disable_tqdm=True)
    trainer=Trainer(model=model,args=training,train_dataset=encoded,data_collator=Collator(),callbacks=[Diagnostic()])
    result=trainer.train(resume_from_checkpoint=True if args.resume else None)
    trainer.save_model(str(args.output/'adapter'));tok.save_pretrained(args.output/'adapter')
    if not math.isfinite(result.metrics['train_loss']):raise ValueError('Non-finite training loss')
    from safetensors.torch import load_file
    tensors=load_file(str(args.output/'adapter/adapter_model.safetensors'))
    assert tensors and all(torch.isfinite(t).all() for t in tensors.values())
    baseline=parent['evaluation'];m=baseline['metrics']
    eligible=[e for e in cfg['evaluations'] if e['metrics']['f05']>=m['f05'] and e['metrics']['precision']>m['precision']
              and e['no_edit_accuracy']>baseline['no_edit_accuracy'] and e['metrics']['recall']>=m['recall']-.05]
    cfg['selected']=max(eligible,key=lambda e:e['metrics']['f05']) if eligible else None
    cfg['decision']='candidate_for_further_independent_validation' if eligible else 'retain_original_adapter'
    cfg.update(completed=True,train_metrics=result.metrics,global_steps=trainer.state.global_step,
               adapter_sha256=sha(args.output/'adapter/adapter_model.safetensors'),peak_cuda_mib=torch.cuda.max_memory_allocated()/2**20)
    write(args.output/'run.json',cfg)
    print(json.dumps({'stage':'completed','branch':args.branch,'decision':cfg['decision'],'selected':cfg['selected']}),flush=True)

if __name__=='__main__':main()
