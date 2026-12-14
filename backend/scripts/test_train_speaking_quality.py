import unittest
import numpy as np


class TrainingTests(unittest.TestCase):
    def test_learner_finds_signal_and_keeps_speakers_separate(self):
        from train_speaking_quality import fit_detector
        # Each training speaker has positives and negatives. Their samples must
        # never be used to predict their own labels during threshold selection.
        x = np.array([[0.], [1.], [0.], [1.]] * 6)
        y = np.array([0, 1, 0, 1] * 6)
        group = np.array(['A', 'A', 'B', 'B'] * 6)
        model, held = fit_detector(x, y, group)
        self.assertTrue((held[y == 1] > held[y == 0]).all())
        self.assertGreater(model['weights'][0], 0)
        _, inverted = fit_detector(x, np.where(group == 'A', 1-y, y), group)
        np.testing.assert_allclose(inverted[group == 'A'], held[group == 'A'])
        with self.assertRaises(ValueError):
            fit_detector(x, y, np.repeat('A', len(x)))

    def test_monotone_sentence_fit_tracks_the_expert_rubric(self):
        from train_speaking_quality import fit_sentence
        x = np.eye(6)
        weights = fit_sentence(x, np.array([90, 95, 85, 80, 75, 78]))
        np.testing.assert_allclose(weights, [10, 5, 15, 20, 25, 22], atol=.01)
        with self.assertRaises(ValueError):
            fit_sentence(x, np.repeat(120., 6))

    def test_no_test_samples_allowed_in_fitting(self):
        from train_speaking_quality import check_split
        for name in ('so-test', 'THV', 'TLV', 'other'):
            with self.assertRaises(ValueError):
                check_split(name)

    def test_threshold_excludes_existing_cues_and_limits_extra_false_alerts(self):
        from train_speaking_quality import select_threshold
        # Twenty real added detections, plus lower-confidence false alarms.
        risks = np.array([.91]*20 + [.79]*6)
        labels = np.array([1]*20 + [0]*6)
        good = np.array([.85]*2 + [.4]*98)
        choice = select_threshold(risks, labels, good)
        self.assertGreater(choice, .85)
        self.assertLessEqual(choice, .91)
        with self.assertRaises(ValueError):
            select_threshold(risks, 1-labels, good)
