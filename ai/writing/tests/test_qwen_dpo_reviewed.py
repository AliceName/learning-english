import math
import unittest
from collections import Counter
from train_qwen_dpo_reviewed import epoch_schedule,qualifies


class ReviewedDpoTests(unittest.TestCase):
    def test_one_weighted_epoch_and_partial_last_accumulation(self):
        rows=[dict(group='correction') for _ in range(101)]+[dict(group='preserve') for _ in range(34)]
        order=epoch_schedule(rows)
        counts=Counter(order)
        self.assertEqual(len(order),203)
        self.assertEqual(set(order),set(range(135)))
        self.assertTrue(all(counts[i]==(3 if i>=101 else 1) for i in range(135)))
        self.assertEqual(math.ceil(len(order)/4),51)
        self.assertEqual(len(order[50*4:51*4]),3)
        self.assertEqual([math.ceil(51*f/4) for f in (1,2,3,4)],[13,26,39,51])

    def test_improving_parent_alone_does_not_beat_latest_incumbent(self):
        parent=dict(metrics=dict(precision=200/511,recall=200/359,f05=1000/2403),no_edit_accuracy=73/128)
        incumbent=dict(metrics=dict(precision=201/512,recall=201/359,f05=1005/2407),no_edit_accuracy=73/128)
        self.assertTrue(qualifies(incumbent,parent))
        self.assertFalse(qualifies(incumbent,incumbent))
        stronger=dict(metrics=dict(precision=.40,recall=.57,f05=.43),no_edit_accuracy=73/128)
        self.assertTrue(qualifies(stronger,incumbent))
        stronger['no_edit_accuracy']=72/128
        self.assertFalse(qualifies(stronger,incumbent))


if __name__=='__main__':unittest.main()
