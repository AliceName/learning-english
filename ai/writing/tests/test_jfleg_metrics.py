from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jfleg_metrics import corpus_gleu, sentence_stats


class JflegMetricTests(unittest.TestCase):
    def test_perfect_correction_and_copying_an_entirely_wrong_source(self):
        source = 'bad source words remain here'.split()
        target = 'the corrected sentence reads well'.split()
        self.assertEqual(corpus_gleu([source], [target], [[target]*4])['gleu'], 1)
        self.assertEqual(corpus_gleu([source], [source], [[target]*4])['gleu'], 0)

    def test_correct_original_is_not_penalized(self):
        text = 'this sentence is already correct'.split()
        self.assertEqual(corpus_gleu([text], [text], [[text]*4])['gleu'], 1)

    def test_source_penalty_is_type_based_not_counter_subtraction(self):
        # An extra occurrence of a shared ngram type must NOT be a source penalty.
        stats = sentence_stats(['a','a','b','c'], ['a','b','c','d'], ['a','b','c','d'])
        self.assertEqual(stats[2], 4)

    def test_sampling_is_repeatable_and_does_not_change_global_random_state(self):
        source = 'this example contains a mistake'.split()
        refs = ['this example contains no mistake'.split(), 'the example is now entirely correct'.split()]
        random.seed(731)
        state = random.getstate()
        first = corpus_gleu([source], [refs[0]], [refs], iterations=20)
        self.assertEqual(first, corpus_gleu([source], [refs[0]], [refs], iterations=20))
        self.assertEqual(random.getstate(), state)
        self.assertGreaterEqual(first['gleu'], 0)
        self.assertLessEqual(first['gleu'], 1)

    def test_alignment_and_missing_references_are_rejected(self):
        for args in (([],[],[]), ([['a']],[],[[['a']]]), ([['a']],[['a']],[[]])):
            with self.assertRaises(ValueError): corpus_gleu(*args)


if __name__ == '__main__': unittest.main()
