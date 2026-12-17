import unittest
from collections import Counter
from train_qwen_dpo_extra_epoch import epoch_schedule, qualifies


class DpoExtraEpochTests(unittest.TestCase):
    def test_exactly_one_existing_weighted_pass(self):
        rows=[dict(group='Tense') for _ in range(48)]+[dict(group='preserve') for _ in range(16)]
        order=epoch_schedule(rows)
        self.assertEqual(len(order),96)
        self.assertEqual(set(order),set(range(64)))
        counts=Counter(order)
        self.assertTrue(all(counts[i]==(3 if i>=48 else 1) for i in range(64)))
        self.assertEqual(order,epoch_schedule(rows))

    def test_strict_gate_rejects_any_regression(self):
        baseline=dict(metrics=dict(precision=.4,recall=.55,f05=.42),no_edit_accuracy=73/128)
        good=dict(metrics=dict(precision=.41,recall=.55,f05=.43),no_edit_accuracy=73/128)
        self.assertTrue(qualifies(good,baseline))
        self.assertFalse(qualifies(baseline,baseline))
        for metric in ('precision','recall','f05'):
            bad=dict(metrics=dict(good['metrics']),no_edit_accuracy=good['no_edit_accuracy'])
            bad['metrics'][metric]=baseline['metrics'][metric]-.001
            self.assertFalse(qualifies(bad,baseline))
        self.assertFalse(qualifies(dict(metrics=good['metrics'],no_edit_accuracy=72/128),baseline))


if __name__ == '__main__':
    unittest.main()
