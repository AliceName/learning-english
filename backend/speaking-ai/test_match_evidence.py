import unittest
import numpy as np

from engine import RecordingError, assess_recording_match


class PromptEvidenceTests(unittest.TestCase):
    def test_same_prompt_can_survive_dispersed_accent_variation(self):
        # HQTV, "Shall I carry you?" from the development split.
        expected = 'ʃ æ l aɪ k æ ɹ i j uː'.split()
        decoded = 'ʃ ɛ a k ʌ ɹ j ʉ'.split()
        ratio, warnings, issue = assess_recording_match(expected, decoded, 1.2, False)
        self.assertEqual(ratio, .6)
        self.assertIsNone(issue)
        self.assertTrue(warnings)
        self.assertEqual(assess_recording_match(expected, decoded, 1.2, True)[2]['code'], 'clipping')

    def test_alternate_tokens_do_not_rescue_a_short_wrong_word_or_unrelated_speech(self):
        self.assertEqual(assess_recording_match(['p', 'iː'], ['b', 'iː'], .6, False)[2]['code'], 'phoneme_mismatch')
        with self.assertRaises(RecordingError):
            assess_recording_match(['iː'] * 8, ['ɪ'] * 8, 1.2, False)
        with self.assertRaises(RecordingError):
            assess_recording_match(['a', 'b', 't'], [], 1, False)

    def test_exact_middle_alone_does_not_rescue_a_changed_sentence(self):
        expected = 'l ɪ l i k æ n s iː ð ə p æ n d ɐ'.split()
        decoded = 'w ɪ tʃ uː k æ n s iː ð æ k æ n j uː'.split()
        self.assertEqual(assess_recording_match(expected, decoded, 2, False)[2]['code'], 'phoneme_mismatch')

    def test_a_missing_phrase_at_either_edge_is_not_a_valid_high_score(self):
        prompt = 'k æ n j uː s iː ð ə l ɪ t əl k æ t'.split()
        for truncated in (prompt[5:], prompt[:-5]):
            with self.subTest(truncated=truncated):
                ratio, _, issue = assess_recording_match(prompt, truncated, 2, False)
                self.assertLessEqual(ratio, .4)
                self.assertEqual(issue['code'], 'phoneme_mismatch')


class ScoreEvidenceTests(unittest.TestCase):
    def adjusted(self, frame, *, other=None, base='D', partial=False, retry=False, raw=1.98, following=5):
        from match_evidence import limit_contradicted_scores
        p = np.tile([.99995, .00001, .00001, .00001, .00001, .00001], (7, 1))
        p[3] = frame
        if other is not None:
            p[5] = other
        spans = [{'base_phone': base, 'start_frame': 3, 'end_frame_exclusive': 4, 'word_index': 0, 'target_index': 1}]
        words = [{'reason': 'partial' if partial else None}]
        original = np.array([raw])
        value = limit_contradicted_scores(original, spans, words, np.log(p), {'D': [1, 2], 'V': [3], 'F': [5]},
                                           [4, 1, following], 0, retry)
        self.assertEqual(original[0], raw)
        return value[0]

    def test_strong_contradiction_limits_overconfident_phone_only(self):
        conflict = [.009, .0003, .0001, .9904, .0001, .0001]
        self.assertEqual(self.adjusted(conflict), 1.4)
        self.assertEqual(self.adjusted(conflict, raw=.7), .7)
        self.assertEqual(self.adjusted(conflict, base='AH'), 1.98)
        self.assertEqual(self.adjusted(conflict, retry=True), 1.98)
        self.assertEqual(self.adjusted(conflict, partial=True), 1.98)
        self.assertEqual(self.adjusted(conflict, following=3), 1.98)

    def test_variants_timing_uncertainty_and_weak_alternatives_are_protected(self):
        conflict = [.009, .0003, .0001, .9904, .0001, .0001]
        self.assertEqual(self.adjusted(conflict, other=[.01, .00001, .98, .009, .00009, .0009]), 1.98)
        self.assertEqual(self.adjusted([.599, .0004, .0003, .4, .0002, .0001]), 1.98)
        self.assertEqual(self.adjusted([.009, .004, .0001, .9867, .0001, .0001]), 1.98)
        self.assertEqual(self.adjusted([.9999, .00001, .00001, .00006, .00001, .00001],
                                       other=[.999, .0002, .0002, .0003, .0002, .0001]), 1.98)
        self.assertEqual(self.adjusted([.9999, .00001, .00001, .00006, .00001, .00001]), 1.4)
