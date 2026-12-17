"""Run with uvicorn serve:app --app-dir ai/writing --host 127.0.0.1 --port 8000 --workers 1."""
from contextlib import asynccontextmanager
import asyncio
import gc
import json
import logging
import os
from pathlib import Path
import threading
import time
from typing import Annotated

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from data import ROOT
from inference import WritingEngine, InputBudgetError, EngineBusyError
from inference_lifecycle import InferenceCancelledError, InferenceTimeoutError
from local_feedback import FeedbackEngine, FeedbackBusyError

ANALYSIS_TIMEOUT_SECONDS = 240


class WritingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=12000)
    corrections: bool = False

    @field_validator("text")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Bài viết không được để trống.")
        return value


class AnalysisRequest(WritingRequest):
    guided: bool = False


class RelevanceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=12000)
    prompt: str = Field(min_length=1, max_length=8000)


class LazyRelevance:
    """Loads the local MiniLM scorer on first use; disabled when weights or thresholds are missing."""

    def __init__(self):
        from relevance import THRESHOLDS_PATH
        self.available = os.getenv("WRITING_RELEVANCE", "1") != "0" and THRESHOLDS_PATH.exists()
        self._scorer, self._lock = None, threading.Lock()

    def score(self, text: str, prompt: str):
        with self._lock:
            if self._scorer is None:
                from relevance import RelevanceScorer, SentenceEmbedder, load_thresholds
                self._scorer = RelevanceScorer(SentenceEmbedder("cpu"), load_thresholds())
            return self._scorer.score(text, prompt)


class AcceptedExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    category: str = Field(min_length=1, max_length=100)
    original: str = Field(max_length=12000)
    suggestion: str = Field(max_length=24000)
    message: str = Field(min_length=1, max_length=1000)
    templateVersion: str = Field(min_length=1, max_length=100)


class AcceptedSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    original: str = Field(min_length=1, max_length=12000)
    suggestion: str = Field(max_length=24000)
    explanations: list[AcceptedExplanation] | None = Field(default=None, max_length=40)


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=12000)
    topic: str | None = Field(default=None, max_length=8000)
    errors: list[AcceptedSuggestion] = Field(default_factory=list, max_length=200)
    requirements: list[Annotated[str, Field(min_length=1, max_length=1000)]] | None = Field(default=None, max_length=12)

    @field_validator("text")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Bài viết không được để trống.")
        return value


def configure_request_reuse(engine, pin):
    from writing_candidate_models import digest

    source = ROOT / "approved_article/request_reuse.py"
    version = "request-reuse-v1"
    if pin.get("version") != version or digest(source) != pin.get("sourceSha256"):
        raise ValueError("Approved Writing request reuse source mismatch")
    from approved_article.request_reuse import install

    install(engine)
    engine.gec.run_name += "+" + version
    engine.guard_version += "+" + version


async def load_approved_profile(approved, cefr):
    from writing_approved import load_profile

    try:
        return load_profile(approved, cefr)
    except OSError as error:
        # safetensors can expose Windows' commit limit only in the Rust error text.
        if getattr(error, "winerror", None) != 1455 and "(os error 1455)" not in str(error).lower():
            raise
    # Drop the traceback and partially loaded models before waiting for page file growth.
    logging.getLogger("uvicorn.error").warning("Writing hit Windows memory limit 1455. Retrying once in 5s.")
    gc.collect()
    await asyncio.sleep(5)
    return load_profile(approved, cefr)


def create_app(engine_factory=None, feedback_factory=None, relevance_factory=None):
    @asynccontextmanager
    async def lifespan(app):
        feedback = None
        approved = None
        try:
            if engine_factory:
                app.state.engine = engine_factory()
            else:
                cefr = Path(os.getenv("WRITING_CEFR_RUN", str(ROOT / "artifacts/cefr-my-first-run")))
                gec = os.getenv("WRITING_GEC_RUN")
                if gec is None:
                    defaults = json.loads((ROOT / "model-defaults.json").read_text(encoding="utf-8"))
                    if feedback_factory is None and cefr.resolve() == (ROOT / "artifacts/cefr-my-first-run").resolve():
                        approved = defaults.get("approvedProfile")
                    gec = defaults["gecRun"]
                if approved:
                    app.state.engine, feedback = await load_approved_profile(approved, cefr)
                    pin = approved.get("latencyOptimization")
                    if pin is not None:
                        from writing_candidate_models import digest

                        if (pin.get("version") != "local-qwen-v8-v1"
                                or digest(ROOT / "approved_article/local_decode.py") != pin.get("sourceSha256")):
                            raise ValueError("Approved Writing local decoder source mismatch")
                        from approved_article.local_decode import install

                        # Length batching captures the original model before proposal reuse wraps it.
                        feedback = install(app.state.engine, feedback, ROOT / approved["bundle"], pin)
                    if "requestReuse" in approved:
                        configure_request_reuse(app.state.engine, approved["requestReuse"])
                    if pin is not None:
                        app.state.engine.gec.run_name += "+len-v1"
                else:
                    app.state.engine = WritingEngine(cefr, ROOT / gec if gec.strip() else None,
                                                     os.getenv("WRITING_DEVICE", "auto"))
            if feedback is None:
                feedback = feedback_factory() if feedback_factory else FeedbackEngine.from_env()
            app.state.feedback_engine = feedback
            app.state.guide = None
            if approved:
                try:
                    from guided_runtime import GuidedSelector
                    app.state.guide = GuidedSelector(app.state.engine, ROOT / approved["bundle"])
                except Exception as error:
                    # Missing optional assets must not prevent local assessment.
                    logging.getLogger(__name__).warning("Practice unavailable (%s)", type(error).__name__)
            if approved:
                feedback.warmup(timeout=max(1, int(os.getenv("WRITING_FEEDBACK_WARMUP_SECONDS", "120"))))
            if relevance_factory:
                app.state.relevance = relevance_factory()
            else:
                lazy = LazyRelevance()
                app.state.relevance = lazy if lazy.available else None
            yield
        finally:
            if feedback is not None:
                feedback.close()
            close = getattr(getattr(app.state, "engine", None), "close", None)
            if close:
                close()
            app.state.engine = None

    app = FastAPI(title="Local Writing AI", lifespan=lifespan)

    @app.get("/health")
    def health(request: Request):
        engine = request.app.state.engine
        from writing_explanations import errant_available
        return {"status": "ready", "correctionsEnabled": engine.gec is not None,
                "explanations": "v2-errant" if errant_available() else "v1-only (install requirements-service.txt)",
                "relevanceEnabled": request.app.state.relevance is not None,
                "cefrRun": getattr(getattr(engine, "cefr", None), "run_name", None),
                "gecRun": getattr(engine.gec, "run_name", None),
                **request.app.state.feedback_engine.health()}

    @app.get("/internal/writing/capabilities")
    def capabilities(request: Request):
        engine = request.app.state.engine
        feedback_engine = request.app.state.feedback_engine
        feedback = feedback_engine.health()
        enabled = bool(feedback.get("feedbackEnabled"))
        minimum, maximum = getattr(feedback_engine, "word_limits", FeedbackEngine.word_limits)
        feedback_bounds = {"feedbackMinWords": minimum, "feedbackMaxWords": maximum} if (
            enabled and (minimum, maximum) != FeedbackEngine.word_limits) else {}
        return {"status": "ready", "busy": engine.lock.locked(), **engine.processing_limits(), "feedbackEnabled": enabled,
                **feedback_bounds,
                **({"practiceEnabled": True} if request.app.state.guide is not None else {}),
                "relevanceEnabled": request.app.state.relevance is not None,
                "feedbackStatus": "enabled" if enabled else
                    "unavailable" if feedback.get("feedbackStatus") == "configuration_error" else "disabled"}

    @app.post("/internal/writing/preflight")
    def preflight(body: WritingRequest, request: Request):
        try:
            return request.app.state.engine.preflight(body.text, body.corrections)
        except Exception as error:
            logging.getLogger(__name__).error("Writing preflight failed: %s", type(error).__name__)
            raise HTTPException(status_code=503, detail="Chưa kiểm tra được giới hạn bài viết. Hãy thử lại sau.") from error

    @app.post("/internal/writing/feedback")
    async def feedback(body: FeedbackRequest, request: Request):
        engine = request.app.state.feedback_engine
        cancelled = threading.Event()
        inputs = (body.text, body.topic, [item.model_dump() for item in body.errors], cancelled)
        kwargs = {"requirements": body.requirements} if body.requirements is not None else {}
        task = asyncio.create_task(asyncio.to_thread(engine.analyze, *inputs, **kwargs))
        try:
            while not task.done():
                if await request.is_disconnected():
                    engine.cancel(cancelled)
                    # The worker owns process teardown and lock release. Its
                    # errors are intentionally not echoed into the response.
                    await asyncio.shield(task)
                    raise HTTPException(status_code=499, detail="Đã dừng yêu cầu nhận xét.")
                await asyncio.wait({task}, timeout=0.05)
            return await task
        except FeedbackBusyError as error:
            raise HTTPException(status_code=429, detail=str(error)) from error
        except asyncio.CancelledError:
            engine.cancel(cancelled)
            task.add_done_callback(lambda completed: completed.exception() if not completed.cancelled() else None)
            raise

    @app.post("/internal/writing/relevance")
    def relevance(body: RelevanceRequest, request: Request):
        scorer = request.app.state.relevance
        if scorer is None:
            raise HTTPException(status_code=503, detail="Chấm độ bám đề chưa được bật.")
        try:
            return scorer.score(body.text, body.prompt)
        except Exception as error:
            logging.getLogger(__name__).error("Relevance scoring failed: %s", type(error).__name__)
            raise HTTPException(status_code=503, detail="Chưa chấm được độ bám đề. Bài viết vẫn được lưu.") from error

    @app.post("/internal/writing/analyze")
    async def analyze(body: AnalysisRequest, request: Request):
        if body.guided and not body.corrections:
            raise HTTPException(status_code=422, detail="Luyện viết cần bật kiểm tra ngữ pháp.")
        if body.guided and request.app.state.guide is None:
            raise HTTPException(status_code=503, detail="Chế độ luyện viết chưa sẵn sàng.")
        engine = request.app.state.engine
        cancelled = threading.Event()
        options = dict(cancelled=cancelled, deadline=time.monotonic() + ANALYSIS_TIMEOUT_SECONDS) if getattr(engine, "supports_cancellation", False) else {}
        if body.guided:
            options["guide"] = request.app.state.guide
        task = asyncio.create_task(asyncio.to_thread(engine.analyze, body.text, body.corrections, **options))
        try:
            while not task.done():
                if await request.is_disconnected():
                    cancelled.set()
                    await asyncio.shield(task)
                    raise HTTPException(status_code=499, detail="Đã dừng lượt chấm vì kết nối đã đóng.")
                await asyncio.wait({task}, timeout=0.05)
            return await task
        except asyncio.CancelledError:
            cancelled.set()
            task.add_done_callback(lambda completed: completed.exception() if not completed.cancelled() else None)
            raise
        except InferenceCancelledError as error:
            logging.getLogger(__name__).info("Writing request cancelled")
            raise HTTPException(status_code=499, detail=str(error)) from error
        except InferenceTimeoutError as error:
            logging.getLogger(__name__).warning("Writing request exceeded its inference deadline")
            raise HTTPException(status_code=504, detail=str(error)) from error
        except HTTPException:
            raise
        except InputBudgetError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        except EngineBusyError as error:
            raise HTTPException(status_code=429, detail=str(error)) from error
        except Exception as error:
            logging.getLogger(__name__).error("Writing inference failed: %s", type(error).__name__)
            raise HTTPException(status_code=503, detail="AI chưa thể xử lý bài viết. Vui lòng thử lại sau.") from error

    return app


app = create_app()
