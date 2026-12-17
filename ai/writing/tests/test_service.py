import sys
import importlib.util
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from inference import InputBudgetError, IncompleteGenerationError, EngineBusyError
from inference_lifecycle import InferenceCancelledError, InferenceTimeoutError, check_request
SERVICE_AVAILABLE = all(importlib.util.find_spec(p) for p in ("fastapi", "httpx"))
if SERVICE_AVAILABLE:
    from fastapi.testclient import TestClient
    from serve import create_app, load_approved_profile


@unittest.skipUnless(SERVICE_AVAILABLE, "Install requirements-service.txt for API tests")
class ProfileStartupTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_after_safetensors_commit_limit(self):
        profile, cefr = {}, Path("cefr")
        loaded = (Mock(), Mock())
        with patch("writing_approved.load_profile", side_effect=[OSError("(os error 1455)"), loaded]) as load, \
                patch("serve.asyncio.sleep") as wait, patch("serve.gc.collect"):
            self.assertIs(await load_approved_profile(profile, cefr), loaded)
            self.assertEqual(load.call_count, 2)
            load.assert_called_with(profile, cefr)
            wait.assert_awaited_once_with(5)

    async def test_stops_after_one_retry_and_propagates_other_errors_immediately(self):
        memory_error = OSError("Windows commit limit")
        memory_error.winerror = 1455
        for error, attempts in ((memory_error, 2), (FileNotFoundError("missing weights"), 1)):
            with self.subTest(error=error), patch("writing_approved.load_profile", side_effect=error) as load, \
                    patch("serve.asyncio.sleep") as wait, patch("serve.gc.collect"):
                with self.assertRaises(type(error)) as raised:
                    await load_approved_profile({}, Path("cefr"))
                self.assertIs(raised.exception, error)
                self.assertEqual(load.call_count, attempts)
                self.assertEqual(wait.await_count, attempts - 1)


@unittest.skipUnless(SERVICE_AVAILABLE, "Install requirements-service.txt for API tests")
class ServiceTests(unittest.TestCase):
    def test_service_default_and_explicit_gec_override(self):
        from serve import ROOT
        baseline = ROOT / "artifacts/gec-expanded-v1"
        for env, expected in (
            ({"WRITING_GEC_RUN": str(baseline)}, baseline),
            ({"WRITING_GEC_RUN": " "}, None),
        ):
            with self.subTest(env=env), patch.dict("os.environ", env, clear=True), \
                    patch("serve.WritingEngine", return_value=SimpleNamespace(gec=None)) as engine:
                with TestClient(create_app()) as client:
                    self.assertEqual(client.get("/health").status_code, 200)
                engine.assert_called_once_with(ROOT / "artifacts/cefr-my-first-run", expected, "auto")

    def test_default_profile_warms_feedback_before_serving(self):
        from serve import ROOT
        from writing_candidate_models import digest

        engine = SimpleNamespace(gec=SimpleNamespace(run_name="approved"), cefr=SimpleNamespace(run_name="deberta"))
        original, feedback = Mock(), Mock()
        feedback.health.return_value = {"feedbackEnabled": True, "feedbackStatus": "ready"}
        pin = {"version": "local-qwen-v8-v1",
               "sourceSha256": digest(ROOT / "approved_article/local_decode.py")}
        defaults = {"gecRun": "artifacts/legacy", "approvedProfile": {"bundle": "artifacts/approved",
                    "requestReuse": {"version": "request-reuse-v1"}, "latencyOptimization": pin}}
        with patch.dict("os.environ", {}, clear=True), \
                patch("serve.Path.read_text", return_value=json.dumps(defaults)), \
                patch("serve.configure_request_reuse") as reuse, \
                patch("writing_approved.load_profile", return_value=(engine, original)) as load, \
                patch("approved_article.local_decode.install", return_value=feedback) as optimize:
            def install_before_reuse(*args):
                reuse.assert_not_called()
                return feedback

            optimize.side_effect = install_before_reuse
            with TestClient(create_app()) as client:
                feedback.warmup.assert_called_once_with(timeout=45)
                self.assertEqual(client.get("/health").json()["gecRun"], "approved+len-v1")
            load.assert_called_once()
            reuse.assert_called_once_with(engine, defaults["approvedProfile"]["requestReuse"])
            optimize.assert_called_once_with(engine, original, ROOT / "artifacts/approved", pin)
            original.warmup.assert_not_called()
            feedback.close.assert_called_once_with()

    def test_scoring_contract_does_not_accept_or_silently_ignore_topic(self):
        with TestClient(create_app(lambda: SimpleNamespace(gec=None))) as client:
            response = client.post("/internal/writing/analyze", json={
                "text": "A short essay.", "corrections": False, "topic": "A different topic"})
            self.assertEqual(response.status_code, 422)

    def test_missing_practice_selector_does_not_return_full_assessment(self):
        analyze = Mock()
        with TestClient(create_app(lambda: SimpleNamespace(gec=None, analyze=analyze))) as client:
            url = "/internal/writing/analyze"
            body = {"text": "She go home.", "guided": True}
            self.assertEqual(client.post(url, json=body).status_code, 422)
            self.assertEqual(client.post(url, json={**body, "corrections": True}).status_code, 503)
        analyze.assert_not_called()

    def test_practice_only_exposes_selected_hints(self):
        def analyze(text, corrections, *, guide):
            self.assertTrue(corrections)
            return guide({"cefr": "B1", "correctedText": "She goes home.",
                          "errors": [{"suggestion": "She goes home."}], "warnings": [],
                          "gecCoverage": {"totalBodySentences": 1, "changed": 1, "unchanged": 0}})

        from guided_runtime import GuidedSelector
        selector = GuidedSelector.__new__(GuidedSelector)
        selector.visible = Mock(return_value=[[{"mode": "review", "message": "Check the verb.", "start": 0, "end": 12}]])
        with TestClient(create_app(lambda: SimpleNamespace(gec=None, analyze=analyze))) as client:
            client.app.state.guide = selector
            response = client.post("/internal/writing/analyze", json={"text": "She go home.", "guided": True, "corrections": True})
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertEqual(data["guidance"]["checked"], 1)
            self.assertEqual(data["guidance"]["groups"][0][0]["mode"], "review")
            self.assertNotIn("goes", response.text)
            self.assertIsNone(data["correctedText"])
            self.assertEqual(data["errors"], [])

    def test_validation_and_real_request_flow_without_loading_weights(self):
        received = []

        def analyze(text, corrections):
            received.append((text, corrections))
            return {"cefr": "B1", "correctedText": None, "errors": [], "warnings": ["Test"]}

        with TestClient(create_app(lambda: SimpleNamespace(gec=None, analyze=analyze))) as client:
            self.assertEqual(client.get("/health").json()["correctionsEnabled"], False)
            for body in ({"text": " "}, {"text": "x" * 12001}, {"text": 1},
                         {"text": "ok", "corrections": "false"}, {"text": "ok", "run": "arbitrary"}):
                self.assertEqual(client.post("/internal/writing/analyze", json=body).status_code, 422)
            result = client.post("/internal/writing/analyze", json={"text": "Synthetic essay", "corrections": True})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["cefr"], "B1")
            self.assertEqual(received, [("Synthetic essay", True)])

    def test_budget_busy_and_internal_errors_are_distinguished_without_echoing_text(self):
        for error, status in ((InputBudgetError("Too long"), 422), (EngineBusyError("Busy"), 429),
                              (RuntimeError("private learner text"), 503)):
            def fail(*args):
                raise error
            with TestClient(create_app(lambda: SimpleNamespace(gec=None, analyze=fail))) as client:
                result = client.post("/internal/writing/analyze", json={"text": "Synthetic"})
                self.assertEqual(result.status_code, status)
                self.assertNotIn("private learner text", result.text)


@unittest.skipUnless(importlib.util.find_spec("spacy"), "Requires service dependencies")
class EngineTests(unittest.TestCase):
    def setUp(self):
        # These isolate segmentation/guard/coverage with tiny synthetic strings.
        # Real eligibility and HTTP rejection are tested in test_cefr_input.py.
        from unittest.mock import patch
        policy = patch('inference.assess_input', return_value={
            'status':'eligible','reasons':[],'warnings':[],'policyVersion':'cefr-input-v1'})
        policy.start()
        self.addCleanup(policy.stop)

    def engine(self, correct):
        import spacy
        import threading
        from inference import WritingEngine
        engine = WritingEngine.__new__(WritingEngine)
        seen = []
        def classify(text):
            seen.append(text)
            return "B1"
        engine.cefr = SimpleNamespace(classify=classify)
        engine.gec = SimpleNamespace(correct=correct)
        engine.nlp = spacy.blank("en")
        engine.nlp.add_pipe("sentencizer")
        engine.lock = threading.Lock()
        return engine, seen

    def test_grades_original_and_preserves_paragraph_spacing_when_suggestions_change(self):
        engine, seen = self.engine(lambda text: text.replace("She go", "She goes"))
        original = "She go to school.\n\nI like books."
        result = engine.analyze(original, True)
        self.assertEqual(seen, [original])
        self.assertEqual(result["correctedText"], "She goes to school.\n\nI like books.")
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["cefr"], "B1")
        self.assertEqual(result["errors"][0]["explanations"][0]["category"], "VERB:SVA")
        self.assertEqual(result["errors"][0]["explanations"][0]["original"], "go")
        self.assertEqual(result["errors"][0]["explanations"][0]["suggestion"], "goes")
        self.assertIn("explanationVersion", result["provenance"])

    def test_cancelled_analysis_releases_lock_and_accepts_the_next_request(self):
        import threading
        cancelled = threading.Event()
        calls = []
        def correct(text):
            calls.append(text)
            cancelled.set()
            return text
        engine, _ = self.engine(correct)
        with self.assertRaises(InferenceCancelledError):
            engine.analyze("I read books. She go home.", True, cancelled=cancelled)
        self.assertEqual(calls, ["I read books."])
        self.assertFalse(engine.lock.locked())
        cancelled.clear()
        engine.gec.correct = lambda text: text
        self.assertEqual(engine.analyze("I read books.", True, cancelled=cancelled)["errors"], [])

    def test_expired_analysis_does_not_classify_or_acquire_the_lock(self):
        import time
        engine, seen = self.engine(lambda text: text)
        with self.assertRaises(InferenceTimeoutError):
            engine.analyze("I read books.", True, deadline=time.monotonic()-1)
        self.assertEqual(seen, [])
        self.assertFalse(engine.lock.locked())

    def test_spacing_only_output_preserves_email_and_does_not_create_grammar_errors(self):
        engine, seen = self.engine(lambda text: " ".join(text.split()))
        original = ("Hi Matt,\r\n\r\nIn this new   school  year, I want to improve my English."
                    "\r\n\r\nBest wishes,\r\nNga ")
        result = engine.analyze(original, True)
        self.assertEqual(seen, [original])
        self.assertEqual(result["correctedText"], original)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["gecCoverage"]["changed"], 0)
        self.assertEqual(result["gecCoverage"]["unchanged"], 1)
        self.assertEqual(result["gecCoverage"]["rejected"], 0)

    def test_ignoring_spacing_only_sentence_keeps_real_grammar_correction_and_offsets(self):
        engine, _ = self.engine(lambda text: " ".join(text.split()).replace("She go", "She goes"))
        original = "I read   books.\n\nShe go to school."
        result = engine.analyze(original, True)
        self.assertEqual(result["correctedText"], "I read   books.\n\nShe goes to school.")
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["original"].strip(), "She go to school.")
        error = result["errors"][0]
        self.assertEqual(original[error["sourceStart"]:error["sourceEnd"]], error["original"])
        self.assertEqual(result["gecCoverage"]["changed"], 1)
        self.assertEqual(result["gecCoverage"]["unchanged"], 1)

    def test_real_word_boundary_correction_is_not_discarded_as_spacing(self):
        engine, _ = self.engine(lambda text: text.replace("alot", "a lot"))
        result = engine.analyze("She reads alot of books.", True)
        self.assertEqual(result["correctedText"], "She reads a lot of books.")
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["gecCoverage"]["changed"], 1)

    def test_provenance_captures_loaded_adapter_identity_without_rescoring(self):
        engine, seen = self.engine(lambda text: text)
        engine.cefr.run_name = "cefr-frozen"
        engine.cefr.adapter_sha256 = "a" * 64
        engine.gec.run_name = "gec-frozen"
        engine.gec.adapter_sha256 = "b" * 64
        result = engine.analyze("I like books.", False)
        self.assertEqual(seen, ["I like books."])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["provenance"]["provider"], "local")
        self.assertEqual(result["provenance"]["cefrRun"], "cefr-frozen")
        self.assertEqual(result["provenance"]["gecAdapterSha256"], "b" * 64)

    def test_overlong_sentence_is_preserved_with_warning_and_lock_is_released(self):
        def fail(text):
            raise InputBudgetError("Too long")
        engine, _ = self.engine(fail)
        result = engine.analyze("Synthetic sentence.", True)
        self.assertEqual(result["correctedText"], "Synthetic sentence.")
        self.assertTrue(any("giữ nguyên" in warning for warning in result["warnings"]))
        self.assertFalse(engine.lock.locked())

    def test_changed_sentence_keeps_its_leading_paragraph_whitespace(self):
        engine, _ = self.engine(lambda text: text.replace("She go", "She goes"))
        original = "I like books.\n\n  She go to school.\n"
        result = engine.analyze(original, True)
        self.assertEqual(result["correctedText"], "I like books.\n\n  She goes to school.\n")
        self.assertEqual(len(result["errors"]), 1)
        explanation = result["errors"][0]["explanations"][0]
        self.assertIn(explanation["original"], result["errors"][0]["original"])
        self.assertIn(explanation["suggestion"], result["errors"][0]["suggestion"])

    def test_negative_contraction_token_spacing_does_not_create_a_false_edit(self):
        for original in ("I don't think this is a good idea.", "I can't swim.", "They won't come."):
            with self.subTest(original=original):
                engine, _ = self.engine(lambda text: text.replace("n't", "n ' t"))
                result = engine.analyze(original, True)
                self.assertEqual(result["correctedText"], original)
                self.assertEqual(result["errors"], [])

    def test_model_receives_raw_sentence_punctuation_and_contractions(self):
        received = []
        def correct(text):
            received.append(text)
            return text
        engine, _ = self.engine(correct)
        original = "I don't swim.\n\n  She goes to school.\n"
        result = engine.analyze(original, True)
        self.assertEqual(received, ["I don't swim.", "She goes to school."])
        self.assertEqual(result["correctedText"], original)
        self.assertEqual(result["errors"], [])

    def test_busy_engine_does_not_start_a_second_inference(self):
        engine, seen = self.engine(lambda text: text)
        engine.lock.acquire()
        with self.assertRaises(EngineBusyError):
            engine.analyze("Synthetic.", False)
        self.assertEqual(seen, [])

    def test_sentence_limit_keeps_the_rest_of_the_essay_and_warns(self):
        calls = []
        def correct(text):
            calls.append(text)
            return text
        engine, _ = self.engine(correct)
        original = "One sentence. " * 23
        result = engine.analyze(original, True)
        self.assertEqual(len(calls), 20)
        self.assertEqual(result["correctedText"], original)
        self.assertTrue(any("20 câu" in warning for warning in result["warnings"]))

    def test_coverage_partitions_every_body_sentence_without_calling_model_after_limit(self):
        calls = []
        def correct(text):
            calls.append(text)
            if text == "She go home.":
                return "She goes home."
            if text == "I bought 12 books.":
                return "I bought 13 books."
            if text == "This sentence is over budget.":
                raise InputBudgetError("Too long")
            if text == "This sentence is unfinished.":
                raise IncompleteGenerationError("No EOS")
            if text == "This result is empty.":
                return " "
            return text
        engine, seen = self.engine(correct)
        body = "She go home. I bought 12 books. This sentence is over budget. " \
               "This sentence is unfinished. This result is empty. " + "They read books. " * 17
        original = "Dear Alex,\r\n\r\n" + body + "\r\n\r\nBest wishes,\r\nLinh Nguyễn"
        result = engine.analyze(original, True)
        self.assertEqual(seen, [original])
        self.assertEqual(len(calls), 20)
        self.assertEqual(result["gecCoverage"], {"totalBodySentences": 22, "changed": 1,
            "unchanged": 15, "rejected": 1, "inputOverBudget": 1, "incomplete": 2, "sentenceLimit": 2})
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["suggestion"], "She goes home.")
        self.assertEqual(result["correctedText"], original.replace("She go home.", "She goes home.", 1))
        self.assertEqual(result["provenance"]["guardVersion"], "gec-safety-v5")

    def test_coverage_for_twenty_twenty_one_and_twenty_two_repeated_sentences(self):
        for count in (20, 21, 22):
            with self.subTest(count=count):
                calls = []
                engine, _ = self.engine(lambda text: calls.append(text) or text)
                result = engine.analyze("A repeated sentence. " * count, True)
                self.assertEqual(len(calls), 20)
                coverage = result["gecCoverage"]
                self.assertEqual(coverage["totalBodySentences"], count)
                self.assertEqual(coverage["unchanged"], 20)
                self.assertEqual(coverage["sentenceLimit"], count - 20)
                self.assertEqual(sum(value for key, value in coverage.items() if key != "totalBodySentences"), count)

    def test_coverage_is_null_when_corrections_not_requested_or_gec_unavailable(self):
        engine, _ = self.engine(lambda text: self.fail("GEC must not be called"))
        self.assertIsNone(engine.analyze("I like books.", False)["gecCoverage"])
        engine.gec = None
        result = engine.analyze("I like books.", True)
        self.assertIsNone(result["gecCoverage"])
        self.assertIsNone(result["provenance"]["guardVersion"])

    def test_input_budget_and_incomplete_generation_have_distinct_adapter_errors(self):
        import torch
        from inference import Adapter
        adapter = Adapter.__new__(Adapter)
        adapter.device = "cpu"
        adapter.dtype = torch.float32
        adapter.manifest = {"max_target_length": 384}
        adapter.inputs = lambda text: {}
        adapter.tokenizer = SimpleNamespace(eos_token_id=1, decode=lambda ids, **kwargs: "I like books.")
        adapter.model = SimpleNamespace(generate=lambda **kwargs: torch.tensor([[0, 3, 4]]))
        with self.assertRaises(IncompleteGenerationError):
            adapter.correct("I likes books.")
        adapter.model.generate = lambda **kwargs: torch.tensor([[0, 3, 1]])
        self.assertEqual(adapter.correct("I likes books."), "I like books.")

    def test_letter_greeting_signature_and_crlf_are_never_sent_to_model(self):
        received = []
        def correct(text):
            received.append(text)
            return text.replace("I likes", "I like")
        engine, _ = self.engine(correct)
        original = "Dear Sir/Madam,\r\n\r\n  I likes books.\r\n\r\nYour faithfully,\r\n\r\nCatherine"
        result = engine.analyze(original, True)
        self.assertEqual(received, ["I likes books."])
        self.assertEqual(result["correctedText"], original.replace("I likes", "I like"))
        self.assertEqual(len(result["errors"]), 1)

    def test_letter_layout_without_blank_lines_is_preserved(self):
        engine, _ = self.engine(lambda text: text.replace("She go", "She goes"))
        original = "Dear Alex,\nShe go to school.\nBest wishes,\nLinh Nguyen"
        result = engine.analyze(original, True)
        self.assertEqual(result["correctedText"], original.replace("She go", "She goes"))

    def test_informal_email_farewells_and_signatures_are_not_sent_to_model(self):
        for farewell in ("Write soon,", "Write back soon,", "Please write soon!", "See you soon,",
                         "Talk to you soon,", "Take care,", "Cheers,", "All the best,",
                         "Looking forward to hearing from you,"):
            with self.subTest(farewell=farewell):
                received = []
                def correct(text):
                    received.append(text)
                    return text.replace("I goes", "I go").rstrip(",") + ("." if text.endswith(",") else "")
                engine, _ = self.engine(correct)
                original = f"Hi Jack,\r\n\r\nI goes to school every day.\r\n\r\n{farewell}\r\nLinh Nguyễn"
                result = engine.analyze(original, True)
                self.assertEqual(received, ["I goes to school every day."])
                self.assertEqual(result["correctedText"], original.replace("I goes", "I go"))
                self.assertEqual(len(result["errors"]), 1)
                self.assertEqual(result["gecCoverage"]["totalBodySentences"], 1)

    def test_inline_farewell_is_preserved_without_hiding_body_errors_or_signature(self):
        received = []
        def correct(text):
            received.append(text)
            return text.replace("I goes", "I go")
        engine, _ = self.engine(correct)
        original = "Hi Jack,\n\nI goes to school every day. Write soon,\nLinh Nguyen"
        result = engine.analyze(original, True)
        self.assertEqual(received, ["I goes to school every day."])
        self.assertEqual(result["correctedText"], original.replace("I goes", "I go"))
        self.assertEqual(len(result["errors"]), 1)

    def test_prose_or_malformed_farewells_remain_eligible_for_grammar_correction(self):
        received = []
        corrections = {"I looking forward to hear from you.": "I look forward to hearing from you.",
                       "She go home.": "She goes home."}
        def correct(text):
            received.append(text)
            return corrections.get(text, text)
        engine, _ = self.engine(correct)
        original = "Hi Jack,\nI looking forward to hear from you.\nWrite soon,\nShe go home."
        result = engine.analyze(original, True)
        self.assertEqual(received, ["I looking forward to hear from you.", "She go home."])
        self.assertEqual(len(result["errors"]), 2)

    def test_body_punctuation_is_still_corrected_next_to_email_farewell(self):
        received = []
        def correct(text):
            received.append(text)
            return "What time is it?" if text == "What time is it" else text
        engine, _ = self.engine(correct)
        original = "Hi Jack,\nWhat time is it\nWrite soon,\nLinh"
        result = engine.analyze(original, True)
        self.assertEqual(received, ["What time is it"])
        self.assertEqual(result["correctedText"], original.replace("What time is it", "What time is it?"))
        self.assertEqual(len(result["errors"]), 1)

    def test_unsafe_suggestion_is_not_listed_as_an_accepted_change(self):
        engine, _ = self.engine(lambda text: "I request a new room because " * 4)
        original = "I request a new room because my room is noisy."
        result = engine.analyze(original, True)
        self.assertEqual(result["correctedText"], original)
        self.assertEqual(result["errors"], [])
        self.assertTrue(any("bị chặn" in warning for warning in result["warnings"]))

    def test_bad_sentence_falls_back_but_valid_correction_in_same_essay_is_kept(self):
        def correct(text):
            return "I bought 13 books." if "12 books" in text else text.replace("She go", "She goes")
        engine, _ = self.engine(correct)
        original = "I bought 12 books.\n\nShe go to school."
        result = engine.analyze(original, True)
        self.assertEqual(result["correctedText"], "I bought 12 books.\n\nShe goes to school.")
        self.assertEqual(len(result["errors"]), 1)

    def test_dropped_segment_does_not_emit_a_suggestion(self):
        engine, _ = self.engine(lambda text: "We tested it yesterday, and we filed a report.")
        source = "We tested it yesterday, the battery lost half its charge, and we filed a report."
        result = engine.analyze(source, True)
        self.assertEqual(result["correctedText"], source)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["gecCoverage"]["rejected"], 1)

    def test_new_model_line_breaks_are_blocked_instead_of_changing_layout(self):
        engine, _ = self.engine(lambda text: "I like\nbooks.")
        result = engine.analyze("I likes books.", True)
        self.assertEqual(result["correctedText"], "I likes books.")
        self.assertEqual(result["errors"], [])

    def test_twenty_sentence_budget_excludes_protected_letter_lines(self):
        received = []
        def correct(text):
            received.append(text)
            return text
        engine, _ = self.engine(correct)
        original = "Dear Alex,\n\n" + "One sentence. " * 20 + "\n\nBest wishes,\nLinh"
        result = engine.analyze(original, True)
        self.assertEqual(len(received), 20)
        self.assertEqual(result["correctedText"], original)
        self.assertFalse(any("20 câu" in warning for warning in result["warnings"]))

    def test_prose_after_thanks_is_not_mistaken_for_a_signature(self):
        for ending in (".", ""):
            with self.subTest(ending=ending):
                received = []
                def correct(text):
                    received.append(text)
                    return text.replace("I likes", "I like")
                engine, _ = self.engine(correct)
                result = engine.analyze("Thanks.\nI likes reading books" + ending, True)
                self.assertEqual(received, ["I likes reading books" + ending])
                self.assertEqual(result["correctedText"], "Thanks.\nI like reading books" + ending)

    def test_unpunctuated_short_clauses_after_closing_are_not_signature_names(self):
        for body in ("I likes books", "She go home", "books is interesting"):
            with self.subTest(body=body):
                received = []
                def correct(text):
                    received.append(text)
                    return text.replace("likes", "like").replace("She go", "She goes").replace("books is", "books are")
                engine, _ = self.engine(correct)
                result = engine.analyze("Thanks.\n" + body, True)
                self.assertEqual(received, [body])
                self.assertEqual(len(result["errors"]), 1)

    def test_informal_sign_offs_titles_and_headings_are_not_sent_to_model(self):
        received = []
        def correct(text):
            received.append(text)
            return text.replace("I likes", "I like") + ("" if text.endswith((".", "!", "?")) else ".")
        engine, _ = self.engine(correct)
        original = ("My Plans and Goals\n\nIntroduction\nI likes books.\n\nWhat I liked\nI likes films.\n\n"
                    "Can You Imagine Life Without Music?\nI likes songs.\nLove,\nMinh")
        result = engine.analyze(original, True)
        self.assertEqual(received, ["I likes books.", "I likes films.", "I likes songs."])
        self.assertEqual(result["correctedText"], original.replace("I likes", "I like"))
        for closing in ("See you soon,", "Write back soon,", "Thanks a lot,", "Take care!", "Bye,"):
            with self.subTest(closing=closing):
                received.clear()
                engine.analyze("Hi Sam,\nI likes books.\n" + closing + "\nAn", True)
                self.assertEqual(received, ["I likes books."])

    def test_rule_fix_is_suggested_when_the_model_changes_nothing(self):
        engine, _ = self.engine(lambda text: text)
        result = engine.analyze("After that we drinked some juice.", True)
        self.assertEqual(result["correctedText"], "After that we drank some juice.")
        self.assertEqual(result["gecCoverage"]["changed"], 1)

    def test_invented_word_is_dropped_but_other_edits_in_the_sentence_stay(self):
        engine, _ = self.engine(lambda text: text.replace("a animation", "an animation").replace("try", "trys"))
        result = engine.analyze("It is a animation film and his father try hard.", True)
        self.assertEqual(result["correctedText"], "It is an animation film and his father try hard.")
        self.assertEqual(result["gecCoverage"]["rejected"], 0)
        self.assertTrue(any("rủi ro" in warning for warning in result["warnings"]))

    def test_prose_line_missing_its_full_stop_is_still_corrected(self):
        received = []
        engine, _ = self.engine(lambda text: received.append(text) or text)
        engine.analyze("I like Hue.\nLast year I went to Hue\nIt was nice.", True)
        engine.analyze("Sometimes I play games\nI also read.", True)
        self.assertIn("Last year I went to Hue", received)
        self.assertIn("Sometimes I play games", received)

    def test_name_role_and_contact_signature_tail_is_protected(self):
        for tail in ("Catherine", "Linh Nguyen\nsoftware developer\nEmail: linh@example.com",
                     "Dr. Linh Nguyen\nPhone: +84 912 345 678\nhttps://example.com"):
            with self.subTest(tail=tail):
                received = []
                def correct(text):
                    received.append(text)
                    return text.replace("I likes", "I like")
                engine, _ = self.engine(correct)
                original = "Dear Alex,\nI likes books.\nBest wishes,\n" + tail
                result = engine.analyze(original, True)
                self.assertEqual(received, ["I likes books."])
                self.assertEqual(result["correctedText"], original.replace("I likes", "I like"))


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(SERVICE_AVAILABLE, "Install requirements-service.txt for API tests")
class RelevanceServiceTests(unittest.TestCase):
    def app(self, scorer):
        return create_app(lambda: SimpleNamespace(gec=None, lock=SimpleNamespace(locked=lambda: False),
                                                  processing_limits=lambda: {}), relevance_factory=lambda: scorer)

    def test_relevance_scores_essay_against_the_prompt_and_reports_capability(self):
        calls = []
        scorer = SimpleNamespace(score=lambda text, prompt: calls.append((text, prompt)) or {"score": 4, "offTopic": False})
        with TestClient(self.app(scorer)) as client:
            self.assertTrue(client.get("/internal/writing/capabilities").json()["relevanceEnabled"])
            response = client.post("/internal/writing/relevance", json={"text": "Hi Ken, thanks.", "prompt": "Write to Ken."})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["score"], 4)
        self.assertEqual(calls, [("Hi Ken, thanks.", "Write to Ken.")])

    def test_relevance_rejects_extra_fields_and_reports_disabled_scorer(self):
        with TestClient(self.app(None)) as client:
            self.assertFalse(client.get("/internal/writing/capabilities").json()["relevanceEnabled"])
            self.assertEqual(client.post("/internal/writing/relevance", json={"text": "x", "prompt": "y"}).status_code, 503)
            self.assertEqual(client.post("/internal/writing/relevance", json={"text": "x", "prompt": "y", "extra": 1}).status_code, 422)

    def test_relevance_errors_do_not_echo_details(self):
        def boom(text, prompt):
            raise RuntimeError("secret detail")
        with TestClient(self.app(SimpleNamespace(score=boom))) as client:
            response = client.post("/internal/writing/relevance", json={"text": "x", "prompt": "y"})
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret", response.text)


@unittest.skipUnless(SERVICE_AVAILABLE, "Install requirements-service.txt for API tests")
class HealthReportsOptionalPartsTests(unittest.TestCase):
    def test_health_names_explanation_mode_and_relevance(self):
        with TestClient(create_app(lambda: SimpleNamespace(gec=None), relevance_factory=lambda: None)) as client:
            body = client.get("/health").json()
        self.assertIn(body["explanations"], ("v2-errant", "v1-only (install requirements-service.txt)"))
        self.assertFalse(body["relevanceEnabled"])
