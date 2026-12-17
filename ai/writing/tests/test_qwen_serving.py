import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from inference import InputBudgetError,IncompleteGenerationError,WritingEngine
from qwen_gec import QwenGecAdapter,WritingGpuLease,SYSTEM,validate_qwen_adapter
from inference_lifecycle import InferenceCancelledError,InferenceTimeoutError


class QwenServingTests(unittest.TestCase):
    def adapter(self,tail,decoded='She goes home.'):
        import torch
        a=QwenGecAdapter.__new__(QwenGecAdapter)
        a.device='cpu';a.manifest=dict(max_input_length=2048,max_target_length=384)
        a.token_ids=lambda text:[17,1,23] # EOS in prompt must not count as completed output.
        a.tokenizer=SimpleNamespace(eos_token_id=1,pad_token_id=1,decode=lambda ids,**kw:decoded)
        a.calls=[]
        def generate(**kwargs):
            a.calls.append(kwargs)
            return torch.tensor([[17,1,23]+tail])
        a.model=SimpleNamespace(generate=generate)
        return a

    def test_only_generated_completion_is_decoded_and_generation_is_greedy(self):
        a=self.adapter([7,1])
        decoded=[]
        a.tokenizer.decode=lambda ids,**kw:(decoded.append(ids) or 'She goes home.')
        self.assertEqual(a.correct('She go home.'),'She goes home.')
        self.assertEqual(decoded,[[7,1]])
        self.assertFalse(a.calls[0]['do_sample'])
        self.assertEqual(a.calls[0]['num_beams'],1)
        self.assertEqual(a.calls[0]['max_new_tokens'],384)

    def test_incomplete_empty_and_over_budget_outputs_do_not_become_corrections(self):
        with self.assertRaises(IncompleteGenerationError):self.adapter([7,8]).correct('She go home.')
        with self.assertRaises(IncompleteGenerationError):self.adapter([1],decoded='').correct('She go home.')
        a=self.adapter([7,1]);a.token_ids=lambda text:list(range(2049))
        with self.assertRaises(InputBudgetError):a.correct('Long text')
        self.assertFalse(a.calls)

    def test_unselected_and_tampered_checkpoints_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'unknown/checkpoint-1';p.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError,'explicit serving'):validate_qwen_adapter(p)
            p=Path(tmp)/'qwen-gec-dpo-extra-epoch-20261213-v1/checkpoint-18';p.mkdir(parents=True)
            (p/'adapter_model.safetensors').write_bytes(b'corrupt')
            with self.assertRaisesRegex(ValueError,'checksum'):validate_qwen_adapter(p)

    def test_cancellation_stops_generation_without_returning_partial_corrections(self):
        import threading,torch
        cancelled=threading.Event()
        adapter=self.adapter([7,8])
        def generate(**kwargs):
            stopping=kwargs['stopping_criteria'][0]
            self.assertFalse(stopping(None,None))
            cancelled.set()
            self.assertTrue(stopping(None,None))
            return torch.tensor([[17,1,23,7,8]])
        adapter.model.generate=generate
        with self.assertRaises(InferenceCancelledError):adapter.correct('She go home.',cancelled=cancelled)

    def test_expired_deadline_does_not_start_generation(self):
        import time
        adapter=self.adapter([7,1])
        with self.assertRaises(InferenceTimeoutError):adapter.correct('She go home.',deadline=time.monotonic()-1)
        self.assertFalse(adapter.calls)

    def test_gpu_lease_is_exclusive_and_releases(self):
        with tempfile.TemporaryDirectory() as tmp,patch('qwen_gec.ROOT',Path(tmp)):
            first=WritingGpuLease()
            try:
                with self.assertRaises(RuntimeError):WritingGpuLease()
            finally:first.close()
            second=WritingGpuLease();second.close()

    def test_training_prompt_and_serving_prompt_match(self):
        from train_qwen_gec import SYSTEM as trained
        self.assertEqual(SYSTEM,trained)

    def test_preflight_counts_chat_prefix_and_new_sentence_cap_is_truthful(self):
        import spacy,threading
        e=WritingEngine.__new__(WritingEngine)
        e.cefr=SimpleNamespace(manifest=dict(max_input_length=512),tokenizer=lambda t,**kw:dict(input_ids=[1,2]),classify=lambda t:'B1')
        e.gec=SimpleNamespace(manifest=dict(max_input_length=2048),sentence_limit=60,
            input_token_count=lambda t:99,correct=lambda t:t)
        e.nlp=spacy.blank('en');e.nlp.add_pipe('sentencizer');e.lock=threading.Lock()
        text='I read books. '*22
        result=e.preflight(text,True)
        self.assertEqual(result['gecSentenceLimit'],60)
        self.assertTrue(all(r['tokens']==99 and r['status']=='ready' for r in result['sentences']))
        with patch('inference.assess_input',return_value=dict(status='eligible',warnings=[])):
            analysis=e.analyze(text,True)
        self.assertEqual(analysis['gecCoverage']['unchanged'],22)
        self.assertEqual(analysis['gecCoverage']['sentenceLimit'],0)
        self.assertEqual(analysis['gecCoverage']['sentenceProcessingLimit'],60)


if __name__=='__main__':unittest.main()
