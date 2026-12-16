"""Long-lived local adapters for the API. No database, uploads, or silent truncation."""
from __future__ import annotations

import json
import hashlib
import os
import re
import threading
import time
import logging
from pathlib import Path

from data import ROOT, LEVELS
from gec_safety import GUARD_VERSION, body_sentence_spans, correction_rejection_reason
from gec_postedit import add_rule_fixes, keep_safe_edits
from writing_explanations import TEMPLATE_VERSION, explain_accepted_change
from cefr_input import POLICY_VERSION, assess_input, assessment_message
from inference_lifecycle import check_request

LOGGER = logging.getLogger("uvicorn.error")

os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("DISABLE_SAFETENSORS_CONVERSION", "true")
os.environ.setdefault("HF_HUB_OFFLINE", "1")


class InputBudgetError(ValueError):
    pass


class IncompleteGenerationError(InputBudgetError):
    """Generation ran but did not produce a complete, nonempty correction."""


class EngineBusyError(RuntimeError):
    pass


class Adapter:
    def __init__(self, directory: Path, task: str, device: str, *, allow_experiment: bool = False):
        from training_state import validate_loadable_run
        self.manifest = validate_loadable_run(directory, task, allow_experiment=allow_experiment)
        import torch
        from peft import PeftModel
        from transformers import AutoTokenizer
        from modeling import load_base
        self.run_name = directory.name
        with (directory / "best" / "adapter_model.safetensors").open("rb") as stream:
            self.adapter_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        self.device = device
        self.dtype = torch.bfloat16 if device == "cuda" and torch.cuda.is_bf16_supported(including_emulation=False) else torch.float32
        self.tokenizer = AutoTokenizer.from_pretrained(directory / "best", use_fast=False)
        base = load_base(self.manifest["model_id"], task, self.dtype,
                         revision=self.manifest.get("base_revision"), device=device if device == "cuda" else None)
        # An explicit map keeps PEFT from trying to offload adapters from CUDA.
        adapter_options = {"device_map": {"": device}} if device == "cuda" else {}
        self.model = PeftModel.from_pretrained(base, directory / "best", **adapter_options)
        self.model.to(device).eval()
        self.model.config.use_cache = True

    def inputs(self, text, prompt=None):
        if self.manifest.get("cefr_input_mode", "essay") == "prompt-essay":
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("This experimental CEFR adapter requires its prompt text")
            inputs = self.tokenizer(prompt, text, return_tensors="pt", truncation=False)
        else:
            inputs = self.tokenizer(text, return_tensors="pt", truncation=False)
        if inputs["input_ids"].shape[1] > self.manifest["max_input_length"]:
            raise InputBudgetError("Bài viết vượt giới hạn của mô hình. Hãy chia thành các bài ngắn hơn.")
        return inputs.to(self.device)

    def classify(self, text, prompt=None):
        import torch
        inputs = self.inputs(text, prompt)
        with torch.inference_mode(), torch.autocast(self.device, dtype=torch.bfloat16,
                                                   enabled=self.dtype == torch.bfloat16):
            probabilities = self.model(**inputs).logits[0].float().softmax(-1).cpu().tolist()
        return LEVELS[max(range(len(LEVELS)), key=probabilities.__getitem__)]

    def correct(self, text):
        import torch
        inputs = self.inputs(text)
        with torch.inference_mode(), torch.autocast(self.device, dtype=torch.bfloat16,
                                                   enabled=self.dtype == torch.bfloat16):
            ids = self.model.generate(**inputs, do_sample=False,
                                      max_new_tokens=self.manifest["max_target_length"])
        if self.tokenizer.eos_token_id not in ids[0].tolist():
            raise IncompleteGenerationError("Mô hình chưa tạo xong bản sửa trong giới hạn cho phép.")
        return self.tokenizer.decode(ids[0], skip_special_tokens=True).strip()


class WritingEngine:
    supports_cancellation = True
    edit_guard = None
    guard_version = GUARD_VERSION

    def __init__(self, cefr_run: Path, gec_run: Path | None = None, device: str = "auto", *, gec_factory=None,
                 cefr_factory=None, edit_guard=None, guard_version=GUARD_VERSION):
        import torch
        import spacy
        if device == "auto":
            device = "cuda" if torch.cuda.is_available() else "cpu"
        if device not in ("cpu", "cuda"):
            raise ValueError("WRITING_DEVICE must be auto, cpu, or cuda")
        qwen = bool(gec_factory is None and gec_run and (gec_run / "adapter_config.json").is_file())
        self.gpu_lease = None
        if qwen:
            from qwen_gec import QwenGecAdapter, WritingGpuLease
            self.gpu_lease = WritingGpuLease() if device == "cuda" else None
        try:
            self.cefr = cefr_factory() if cefr_factory else Adapter(cefr_run, "cefr", device)
            if gec_factory:
                self.gec = gec_factory()
            elif qwen:
                self.gec = QwenGecAdapter(gec_run, device)
            else:
                self.gec = Adapter(gec_run, "gec", device) if gec_run else None
            self.nlp = spacy.blank("en")
            self.nlp.add_pipe("sentencizer")
            from tense_checks import PastTenseChecker
            self.tense_checker = (PastTenseChecker(spacy.load("en_core_web_sm", exclude=["ner"]))
                                  if self.gec is not None and getattr(self.gec, "enable_tense_rules", gec_factory is None)
                                  else None)
        except Exception:
            self.close()
            raise
        self.edit_guard = edit_guard
        self.guard_version = guard_version
        self.lock = threading.Lock()

    def processing_limits(self):
        return {"cefrLimit": self.cefr.manifest["max_input_length"],
                "gecInputLimit": self.gec.manifest["max_input_length"] if self.gec else None,
                "gecSentenceLimit": getattr(self.gec, "sentence_limit", 20), "correctionsEnabled": self.gec is not None}

    def close(self):
        lease = getattr(self, "gpu_lease", None)
        if lease:
            lease.close()
            self.gpu_lease = None

    def preflight(self, text: str, corrections: bool = False):
        """Tokenize only: do not generate, classify, acquire GPU tensors, or save text."""
        limits = self.processing_limits()
        cefr_tokens = len(self.cefr.tokenizer(text, truncation=False)["input_ids"])
        sentences = []
        if corrections and self.gec is not None:
            for index, (start, end) in enumerate(body_sentence_spans(text, self.nlp)):
                original = text[start:end].strip()
                count_tokens = getattr(self.gec, "count_tokens", None) or getattr(self.gec, "input_token_count", None)
                tokens = count_tokens(original) if count_tokens else len(self.gec.tokenizer(original, truncation=False)["input_ids"])
                status = ("sentenceLimit" if index >= limits["gecSentenceLimit"] else
                          "inputOverBudget" if tokens > limits["gecInputLimit"] else "ready")
                sentences.append({"index": index, "start": utf16_offset(text, start),
                                  "end": utf16_offset(text, end), "tokens": tokens, "status": status})
        return {**limits, "cefrTokens": cefr_tokens,
                "canAnalyze": cefr_tokens <= limits["cefrLimit"], "sentences": sentences,
                "inputAssessment": assess_input(text)}

    def analyze(self, text: str, corrections: bool = False, *, cancelled=None, deadline=None, guide=None):
        check_request(cancelled, deadline)
        assessment=assess_input(text)
        if assessment['status']=='insufficient':
            raise InputBudgetError(assessment_message(assessment))
        if not self.lock.acquire(blocking=False):
            raise EngineBusyError("AI đang xử lý bài khác. Vui lòng thử lại sau.")
        try:
            started = time.monotonic()
            level = self.cefr.classify(text)  # Always score the learner's original text.
            check_request(cancelled, deadline)
            LOGGER.info("Writing CEFR completed: seconds=%.2f corrections=%s", time.monotonic() - started, corrections)
            warnings = ["CEFR là ước lượng thử nghiệm; A1 và C2 chưa được nhận diện đáng tin cậy.",
                        "CEFR không xét độ bám đề và không phải điểm IELTS hoặc điểm 0–10."]
            warnings.extend(assessment['warnings'])
            errors = []
            corrected = None
            coverage = None
            if corrections and self.gec is None:
                warnings.append("Phần sửa ngữ pháp chưa được bật. Bài viết vẫn được chấm CEFR.")
            elif corrections:
                warnings.append("Bản sửa là gợi ý thử nghiệm. Hãy kiểm tra lại ý nghĩa trước khi sử dụng.")
                pieces, cursor = [], 0
                spans = list(body_sentence_spans(text, self.nlp))
                correct_batch = getattr(self.gec, "correct_batch", None)
                coverage = {"totalBodySentences": len(spans), "changed": 0, "unchanged": 0,
                            "rejected": 0, "inputOverBudget": 0, "incomplete": 0, "sentenceLimit": 0}
                sentence_limit = getattr(self.gec, "sentence_limit", 20)
                batch = correct_batch([text[start:end].strip() for start, end in spans[:sentence_limit]]) if correct_batch else None
                check_request(cancelled, deadline)
                if sentence_limit != 20:
                    coverage["sentenceProcessingLimit"] = sentence_limit
                for index, (start, end) in enumerate(spans):
                    check_request(cancelled, deadline)
                    original = text[start:end]
                    pieces.append(text[cursor:start])
                    if index >= sentence_limit:
                        coverage["sentenceLimit"] += 1
                        pieces.append(original)
                        warnings.append(f"Có câu ngoài giới hạn {sentence_limit} câu chưa được xử lý; câu gốc được giữ nguyên.")
                        cursor = end
                        continue
                    sentence_started = time.monotonic()
                    try:
                        # Train pairs contain raw English; keep punctuation and contractions attached.
                        if batch is not None:
                            proposed, status = batch[index]
                            if status == "over_budget":
                                raise InputBudgetError("GEC input exceeds token limit")
                            if status != "ok":
                                raise IncompleteGenerationError("GEC did not return a complete sentence")
                        elif getattr(self.gec, "supports_cancellation", False):
                            proposed = self.gec.correct(original.strip(), cancelled=cancelled, deadline=deadline)
                        else:
                            proposed = self.gec.correct(original.strip())
                        check_request(cancelled, deadline)
                        core = proposed.strip()
                        # spaCy keeps leading paragraph whitespace inside sentence spans.
                        core = re.sub(
                            r"\b(do|does|did|is|are|was|were|has|have|had|ca|could|wo|would|should|must|need|dare|sha|ai|might|may)\s*n\s*(['’])\s*t\b",
                            r"\1n\2t", core, flags=re.IGNORECASE)
                        if not core:
                            raise IncompleteGenerationError("Mô hình trả về bản sửa rỗng.")
                        previous = None
                        if index:
                            previous_start, previous_end = spans[index - 1]
                            if not re.search(r"\r?\n\s*\r?\n", text[previous_end:start]):
                                previous = text[previous_start:previous_end].strip()
                        checker = getattr(self, "tense_checker", None)
                        tense_finding = checker.check(original.strip(), previous) if checker else None
                        if tense_finding:
                            core = tense_finding.merge(core)
                        # Spacing-only output is formatting, not a grammar correction.
                        # Preserve the learner's exact whitespace and count the sentence
                        # as unchanged. Keep word-boundary and punctuation corrections.
                        if " ".join(original.split()) == " ".join(core.split()):
                            core = original.strip()
                        # Whole-sentence corruption (layout, numbers, negation, lost segments) is
                        # rejected as before; single risky edits are dropped and the rest kept.
                        reason = correction_rejection_reason(original.strip(), core)
                        if reason in (None, "nonword"):
                            core, dropped = (self.edit_guard or keep_safe_edits)(original.strip(), core)
                            core = add_rule_fixes(core)
                            if dropped:
                                warnings.append("Một số gợi ý sửa rủi ro (từ không tồn tại, xóa “the”, xóa nội dung…) đã được bỏ; các gợi ý khác trong câu vẫn được giữ.")
                        if correction_rejection_reason(original.strip(), core):
                            coverage["rejected"] += 1
                            pieces.append(original)
                            warnings.append("Có gợi ý sửa bị chặn vì thay đổi nội dung hoặc cấu trúc đáng ngờ; câu gốc được giữ nguyên. Đây không phải kiểm chứng đầy đủ về ý nghĩa.")
                            cursor = end
                            continue
                        leading = original[:len(original) - len(original.lstrip())]
                        trailing = original[len(original.rstrip()):]
                        replacement = leading + core + trailing
                        if original.strip() == core:
                            replacement = original
                        if replacement != original:
                            coverage["changed"] += 1
                            explanations = explain_accepted_change(original, replacement)
                            if tense_finding:
                                explanations = tense_finding.explain(explanations)
                            errors.append({"original": original, "suggestion": replacement,
                                           "explanations": explanations,
                                           "sourceStart": utf16_offset(text, start),
                                           "sourceEnd": utf16_offset(text, end)})
                        else:
                            coverage["unchanged"] += 1
                        pieces.append(replacement)
                    except IncompleteGenerationError:
                        coverage["incomplete"] += 1
                        pieces.append(original)
                        warnings.append("Có câu chưa sinh bản sửa hoàn tất; câu gốc được giữ nguyên.")
                    except InputBudgetError:
                        coverage["inputOverBudget"] += 1
                        pieces.append(original)
                        warnings.append("Có câu vượt ngân sách token đầu vào; câu gốc được giữ nguyên.")
                    finally:
                        elapsed = time.monotonic() - sentence_started
                        if index == 0 or (index + 1) % 5 == 0 or index + 1 == len(spans) or elapsed >= 10:
                            LOGGER.info("Writing GEC progress: sentence=%d/%d seconds=%.2f total_seconds=%.2f",
                                        index + 1, len(spans), elapsed, time.monotonic() - started)
                    cursor = end
                pieces.append(text[cursor:])
                corrected = "".join(pieces)
                if not errors:
                    warnings.append("Chưa có gợi ý thay đổi không có nghĩa là bài viết không còn lỗi.")
            check_request(cancelled, deadline)
            LOGGER.info("Writing analysis completed: seconds=%.2f suggestions=%d", time.monotonic() - started, len(errors))
            analysis = {"cefr": level, "correctedText": corrected, "errors": errors,
                    "gecCoverage": coverage,
                    "warnings": list(dict.fromkeys(warnings)),
                    "provenance": {"cefrRun": getattr(self.cefr, "run_name", None),
                        "cefrAdapterSha256": getattr(self.cefr, "adapter_sha256", None),
                        "gecRun": getattr(self.gec, "run_name", None),
                        "gecAdapterSha256": getattr(self.gec, "adapter_sha256", None),
                        "provider": "local",
                        **({"gecModelSha256": self.gec.model_sha256} if getattr(self.gec, "model_sha256", None) else {}),
                        "explanationVersion": TEMPLATE_VERSION,
                        "guardVersion": self.guard_version if coverage is not None else None,
                        "inputPolicyVersion": POLICY_VERSION}}
            # Keep the model lock until the optional second pass has finished.
            return guide(analysis) if guide is not None else analysis
        finally:
            self.lock.release()


def utf16_offset(text: str, position: int) -> int:
    """Browser/.NET offsets; astral characters occupy two UTF-16 code units."""
    return len(text[:position].encode("utf-16-le", errors="surrogatepass")) // 2
