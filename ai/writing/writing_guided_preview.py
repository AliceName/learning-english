"""Opt-in, loopback-only Writing practice. No application config, SQL or feedback-generation calls."""
from contextlib import asynccontextmanager
import logging
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from cefr_input import assess_input
from evaluate_guided_feedback import check_lock, verify
from guided_runtime import GuidedSelector
from inference import EngineBusyError, InputBudgetError
from selector_data import BUNDLE
from selector_data import SETTINGS, read, sha, ROOT
from serve import LazyRelevance, configure_request_reuse
from train_gec_selector import offline
from veto_data import ALIGNED

PAGE = Path(__file__).with_name("guided_practice.html")
log = logging.getLogger(__name__)


class Practice(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1,max_length=12000)
    prompt: str = Field(default="",max_length=8000)


class GuidedEngine(GuidedSelector):
    def __init__(self):
        offline()
        import joblib
        import torch
        from writing_approved import load_profile, DEFAULT_CEFR
        from approved_article.length_batch import make_parent_batch

        base = verify()
        lock = check_lock()
        if not lock["eligible"]:
            raise ValueError("No eligible operating point")
        self.cut = lock["cut"]
        self.veto_cut = base["veto"]["cut"]
        self.mutex = Lock()
        self.selector = joblib.load(ALIGNED/"selector.joblib")
        profile = read(SETTINGS)["approvedProfile"]
        # The approved loader verifies all artifacts. Never start or warm the generative runtime.
        self.engine, unused_feedback = load_profile(profile,DEFAULT_CEFR)
        del unused_feedback
        g = self.engine.gec
        from gector import load_verb_dict
        self.verbs = load_verb_dict(str(BUNDLE/"verb-form-vocab.txt"))
        self.model = g.model
        torch.set_num_threads(4)
        torch.backends.cuda.matmul.allow_tf32=False
        torch.backends.cudnn.allow_tf32=False
        if torch.cuda.is_available() and torch.cuda.mem_get_info()[0] >= 2700*1024**2:
            self.model.cuda()
        if sha(ROOT/"approved_article/length_batch.py")!=profile["latencyOptimization"]["lengthBatchSha256"]:
            raise ValueError("Unexpected GECToR decoding code")
        g.parent_batch = make_parent_batch(g,BUNDLE)
        configure_request_reuse(self.engine,profile["requestReuse"])
        self.relevance = LazyRelevance()

    def analyze(self,text,prompt):
        import torch
        if not self.mutex.acquire(blocking=False):
            raise EngineBusyError("Đang kiểm tra bài khác. Bạn thử lại sau nhé.")
        try:
            with torch.inference_mode():
                raw = self.engine.analyze(text,corrections=True)
                advice = self.visible(raw["errors"])
            topic = "omitted"
            if prompt.strip():
                topic="unavailable"
                if self.relevance.available:
                    try:
                        relevance=self.relevance.score(text,prompt)
                        topic="check" if relevance["offTopic"] else "no_warning"
                    except Exception as err:
                        log.warning("Topic model unavailable (%s)",type(err).__name__)
            stats=raw["gecCoverage"]
            checked=stats["changed"]+stats["unchanged"]
            return dict(cefr=raw["cefr"],topic=topic,feedback=advice[0] if advice else [],
                        moreFeedback=advice[1:],
                        coverage=dict(checked=checked,total=stats["totalBodySentences"]),
                        short=bool(assess_input(text)["warnings"]))
        finally:
            self.mutex.release()


@asynccontextmanager
async def lifespan(app):
    app.state.engine=GuidedEngine()
    yield
    app.state.engine=None


app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)


@app.get("/",response_class=HTMLResponse)
def page():
    return HTMLResponse(PAGE.read_text(encoding="utf-8"),headers={
        "Cache-Control":"no-store",
        "Content-Security-Policy":"default-src 'self'; img-src data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})


@app.get("/health")
def health(request:Request):
    engine=request.app.state.engine
    return dict(device=str(engine.model.device),ready=True,busy=engine.mutex.locked(),
                mode="guided",generative=False,threshold=engine.cut,groups=True)


@app.post("/internal/writing/practice")
def practice(body:Practice,request:Request):
    origin=request.headers.get("origin")
    if request.url.hostname not in ("localhost","127.0.0.1") or (origin and origin!=str(request.base_url).rstrip("/")):
        raise HTTPException(403,"Chỉ dùng trang thử trên máy này.")
    try:
        return request.app.state.engine.analyze(body.text,body.prompt)
    except InputBudgetError as err:
        raise HTTPException(422,str(err)) from err
    except EngineBusyError as err:
        raise HTTPException(429,str(err)) from err
    except Exception as err:
        log.error("Preview error (%s)",type(err).__name__)
        raise HTTPException(503,"Chưa kiểm tra được bài. Bản viết của bạn vẫn còn trong ô soạn thảo.") from err
