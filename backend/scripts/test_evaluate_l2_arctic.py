import unittest

import evaluate_l2_arctic as evaluation


class ArcticTests(unittest.TestCase):
    def test_manual_labels_stay_with_their_word_including_deletions_but_no_insertions(self):
        grid = '''item [1]:
            name = "words"
            intervals: size = 2
            intervals [1]:
                xmin = 0
                xmax = 1
                text = "see"
            intervals [2]:
                xmin = 1
                xmax = 2
                text = "see"
            item [2]:
            name = "phones"
            intervals: size = 5
            intervals [1]:
                xmin = 0
                xmax = 0.4
                text = "S"
            intervals [2]:
                xmin = 0.4
                xmax = 1
                text = "IY1,IH,s "
            intervals [3]:
                xmin = 1
                xmax = 1.2
                text = "sil,AH,a"
            intervals [4]:
                xmin = 1.2
                xmax = 1.3
                text = "S,sil,d"
            intervals [5]:
                xmin = 1.3
                xmax = 2
                text = "IY0"
            item [3]:
                name = ""
                intervals: size = 0'''
        self.assertEqual(evaluation.manual_words(grid),
                         [('see', [('S', False), ('IY', True)]), ('see', [('S', True), ('IY', False)])])
        with self.assertRaises(ValueError):
            evaluation.manual_words(grid.replace('intervals: size = 5', 'intervals: size = 7'))

    def test_comparison_requires_matching_sequences_and_ignores_ineligible_retry_words(self):
        word = {'text': 'See', 'reason': None, 'phones': [
            {'sourcePhone': 'S', 'score': 1.9, 'consonantReview': True}, {'sourcePhone': 'IY1', 'score': 1.4}]}
        labels = [('see', [('S', True), ('IY', False)])]
        info = {'feedbackMode': 'normal', 'reviewThreshold': 1.5}
        result = {'words': [word], 'interpretation': info}
        self.assertEqual(evaluation.positions(result, labels), {(0, 0): (True, True), (0, 1): (False, True)})
        self.assertFalse(evaluation.positions(result, [('see', [('S', True), ('IH', False)])]))
        self.assertFalse(evaluation.positions(result, [('sea', labels[0][1])]))
        self.assertFalse(evaluation.positions({**result, 'words': [{**word, 'reason': 'partial'}]}, labels))
        info['feedbackMode'] = 'record_again'
        self.assertFalse(evaluation.positions(result, labels))

    def test_extra_alerts_report_misses_and_false_positives_separately(self):
        metrics = evaluation.metrics([(True, True), (True, False), (True, False), (False, True), (False, False)])
        self.assertEqual(metrics['tp'], 1)
        self.assertEqual(metrics['fp'], 1)
        self.assertEqual(metrics['fn'], 2)
        self.assertAlmostEqual(metrics['precision'], .5)
        self.assertAlmostEqual(metrics['recall'], 1/3, places=4)
        self.assertIsNone(evaluation.metrics([])['precision'])

    def test_conditional_sample_of_extra_cues_cannot_estimate_recall(self):
        self.assertEqual(evaluation.extra_cue_stats([True, False, True, True]),
                         {'count': 4, 'matched': 3, 'unmatched': 1, 'precision': .75})
        self.assertIsNone(evaluation.extra_cue_stats([])['precision'])


if __name__ == '__main__':
    unittest.main()
