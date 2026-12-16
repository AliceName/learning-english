"""Cache frozen original DPO reference likelihoods for the reviewed TRAIN pairs only."""
import json,sys
from train_qwen_gec import ROOT,SNAPSHOT,prompt,sha,write
from train_qwen_precision import SHARDED

DATA=ROOT/'.cache/prepared/qwen-gec-reviewed-dpo-20261213-v1'
REPORT=ROOT.parent.parent/'reports/qwen-gec-dpo-reviewed-20261213'
PARENT_RUN=ROOT/'artifacts/qwen-gec-dpo-pilot-20261212-v1'

def main():
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    assert sha(DATA/'preferences.jsonl')==manifest['preferences_sha256']
    assert manifest['rows']==135 and manifest['validation_queue_rows_added_to_train']==0
    prior=json.loads((PARENT_RUN/'run.json').read_text(encoding='utf-8'))
    reference_path=ROOT/'artifacts/qwen-gec-precision-curated-20261212-v2/checkpoint-128'
    assert sha(reference_path/'adapter_model.safetensors')==prior['parent_adapter_sha256']
    rows=list(map(json.loads,(DATA/'preferences.jsonl').read_text(encoding='utf-8').splitlines()))
    config=dict(train_sha256=sha(DATA/'preferences.jsonl'),reference_adapter_sha256=prior['parent_adapter_sha256'],
        helper_sha256=sha(ROOT/'train_qwen_gec.py'),sharded_equivalence_sha256=sha(SHARDED/'equivalence.json'),
        method='completion-only sum log probabilities, NF4 double quant FP32 compute, dropout disabled',rows=len(rows))
    config_path=REPORT/'reference-config.json'
    if config_path.exists():assert json.loads(config_path.read_text(encoding='utf-8'))==config
    else:write(config_path,config)
    out=REPORT/'reference-margins.json'
    cached=json.loads(out.read_text(encoding='utf-8')) if out.exists() else []
    assert len(cached)<=len(rows)
    if len(cached)<len(rows):
        import torch
        import torch.nn.functional as F
        from transformers import AutoTokenizer,AutoModelForCausalLM,BitsAndBytesConfig
        from peft import PeftModel
        torch.set_num_threads(2)
        tok=AutoTokenizer.from_pretrained(SNAPSHOT,local_files_only=True);tok.pad_token=tok.eos_token
        quant=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float32)
        base=AutoModelForCausalLM.from_pretrained(SHARDED,local_files_only=True,quantization_config=quant,
            device_map={'':'cuda:0'},torch_dtype=torch.float32,attn_implementation='eager')
        model=PeftModel.from_pretrained(base,reference_path).eval();model.config.use_cache=False
        for module in model.modules():
            if isinstance(module,torch.nn.Dropout):module.p=0
        def likelihood(source,target):
            prefix=prompt(tok,source);completion=tok(target,add_special_tokens=False)['input_ids']+[tok.eos_token_id]
            assert len(prefix)+len(completion)<=512
            tokens=torch.tensor([prefix+completion],device='cuda')
            logits=model(input_ids=tokens,attention_mask=torch.ones_like(tokens),use_cache=False).logits
            logp=F.log_softmax(logits[0,len(prefix)-1:-1].float(),dim=-1)
            return logp.gather(-1,tokens[0,len(prefix):,None]).sum()
        with torch.inference_mode():
            for i in range(len(cached),len(rows)):
                row=rows[i];margin=float(likelihood(row['text'],row['chosen'])-likelihood(row['text'],row['rejected']))
                assert torch.isfinite(torch.tensor(margin))
                cached.append(margin);write(out,cached)
                if (i+1)%10==0:print(json.dumps(dict(stage='reference_cache',cached=i+1,total=len(rows))),flush=True)
    write(REPORT/'reference-manifest.json',dict(completed=True,**config,margins_sha256=sha(out)))
    print(json.dumps(dict(stage='completed',reference_pairs=len(cached))),flush=True)

if __name__=='__main__':main()
