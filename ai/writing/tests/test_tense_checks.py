"""Real parser regressions: time scope matters more than finding a time word."""
import importlib.util
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tense_checks import PastTenseChecker


@unittest.skipUnless(importlib.util.find_spec("en_core_web_sm"), "Install requirements-service.txt")
class TenseChecksTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import spacy
        cls.checker = PastTenseChecker(spacy.load("en_core_web_sm", exclude=["ner"]))

    def test_explicit_past_event_markers_and_known_inflections(self):
        for original, corrected in (
            ("Last weekend, I go to a restaurant with my friends.", "Last weekend, I went to a restaurant with my friends."),
            ("Yesterday, she goes to school.", "Yesterday, she went to school."),
            ("Last Monday I buy a book.", "Last Monday I bought a book."),
            ("Two days ago, I visit my grandmother.", "Two days ago, I visited my grandmother."),
            ("Yesterday, I want to go home.", "Yesterday, I wanted to go home."),
            ("Yesterday, I go home and eat dinner.", "Yesterday, I went home and ate dinner."),
            ("We eat cake and sang songs yesterday.", "We ate cake and sang songs yesterday."),
        ):
            with self.subTest(original=original):
                finding = self.checker.check(original)
                self.assertIsNotNone(finding)
                self.assertEqual(finding.merge(original), corrected)

    def test_same_event_coordination_can_use_the_previous_time_anchor(self):
        source = "We eat a big cake and sang songs together."
        finding = self.checker.check(source, "Last weekend, I go to a restaurant with my friends.")
        self.assertEqual(finding.merge(source), "We ate a big cake and sang songs together.")
        self.assertEqual(finding.anchor, "Last weekend")
        # Context by itself is not enough to change a following present statement.
        self.assertIsNone(self.checker.check("I like birthday parties.", "Yesterday, I went home."))
        self.assertIsNone(self.checker.check(source))

    def test_correct_forms_and_ambiguous_time_scopes_are_left_alone(self):
        texts = (
            "Yesterday, she went to school.",
            "Yesterday, I did not go to school.",
            "Yesterday, I was eating when she arrived.",
            "Yesterday, I could go home and eat dinner.",
            "Yesterday, I decided to go home.",
            "I have lived here since last year.",
            "Last year, I was a student, but now I work here.",
            "I like the cake that she baked yesterday.",
            "Yesterday, she said she likes coffee.",
            "I go to the shop where we met yesterday.",
            "The accident yesterday shows that we need better roads.",
            "Every weekend, we eat cake and sing songs.",
            "We eat breakfast now and sang songs yesterday.",
            'She wrote, "Yesterday, I go home."',
            "'Yesterday, I go home.'",
            "Did she go to school yesterday?",
            "Yesterday, I categorize the books.",  # Unknown inflection: do not guess.
        )
        for text in texts:
            with self.subTest(text=text):
                self.assertIsNone(self.checker.check(text))

    def test_merge_retains_independent_model_edits_and_overrides_wrong_present_form(self):
        source = "Yesterday, she go to school with two friend."
        finding = self.checker.check(source)
        self.assertIsNotNone(finding)
        self.assertEqual(finding.merge("Yesterday, she goes to school with two friends."),
                         "Yesterday, she went to school with two friends.")
        self.assertEqual(finding.merge("Yesterday, she went to school with two friends."),
                         "Yesterday, she went to school with two friends.")
        self.assertEqual(finding.merge("Yesterday, she walks to school with two friends."),
                         "Yesterday, she went to school with two friend.")

    def engine(self, correct):
        import spacy
        from inference import WritingEngine
        engine = WritingEngine.__new__(WritingEngine)
        engine.cefr = SimpleNamespace(classify=lambda text: "A2")
        engine.gec = SimpleNamespace(correct=correct)
        engine.nlp = spacy.blank("en")
        engine.nlp.add_pipe("sentencizer")
        engine.tense_checker = self.checker
        engine.lock = threading.Lock()
        return engine

    def test_email_full_flow_offsets_explanations_and_unchanged_layout(self):
        from inference import utf16_offset
        original = (
            "Hi Jack,\r\n\r\nThank you for your email. In my country, birthday are very important. "
            "Last weekend, I go to a restaurant with my friends. We eat a big cake and sang songs together. "
            "It was a wonderful day!\r\n\r\nWrite soon,\r\n\r\nNga")
        engine = self.engine(lambda text: text.replace("birthday are", "birthdays are"))
        expected = original.replace("birthday are", "birthdays are").replace("I go to", "I went to").replace("We eat", "We ate")
        result = engine.analyze(original, True)
        self.assertEqual(result["correctedText"], expected)
        self.assertEqual(len(result["errors"]), 3)
        self.assertEqual(result["gecCoverage"]["totalBodySentences"], 5)
        for error in result["errors"]:
            start = original.index(error["original"])
            self.assertEqual(error["sourceStart"], utf16_offset(original, start))
            self.assertEqual(error["sourceEnd"], utf16_offset(original, start + len(error["original"])))
        tense = [row for error in result["errors"] for row in error["explanations"] if row["category"] == "VERB:TENSE"]
        self.assertEqual([(row["original"], row["suggestion"]) for row in tense], [("go", "went"), ("eat", "ate")])
        self.assertTrue(all("Last weekend" in row["message"] for row in tense))
        self.assertEqual(result["provenance"]["guardVersion"], "gec-safety-v5")

    def test_previous_time_does_not_cross_a_paragraph_break(self):
        engine = self.engine(lambda text: text)
        text = "Last weekend, I went home.\r\n\r\nWe eat a big cake and sang songs together."
        self.assertEqual(engine.analyze(text, True)["correctedText"], text)


if __name__ == "__main__":
    unittest.main()
