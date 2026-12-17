"""Evaluate one dev-selected, hash-locked candidate once on the reserved test."""
import argparse
import json
import subprocess
import sys
from train_qwen_gec import ROOT,SNAPSHOT,TRAIN,DEV,prompt,sha,write
from train_qwen_precision import SHARDED
from prepare_clang8 import exclusion_keys

DATA=ROOT/'.cache/prepared/qwen-target70-20261212-v2'

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--selection',required=True,type=__import__('pathlib').Path)
    ap.add_argument('--output',required=True,type=__import__('pathlib').Path);args=ap.parse_args()
    lock=json.loads(args.selection.read_text(encoding='utf-8'));checkpoint=__import__('pathlib').Path(lock['checkpoint'])
    assert sha(checkpoint/'adapter_model.safetensors')==lock['adapter_sha256']
    manifest=json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    assert sha(DATA/'reserved-test.jsonl')==manifest['files']['reserved-test.jsonl']
    if args.output.exists():raise FileExistsError('Test output exists; refusing repeated test-based tuning')
    args.output.mkdir(parents=True)
    from nltk.tokenize.treebank import TreebankWordDetokenizer
    detok=TreebankWordDetokenizer().detokenize
    seen=set()
    for p in (TRAIN,DEV):
        for line in p.read_text(encoding='utf-8').splitlines():
            r=json.loads(line)
            for field in ('text','corrected_text'):seen.update(exclusion_keys(r[field]))
    from prepare_qwen_precision import PAIRS,KEEP
    for _,s,t in PAIRS:
        seen.update(exclusion_keys(s));seen.update(exclusion_keys(t))
    for s in KEEP:seen.update(exclusion_keys(s))
    for path in (ROOT/'.cache/prepared/qwen-target70-20261212-v2/preferences.jsonl',
                 ROOT/'.cache/prepared/qwen-broad-preferences-20261212-v4/preferences.jsonl'):
        for line in path.read_text(encoding='utf-8').splitlines():
            r=json.loads(line)
            for field in ('text','chosen','rejected'):seen.update(exclusion_keys(r[field]))
    rows=[];excluded=[]
    for line in (DATA/'reserved-test.jsonl').read_text(encoding='utf-8').splitlines():
        r=json.loads(line);source=detok(r['text'].split());targets=[detok(x.split()) for x in r['corrections']]
        keys=set().union(*(exclusion_keys(x) for x in [source]+targets))
        if keys&seen:excluded.append(r['id'])
        else:rows.append(dict(id=r['id'],text=source,corrections=targets))
    write(args.output/'protocol.json',dict(checkpoint=lock,split='reserved CoNLL14 local holdout',
          gold_file_sha256=sha(DATA/'reserved-test.jsonl'),n=len(rows),detokenization_overlap_removed=excluded,
          tokenization='TreebankWordDetokenizer source/references, then identical ERRANT tokenise=True',
          scoring='ERRANT span correction with all reconstructed annotator references, NOT official CoNLL M2 scorer',
          generation=dict(do_sample=False,num_beams=1,max_new_tokens=384,batch_size=1),
          context='No context truncation; any >2048-token prompt retained as source and counted in coverage',
          limitation='Unknown pretraining contamination; public test no longer pristine for future tuning after this evaluation'))
    import torch
    import errant
    from transformers import AutoTokenizer,AutoModelForCausalLM,BitsAndBytesConfig
    from peft import PeftModel
    from gec_evaluation import m2_block,ERRANT_PROTOCOL
    torch.set_num_threads(2)
    tok=AutoTokenizer.from_pretrained(SNAPSHOT,local_files_only=True);tok.pad_token=tok.eos_token
    q=BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float32)
    base=AutoModelForCausalLM.from_pretrained(SHARDED,local_files_only=True,quantization_config=q,device_map={'':'cuda:0'},torch_dtype=torch.float32,attn_implementation='eager')
    model=PeftModel.from_pretrained(base,checkpoint).eval();model.config.use_cache=True
    annotator=errant.load('en');refs=[];hyps=[];predictions=[]
    for i,r in enumerate(rows):
        p=prompt(tok,r['text']);overlength=len(p)>2048;incomplete=False
        if overlength:pred=r['text']
        else:
            ids=torch.tensor([p],device='cuda')
            with torch.inference_mode():
                gen=model.generate(input_ids=ids,attention_mask=torch.ones_like(ids),do_sample=False,num_beams=1,max_new_tokens=384,pad_token_id=tok.pad_token_id,eos_token_id=tok.eos_token_id,use_cache=True)
            new=gen[0,len(p):].tolist();pred=' '.join(tok.decode(new,skip_special_tokens=True).split())
            incomplete=tok.eos_token_id not in new
            if incomplete or not pred:pred=r['text']
        reference_lines=[];header=None
        for a,t in enumerate(r['corrections']):
            block=m2_block(annotator,r['text'],t).strip().splitlines()
            if header is None:header=block[0]
            assert header==block[0]
            reference_lines.extend(x.rsplit('|||',1)[0]+'|||'+str(a) for x in block[1:])
        refs.append(header+'\n'+'\n'.join(reference_lines)+'\n\n')
        hyps.append(m2_block(annotator,r['text'],pred))
        predictions.append(dict(**r,prediction=pred,overlength=overlength,incomplete=incomplete))
        if (i+1)%32==0:print(json.dumps({'stage':'reserved_test','evaluated':i+1,'total':len(rows)}),flush=True)
    (args.output/'reference.m2').write_text(''.join(refs),encoding='utf-8');(args.output/'hypothesis.m2').write_text(''.join(hyps),encoding='utf-8')
    p=subprocess.run([sys.executable,'-m','errant.commands.compare_m2','-hyp',str(args.output/'hypothesis.m2'),'-ref',str(args.output/'reference.m2')],capture_output=True,text=True,encoding='utf-8',check=True)
    (args.output/'errant.txt').write_text(p.stdout,encoding='utf-8')
    values=next(l.split() for l in p.stdout.splitlines() if len(l.split())==6 and all(v.isdigit() for v in l.split()[:3]))
    tp,fp,fn=map(int,values[:3]);den=1.25*tp+fp+.25*fn
    metrics=dict(tp=tp,fp=fp,fn=fn,precision=tp/(tp+fp) if tp+fp else 0,recall=tp/(tp+fn) if tp+fn else 0,f05=1.25*tp/den if den else 0)
    from qwen_detection_scores import score_detection
    detection=score_detection(args.output)
    report=dict(completed=True,checkpoint=str(checkpoint),sample_count=len(rows),scoring_protocol=ERRANT_PROTOCOL,
                correction=metrics,detection=detection,goals=dict(precision=.70,recall=.70),
                correction_goal_achieved=metrics['precision']>=.70 and metrics['recall']>=.70,
                span_detection_goal_achieved=all(detection['span_detection'][k]>=.70 for k in ('precision','recall')),
                coverage=dict(overlength=sum(p['overlength'] for p in predictions),incomplete=sum(p['incomplete'] for p in predictions)))
    write(args.output/'predictions.json',predictions);write(args.output/'report.json',report)
    print(json.dumps(report,indent=2),flush=True)

if __name__=='__main__':main()
