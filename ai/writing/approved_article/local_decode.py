"""Run the approved Qwen v8 decoder with the vocabulary from its pinned GGUF."""

import asyncio
from contextlib import contextmanager, suppress
import ctypes
import json
import logging
from pathlib import Path
import weakref

import httpx

from data import ROOT
from local_feedback import CONTEXT_TOKENS, FeedbackCancelled, FeedbackUnavailable, LlamaRuntime
from writing_candidate import VerifiedChecklistFeedback
from writing_candidate_models import digest


class LocalTokenizer:
    def __init__(self, bridge_path, manifest):
        bridge = ctypes.CDLL(str(bridge_path))
        bridge.writing_open_vocabulary.argtypes = [ctypes.c_wchar_p, ctypes.c_char_p]
        bridge.writing_open_vocabulary.restype = ctypes.c_void_p
        bridge.writing_tokenize.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int32,
                                           ctypes.POINTER(ctypes.c_int32), ctypes.c_int32]
        bridge.writing_tokenize.restype = ctypes.c_int32
        bridge.writing_close_vocabulary.argtypes = [ctypes.c_void_p]
        bridge.writing_close_vocabulary.restype = None
        self.bridge = bridge
        library = Path(manifest["runtimePath"]).with_name("llama.dll")
        self.model = bridge.writing_open_vocabulary(str(library), manifest["modelPath"].encode("utf-8"))
        if not self.model:
            raise ValueError("Could not load the approved Qwen vocabulary")
        weakref.finalize(self, bridge.writing_close_vocabulary, self.model)

    def encode(self, prompt, capacity):
        utf8 = prompt.encode("utf-8")
        tokens = (ctypes.c_int32 * capacity)()
        size = self.bridge.writing_tokenize(self.model, utf8, len(utf8), tokens, capacity)
        if not 0 < size <= capacity:
            raise FeedbackUnavailable("context_budget")
        return tokens[:size]


class LocalDecodeRuntime(LlamaRuntime):
    prefix = "<|im_start|>system\n"
    separator = "<|im_end|>\n<|im_start|>user\n"
    suffix = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"

    def __init__(self, original, bridge):
        super().__init__(original.manifest, gpu_device=original.gpu_device,
                         output_tokens=original.output_tokens, retain_on_cancel=original.retain_on_cancel)
        self.tokenizer = LocalTokenizer(bridge, self.manifest)
        self.verified_worker = None
        self.runner = self.client = None

    def ensure_started(self, deadline):
        super().ensure_started(deadline)
        worker = self._worker_url()
        if worker == self.verified_worker:
            return
        system, user = "QwenV8SystemPlaceholder17", "QwenV8UserPlaceholder23"
        try:
            response = httpx.post(worker + "/apply-template", trust_env=False, timeout=self._remaining(deadline),
                json={"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                      "chat_template_kwargs": {"enable_thinking": False}, "add_generation_prompt": True})
            response.raise_for_status()
            if response.json().get("prompt") != self.prefix + system + self.separator + user + self.suffix:
                raise FeedbackUnavailable("pinned_template_mismatch")
        except BaseException:
            self.close()
            raise
        self.verified_worker = worker
        logging.getLogger("uvicorn.error").info("Approved Qwen v8 local tokenizer is ready")

    @contextmanager
    def session(self):
        with asyncio.Runner() as runner:
            self.runner = runner
            self.client = httpx.AsyncClient(trust_env=False)
            try:
                yield
            finally:
                try:
                    runner.run(self.client.aclose())
                finally:
                    self.runner = self.client = None

    async def complete(self, worker, body, deadline, cancellation):
        request = asyncio.create_task(self.client.post(worker + "/completion", json=body,
                                                       timeout=self._remaining(deadline)))
        try:
            while not request.done():
                if cancellation is not None and cancellation.is_set():
                    raise FeedbackCancelled("cancelled")
                await asyncio.wait({request}, timeout=.05)
            response = request.result()
            response.raise_for_status()
            return response.json()
        finally:
            if not request.done():
                request.cancel()
                with suppress(asyncio.CancelledError):
                    await request

    def generate(self, messages, deadline, *, schema):
        cancellation = self.cancellation
        if cancellation is not None and cancellation.is_set():
            raise FeedbackCancelled("cancelled")
        if ([message["role"] for message in messages] != ["system", "user"]
                or any(message["content"].strip() != message["content"] for message in messages)):
            return super().generate(messages, deadline, schema=schema)
        self.ensure_started(deadline)
        worker = self._worker_url()
        prompt = self.prefix + messages[0]["content"] + self.separator + messages[1]["content"] + self.suffix
        tokens = self.tokenizer.encode(prompt, CONTEXT_TOKENS - self.output_tokens)
        body = {"prompt": tokens, "n_predict": self.output_tokens, "temperature": 0, "stream": False,
                "seed": 20261027, "json_schema": schema, "samplers": ["top_k", "temperature"], "top_k": 1}
        try:
            result = self.runner.run(self.complete(worker, body, deadline, cancellation))
        except FeedbackCancelled:
            with httpx.Client(trust_env=False) as client:
                self._slot_released(client, worker, deadline)
            raise
        self._remaining(deadline)
        content = result.get("content")
        if (result.get("stop_type") not in {"eos", "word"} or result.get("truncated")
                or not isinstance(content, str) or len(content) > 12000):
            raise FeedbackUnavailable("incomplete_generation")
        return json.loads(content)


class LocalDecodeFeedback(VerifiedChecklistFeedback):
    def feedback_content(self, text, topic, errors, requirements, deadline):
        with self.runtime.session():
            return super().feedback_content(text, topic, errors, requirements, deadline)


def install(engine, feedback, bundle, pin):
    from approved_article.length_batch import make_parent_batch
    import torch

    bridge = bundle / "qwen-tokenizer-bridge.dll"
    batch = ROOT / "approved_article/length_batch.py"
    if digest(bridge) != pin.get("bridgeSha256") or digest(batch) != pin.get("lengthBatchSha256"):
        raise ValueError("Approved Writing tokenizer or length batching assets mismatch")
    torch.set_num_threads(6)
    engine.gec.parent_batch = make_parent_batch(engine.gec, bundle)
    return LocalDecodeFeedback(LocalDecodeRuntime(feedback.runtime, bridge), configured=True)
