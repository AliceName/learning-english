import asyncio
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi import HTTPException
from fastapi.testclient import TestClient
from inference_lifecycle import check_request
from serve import create_app, AnalysisRequest


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_disconnected_client_cancels_worker_and_the_next_submission_succeeds(self):
        class Engine:
            supports_cancellation = True
            def __init__(self):
                self.started = threading.Event()
                self.lock = threading.Lock()
                self.calls = 0
            def analyze(self, text, corrections, *, cancelled, deadline):
                with self.lock:
                    self.calls += 1
                    if self.calls == 1:
                        self.started.set()
                        while not cancelled.wait(.01):
                            check_request(cancelled, deadline)
                        check_request(cancelled, deadline)
                    return {"cefr": "B1", "correctedText": text, "errors": [], "warnings": []}
        engine = Engine()
        app = create_app()
        app.state.engine = engine
        endpoint = next(route.endpoint for route in app.routes if route.path == "/internal/writing/analyze")
        class Request:
            disconnected = True
            async def is_disconnected(self):
                self.app = app
                await asyncio.to_thread(engine.started.wait, 1)
                return self.disconnected
        request = Request()
        request.app = app
        with self.assertRaises(HTTPException) as error:
            await endpoint(AnalysisRequest(text="I read books.", corrections=True), request)
        self.assertEqual(error.exception.status_code, 499)
        self.assertFalse(engine.lock.locked())
        request.disconnected = False
        result = await endpoint(AnalysisRequest(text="I read books.", corrections=True), request)
        self.assertEqual(result["cefr"], "B1")
        self.assertEqual(engine.calls, 2)


class DeadlineTests(unittest.TestCase):
    def test_inference_deadline_returns_504_instead_of_partial_result(self):
        def analyze(text, corrections, **options):
            check_request(**options)
            raise AssertionError("Expired request must not generate")
        engine = SimpleNamespace(gec=None, supports_cancellation=True, analyze=analyze)
        with patch("serve.ANALYSIS_TIMEOUT_SECONDS", 0), TestClient(create_app(lambda: engine)) as client:
            result = client.post("/internal/writing/analyze", json={"text": "I read books.", "corrections": True})
            self.assertEqual(result.status_code, 504)
            self.assertNotIn("correctedText", result.json())
