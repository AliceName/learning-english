"""Scoring behavior independent of the acoustic checkpoint and training corpora."""
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np


class QualityTests(unittest.TestCase):
    def test_base_scorer_identity_survives_git_line_endings_but_detects_code_changes(self):
        from pronunciation_quality import source_digest
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/'rules.py'
            file.write_bytes(b'x = 1\n')
            lf = source_digest(file)
            windows = source_digest(file, crlf=True)
            file.write_bytes(b'x = 1\r\n')
            self.assertEqual(source_digest(file), lf)
            self.assertEqual(source_digest(file, crlf=True), windows)
            file.write_bytes(b'x = 2\n')
            self.assertNotEqual(source_digest(file), lf)

    def test_pooled_variants_support_a_correct_flap_and_allow_timing_jitter(self):
        from pronunciation_quality import features
        aligned = [dict(word_index=0, base_phone='T', start_frame=2, end_frame_exclusive=3)]
        probs = np.array([[.97, .01, .01, .01]] * 6)
        probs[4] = [.01, .04, .94, .01]
        row = features(aligned, np.log(probs), {'T': [1, 2]}, 0)[0]
        self.assertAlmostEqual(row['near'], .98)
        self.assertAlmostEqual(row['peak'], .02)
        self.assertLess(row['entropy'], .2)
        self.assertTrue(row['final'])

    def test_bad_input_cannot_make_nan_scores_or_reward_a_low_phone_average(self):
        from pronunciation_quality import sentence_score
        weights = [50, 10, 25]
        self.assertAlmostEqual(sentence_score([2, 2], .4, weights), 90)
        self.assertAlmostEqual(sentence_score([2, 1], .4, weights), 60)
        self.assertEqual(sentence_score([0, 1], 0, weights), 25)
        self.assertEqual(sentence_score([1, 0], 1, [60, 60, 60]), 0)
        for scores, acoustic in [([], 0), ([2.01], 0), ([1], float('nan'))]:
            with self.assertRaises(ValueError):
                sentence_score(scores, acoustic, weights)

    def test_suggestions_are_conservative_and_never_convert_retries_into_grades(self):
        from pronunciation_quality import apply_quality, DETECTOR_INPUTS
        model = dict(weights=[0.] * len(DETECTOR_INPUTS), bias=10., threshold=.9, sentence=[50, 10, 25])
        spans = [dict(word_index=i, base_phone=b, start_frame=i, end_frame_exclusive=i+1)
                 for i, b in enumerate(['D', 'D', 'D', 'AE', 'D'])]
        words = [{'reason': 'partial' if i == 1 else None, 'phones': [{'score': x}]} for i, x in enumerate([1.9, 2, 1, 2, 2])]
        lp = np.log(np.array([[.01, .05, .94]]*4 + [[.01, .98, .01]]))
        variants = {'D': [1], 'AE': [2]}
        self.assertIsNone(apply_quality(model, words, spans, lp, variants, 0, True))
        self.assertFalse(any('detectorReview' in w['phones'][0] for w in words))
        # A weak isolated substitution alone should not trigger a new cue.
        apply_quality(model, words, spans, lp, variants, 0, False)
        self.assertFalse(any('detectorReview' in w['phones'][0] for w in words))
        # Blank dominates, but a partial word, vowel, low score or clear variant stays protected.
        lp = np.log(np.array([[.94, .05, .01]]*4 + [[.01, .98, .01]]))
        value = apply_quality(model, words, spans, lp, variants, 0, False)
        self.assertIsNotNone(value)
        self.assertFalse(any('consonantReview' in w['phones'][0] for w in words))
        self.assertEqual([bool(w['phones'][0].get('detectorReview')) for w in words],
                         [True, False, False, False, False])
        self.assertEqual(words[0]['phones'][0]['score'], 1.9)
        words[0]['phones'][0] = {'score': 1.9, 'consonantReview': True}
        apply_quality(model, words, spans, lp, variants, 0, False)
        self.assertNotIn('detectorReview', words[0]['phones'][0])

    def test_loaded_model_rejects_bad_fingerprints_and_other_checkpoints(self):
        from pronunciation_quality import load_model
        path = Path(__file__).parent / 'configs' / 'quality-v1.json'
        doc = json.loads(path.read_text(encoding='utf8'))
        load_model(path, doc['base_version'])
        with self.assertRaises(ValueError):
            load_model(path, 'different-scorer')
        doc['weights'][0] += 1
        with tempfile.TemporaryDirectory() as tmp:
            changed = Path(tmp)/'changed.json'
            changed.write_text(json.dumps(doc), encoding='utf8')
            with self.assertRaises(ValueError):
                load_model(changed, doc['base_version'])


if __name__ == '__main__':
    unittest.main()
