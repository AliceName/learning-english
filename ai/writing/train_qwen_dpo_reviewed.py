"""Reviewed TRAIN-only DPO trial from step 128; fixed validation and reversible checkpoints."""
import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import random
import time

from train_qwen_gec import ROOT, SNAPSHOT, DEV, EXPECTED, prompt, evaluate, sha, write
from train_qwen_precision import SHARDED

PARENT_RUN = ROOT / 'artifacts/qwen-gec-dpo-pilot-20261212-v1'
PARENT = PARENT_RUN / 'checkpoint-128'
BASE_REPORT = PARENT_RUN / 'evaluation-step-128/report.json'
DATA = ROOT / '.cache/prepared/qwen-gec-reviewed-dpo-20261213-v1'
TRAIN = DATA / 'preferences.jsonl'
REPORT = ROOT.parent.parent / 'reports/qwen-gec-dpo-reviewed-20261213'
INCUMBENT = ROOT / 'artifacts/qwen-gec-dpo-extra-epoch-20261213-v1/checkpoint-18'
INCUMBENT_REPORT = ROOT / 'artifacts/qwen-gec-dpo-extra-epoch-20261213-v1/evaluation-step-18/report.json'
PARENT_SHA = 'da6d1cbe89318429db22b4d94d387788eb7c4addab245f4c3bd6f876a6e9f6b6'
TRAIN_SHA = '791bf5e61fc63980b7783d12892b9457f4038b87d49985bb57669163be78da85'
IDS_SHA = '35f07e6b83cae9cc12aa839dcd75b66f5536918b22c5f8434f58648db150a909'


def epoch_schedule(rows, seed=42):
    """One pass over the existing weighted sampler; no open-ended recycling."""
    order = [i for i, row in enumerate(rows) for _ in range(3 if row['group'] == 'preserve' else 1)]
    random.Random(seed).shuffle(order)
    return order


def qualifies(candidate, baseline):
    return (candidate['metrics']['f05'] > baseline['metrics']['f05']
            and candidate['metrics']['precision'] >= baseline['metrics']['precision']
            and candidate['metrics']['recall'] >= baseline['metrics']['recall']
            and candidate['no_edit_accuracy'] >= baseline['no_edit_accuracy'])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--smoke', action='store_true')
    parser.add_argument('--resume', action='store_true')
    parser.add_argument('--stop-after', type=int, help='Save and stop at this optimizer step; resume test only')
    args = parser.parse_args()
    if args.stop_after is not None and not args.smoke:
        parser.error('--stop-after is only supported for the resume smoke test')
    assert sha(PARENT / 'adapter_model.safetensors') == PARENT_SHA
    assert sha(TRAIN) == TRAIN_SHA and sha(DEV) == EXPECTED['dev']
    manifest = json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    assert manifest['rows'] == 135 and manifest['preferences_sha256'] == TRAIN_SHA
    assert manifest['validation_queue_rows_added_to_train'] == 0
    for path, digest in manifest['holdout_files'].items():
        assert sha(Path(path)) == digest, 'Frozen holdout changed'
    # Recheck all preference fields against every protected source/reference alias.
    from prepare_clang8 import exclusion_keys
    protected = set()
    for path in manifest['holdout_files']:
        path = Path(path)
        if path.suffix == '.txt':
            protected.update(bytes.fromhex(s) for s in path.read_text().splitlines())
        elif path.suffix == '.jsonl':
            for row in map(json.loads,path.read_text(encoding='utf-8').splitlines()):
                values=[row[k] for k in ('text','corrected_text','source','target') if isinstance(row.get(k),str)]+row.get('corrections',[])
                for value in values:protected.update(exclusion_keys(value))
    prior = json.loads((PARENT_RUN / 'run.json').read_text(encoding='utf-8'))
    assert prior['completed'] and prior['selected']['step'] == 128
    frozen_reference = Path(prior['parent']) / 'adapter_model.safetensors'
    assert sha(frozen_reference) == prior['parent_adapter_sha256']
    baseline = json.loads(BASE_REPORT.read_text(encoding='utf-8'))
    incumbent = json.loads(INCUMBENT_REPORT.read_text(encoding='utf-8'))
    incumbent_sha = json.loads((INCUMBENT/'checkpoint.json').read_text(encoding='utf-8'))['adapter_sha256']
    assert sha(INCUMBENT/'adapter_model.safetensors') == incumbent_sha
    assert incumbent['sample_ids'] == baseline['sample_ids'] and incumbent['generation'] == baseline['generation']
    ids = baseline['sample_ids']
    assert hashlib.sha256('\n'.join(ids).encode()).hexdigest() == IDS_SHA
    rows = [json.loads(line) for line in TRAIN.read_text(encoding='utf-8').splitlines()]
    assert len(rows) == 135
    for row in rows:
        assert not any(exclusion_keys(row[k]) & protected for k in ('text','chosen','rejected'))
        assert row['chosen'] != row['rejected']
    ref_meta = json.loads((REPORT/'reference-manifest.json').read_text(encoding='utf-8'))
    assert ref_meta['completed'] and ref_meta['train_sha256'] == TRAIN_SHA
    assert ref_meta['reference_adapter_sha256'] == prior['parent_adapter_sha256']
    assert sha(REPORT/'reference-margins.json') == ref_meta['margins_sha256']
    reference = json.loads((REPORT/'reference-margins.json').read_text(encoding='utf-8'))
    assert len(reference) == len(rows) and all(math.isfinite(x) for x in reference)
    if args.output.exists() and not args.resume:
        raise FileExistsError(args.output)
    args.output.mkdir(parents=True, exist_ok=args.resume)

    import torch
    import numpy as np
    import torch.nn.functional as F
    from transformers import AutoTokenizer, AutoModelForCausalLM, BitsAndBytesConfig, set_seed, get_linear_schedule_with_warmup
    from peft import PeftModel, prepare_model_for_kbit_training
    set_seed(42)
    torch.set_num_threads(2)
    tok = AutoTokenizer.from_pretrained(SNAPSHOT, local_files_only=True)
    tok.pad_token = tok.eos_token
    encoded = []
    for row in rows:
        pre = prompt(tok, row['text'])
        item = {}
        for name in ('chosen', 'rejected'):
            target = tok(row[name], add_special_tokens=False)['input_ids'] + [tok.eos_token_id]
            if len(pre) + len(target) > 512:
                raise ValueError('Preference exceeds frozen context limit; no truncation')
            item[name] = (pre + target, len(pre))
        encoded.append(item)
    order = epoch_schedule(rows)
    accum = 4
    if args.smoke:
        longest = max(range(len(rows)), key=lambda i: sum(len(v[0]) for v in encoded[i].values()))
        order = [longest, next(i for i, row in enumerate(rows) if row['group'] == 'preserve')]
        accum = 1
    steps = math.ceil(len(order) / accum)
    evaluation_steps = [] if args.smoke else sorted({math.ceil(steps * fraction / 4) for fraction in (1, 2, 3, 4)})
    config = dict(kind='reviewed_data_resume_smoke' if args.smoke else 'reviewed_train_only_DPO_epoch_from_step128',
        parent=str(PARENT), parent_adapter_sha256=PARENT_SHA, train_sha256=TRAIN_SHA,
        frozen_reference_adapter_sha256=prior['parent_adapter_sha256'],
        reference_margins_sha256=sha(REPORT/'reference-margins.json'),
        reference_manifest_sha256=sha(REPORT/'reference-manifest.json'),
        reviewed_dataset_manifest_sha256=sha(DATA/'manifest.json'),
        incumbent_adapter_sha256=incumbent_sha,incumbent_report_sha256=sha(INCUMBENT_REPORT),
        base_report_sha256=sha(BASE_REPORT), dev_sha256=EXPECTED['dev'], sample_ids_sha256=IDS_SHA,
        script_sha256=sha(__file__), helper_sha256=sha(ROOT / 'train_qwen_gec.py'),
        sharded_equivalence_sha256=sha(SHARDED / 'equivalence.json'),
        unique_pairs=len(rows), groups=dict(Counter(row['group'] for row in rows)),
        weighted_presentations=len(order), epochs=1, steps=steps, gradient_accumulation=accum,
        sampling='one shuffled weighted pass: correction once, preserve three times, same weights as parent',
        schedule=order, seed=42, learning_rate=1e-6, beta=.1, chosen_nll_weight=.1,
        weight_decay=.01, warmup_steps=0 if args.smoke else 1,
        optimizer='AdamW; fresh state for this branch; later checkpoints include optimizer and RNG',
        dropout_policy='disabled as in parent DPO', evaluation_steps=evaluation_steps,
        generation=baseline['generation'], selection='Against the latest incumbent step 18: F0.5 strictly increases; precision, recall and no-edit accuracy do not decrease',
        test_used_for_selection=False, test_evaluated=False, deployment='none')
    identity = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    cfg = dict(config=config, config_sha256=identity, completed=False, evaluations=[], selected=None)
    checkpoint = None
    if args.resume:
        cfg = json.loads((args.output / 'run.json').read_text(encoding='utf-8'))
        assert cfg['config_sha256'] == identity, 'Resume configuration changed'
        if cfg['completed']:
            print(json.dumps(dict(stage='already_completed',selected=cfg['selected'])),flush=True)
            return
        candidates = [p for p in args.output.glob('checkpoint-*') if p.is_dir() and p.name[11:].isdigit()]
        if candidates:
            checkpoint = max(candidates, key=lambda p: int(p.name[11:]))
    write(args.output / 'run.json', cfg)
    quant = BitsAndBytesConfig(load_in_4bit=True,bnb_4bit_quant_type='nf4',bnb_4bit_use_double_quant=True,bnb_4bit_compute_dtype=torch.float32)
    base = AutoModelForCausalLM.from_pretrained(SHARDED, local_files_only=True, quantization_config=quant,
        device_map={'':'cuda:0'}, torch_dtype=torch.float32, attn_implementation='eager')
    base = prepare_model_for_kbit_training(base,use_gradient_checkpointing=True,gradient_checkpointing_kwargs={'use_reentrant':False})
    model = PeftModel.from_pretrained(base, checkpoint or PARENT, is_trainable=True)
    model.config.use_cache = False
    for module in model.modules():
        if isinstance(module, torch.nn.Dropout):
            module.p = 0
    parameters = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW(parameters, lr=config['learning_rate'], weight_decay=.01)
    scheduler = get_linear_schedule_with_warmup(optimizer,config['warmup_steps'],steps)
    start = 0

    def likelihood(item):
        tokens, prefix = item
        tokens = torch.tensor([tokens], device='cuda')
        logits = model(input_ids=tokens,attention_mask=torch.ones_like(tokens),use_cache=False).logits
        logp = F.log_softmax(logits[0,prefix-1:-1].float(),dim=-1)
        target = tokens[0,prefix:]
        return logp.gather(-1,target[:,None]).sum(), len(target)

    def save_checkpoint(step):
        # Rename only after all files are closed; an interrupted save is never resumed.
        dest = args.output / f'checkpoint-{step}'
        temp = args.output / f'checkpoint-{step}.incomplete-{time.time_ns()}'
        model.save_pretrained(temp)
        tok.save_pretrained(temp)
        state = dict(step=step,optimizer=optimizer.state_dict(),scheduler=scheduler.state_dict(),
                     torch_rng=torch.get_rng_state(),cuda_rng=torch.cuda.get_rng_state_all(),python_rng=random.getstate(),numpy_rng=np.random.get_state())
        torch.save(state,temp/'resume-state.pt')
        write(temp/'checkpoint.json',dict(step=step,config_sha256=identity,
            adapter_sha256=sha(temp/'adapter_model.safetensors'),resume_sha256=sha(temp/'resume-state.pt')))
        temp.rename(dest)
        cfg['global_steps'] = step
        write(args.output/'run.json',cfg)
        return dest

    if checkpoint:
        metadata = json.loads((checkpoint/'checkpoint.json').read_text(encoding='utf-8'))
        assert metadata['config_sha256'] == identity
        assert sha(checkpoint/'adapter_model.safetensors') == metadata['adapter_sha256']
        assert sha(checkpoint/'resume-state.pt') == metadata['resume_sha256']
        state = torch.load(checkpoint/'resume-state.pt',map_location='cpu',weights_only=False)
        start = state['step']
        assert start == metadata['step']
        optimizer.load_state_dict(state['optimizer'])
        scheduler.load_state_dict(state['scheduler'])
        torch.set_rng_state(state['torch_rng'])
        torch.cuda.set_rng_state_all(state['cuda_rng'])
        random.setstate(state['python_rng'])
        np.random.set_state(state['numpy_rng'])
        cfg['resumed_from'] = str(checkpoint)
        print(json.dumps(dict(stage='resumed',step=start,total_steps=steps)),flush=True)

    def evaluate_checkpoint(step):
        dest = args.output/f'evaluation-step-{step}'
        if (dest/'report.json').exists():
            report = json.loads((dest/'report.json').read_text(encoding='utf-8'))
            assert report['sample_ids'] == ids and report['generation'] == baseline['generation']
        else:
            if dest.exists():
                dest.rename(args.output/f'evaluation-step-{step}.interrupted-{time.time_ns()}')
            print(json.dumps(dict(stage='evaluation',step=step,examples=len(evalrows))),flush=True)
            try:
                report = evaluate(model,tok,evalrows,dest)
            finally:
                model.config.use_cache=False
                model.train()
        result = dict(step=step,metrics=report['metrics'],no_edit_accuracy=report['no_edit_accuracy'],
            sentence_accuracy=report['sentence_accuracy'],report=str(dest/'report.json'),
            checkpoint=str(args.output/f'checkpoint-{step}'))
        result['qualifies_vs_parent'] = qualifies(result,baseline)
        result['qualifies'] = qualifies(result,incumbent)
        cfg['evaluations'] = [r for r in cfg['evaluations'] if r['step'] != step] + [result]
        write(args.output/'run.json',cfg)
        write(args.output/'comparison.json',dict(baseline=dict(checkpoint=str(PARENT),metrics=baseline['metrics'],
            no_edit_accuracy=baseline['no_edit_accuracy']),checkpoints=cfg['evaluations'],completed=False,
            incumbent=dict(checkpoint=str(INCUMBENT),metrics=incumbent['metrics'],no_edit_accuracy=incumbent['no_edit_accuracy']),
            protocol='same fixed reused 256-example dev; not independent test',deployment='none'))
        print(json.dumps(dict(stage='evaluated',**result)),flush=True)

    dev = {r['id']:r for r in map(json.loads,DEV.read_text(encoding='utf-8').splitlines())}
    evalrows = [dev[i] for i in ids]
    # The prior run reproduced the parent baseline exactly on the same machine.
    # Reuse its sealed report after checking the adapter, helper, IDs and decoding hashes.
    previous_run=json.loads((ROOT/'artifacts/qwen-gec-dpo-extra-epoch-20261213-v1/run.json').read_text(encoding='utf-8'))
    verified=json.loads((ROOT/'artifacts/qwen-gec-dpo-extra-epoch-20261213-v1/parent-evaluation/report.json').read_text(encoding='utf-8'))
    assert previous_run['completed'] and previous_run['parent_baseline_verified']
    assert previous_run['config']['helper_sha256'] == sha(ROOT/'train_qwen_gec.py')
    assert verified['sample_ids']==ids and verified['generation']==baseline['generation']
    assert all(verified['metrics'][k]==baseline['metrics'][k] for k in ('tp','fp','fn'))
    cfg['parent_baseline_verified']=True
    cfg['baselines_reused_with_hash_verification']=True
    if not args.smoke and start in evaluation_steps:
        evaluate_checkpoint(start)
    model.train()
    if start == 0:
        from training_state import adapter_tensor_hash
        cfg['initial_adapter_tensor_sha256']=adapter_tensor_hash(model)
        assert cfg['initial_adapter_tensor_sha256']==previous_run['initial_adapter_tensor_sha256'], 'Initial adapter differs from the controlled parent'
    write(args.output/'run.json',cfg)
    training_started=time.monotonic()
    print(json.dumps(dict(stage='training',start_step=start,total_steps=steps,
        weighted_presentations=len(order),unique_pairs=len(rows),learning_rate=config['learning_rate'])),flush=True)
    for step in range(start,steps):
        optimizer.zero_grad(set_to_none=True)
        indices=order[step*accum:(step+1)*accum]
        total_loss=0.
        for idx in indices:
            chosen,n=likelihood(encoded[idx]['chosen'])
            rejected,_=likelihood(encoded[idx]['rejected'])
            gap=chosen-rejected-reference[idx]
            loss=-F.logsigmoid(.1*gap)+.1*(-chosen/n)
            if not torch.isfinite(loss): raise ValueError('Non-finite loss')
            total_loss+=loss.item()
            (loss/len(indices)).backward()
        norm=torch.nn.utils.clip_grad_norm_(parameters,1.)
        if not torch.isfinite(norm): raise ValueError('Non-finite gradient')
        optimizer.step();scheduler.step()
        print(json.dumps(dict(step=step+1,total_steps=steps,epoch=(step+1)/steps,
            loss=total_loss/len(indices),grad_norm=float(norm),learning_rate=scheduler.get_last_lr()[0],
            elapsed_seconds=time.monotonic()-training_started)),flush=True)
        # Save every optimizer step for recovery; evaluate at the four predeclared checkpoints.
        checkpoint=save_checkpoint(step+1)
        if args.stop_after == step+1:
            print(json.dumps(dict(stage='paused_for_resume_smoke',step=step+1)),flush=True)
            return
        if step+1 in evaluation_steps:
            evaluate_checkpoint(step+1)
    from safetensors.torch import load_file
    assert all(torch.isfinite(t).all() for t in load_file(str(checkpoint/'adapter_model.safetensors')).values())
    assert sha(PARENT/'adapter_model.safetensors') == PARENT_SHA
    assert sha(INCUMBENT/'adapter_model.safetensors') == incumbent_sha
    assert sha(TRAIN) == TRAIN_SHA and sha(DEV) == EXPECTED['dev']
    valid=[e for e in cfg['evaluations'] if qualifies(e,incumbent)]
    cfg.update(completed=True,global_steps=steps,selected=max(valid,key=lambda e:e['metrics']['f05']) if valid else None,
        decision='candidate_for_further_validation' if valid else 'retain_incumbent',
        parent_adapter_unchanged=True,peak_cuda_mib=torch.cuda.max_memory_allocated()/2**20)
    write(args.output/'run.json',cfg)
    write(args.output/'comparison.json',dict(completed=True,baseline=dict(checkpoint=str(PARENT),metrics=baseline['metrics'],
        no_edit_accuracy=baseline['no_edit_accuracy']),checkpoints=cfg['evaluations'],selected=cfg['selected'],
        incumbent=dict(checkpoint=str(INCUMBENT),metrics=incumbent['metrics'],no_edit_accuracy=incumbent['no_edit_accuracy']),
        decision=cfg['decision'],parent_adapter_unchanged=True,deployment='none',
        limitations=['Reused development set; selection is exploratory, not independent generalization evidence.',
                    'One epoch is one weighted pass: 101 correction presentations + 102 preserve presentations. Dataset size changes optimizer step count.',
                    'Training begins at DPO 128 to retain the controlled starting point; candidate selection must also beat the latest incumbent step 18.',
                    'DPO labels were reviewed by AI, not independent experts; sampling group names are not gold error-type annotations.',
                    'No changes to frozen datasets, parent adapters, benchmark decoding, or test-set selection.']))
    print(json.dumps(dict(stage='completed',decision=cfg['decision'],selected=cfg['selected'])),flush=True)


if __name__ == '__main__':
    main()
