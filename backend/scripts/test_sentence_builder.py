"""Run: python -I backend/scripts/test_sentence_builder.py"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sentence_builder as sb  # noqa: E402

SUBJECTS = ['I', 'We', 'They', 'You', 'My parents', 'Our teachers', 'Lan and Minh', 'The students', 'My friends',
            'Their children', 'Your cousins', 'The doctors', 'These workers', 'Those girls', 'My neighbours', 'The boys']


def sentence(subject):
    en = f'{subject} have lived in this city for five years.'
    tokens = [[w, 'noun'] for w in sb.words(en)]
    return dict(en=en, vi='Họ đã sống ở thành phố này được năm năm.', accepted=[],
                tokens=tokens, chunks=[dict(en='have lived', vi='đã sống', role='verb'),
                                       dict(en='in this city', vi='ở thành phố này', role='adverbial')],
                words=[dict(en='live', vi='sống', pos='verb')], note='Hiện tại hoàn thành với for.')


class ValidateLesson(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, cls.points = sb.load_plan()

    def lesson(self, count=16):
        return dict(point='b1-present-perfect', lesson='for-since', sentences=[sentence(s) for s in SUBJECTS[:count]])

    def test_a_well_formed_lesson_passes(self):
        self.assertEqual([], sb.validate_lesson(self.lesson(), self.points, 'x'))

    def test_plan_covers_every_grammar_point_with_a_review_lesson(self):
        self.assertEqual(24, len(self.points))
        for point in self.points.values():
            self.assertTrue(point['lessons'][-1].get('review'), point['point'])

    def test_a_one_word_chunk_is_allowed(self):
        data = self.lesson()
        data['sentences'][0]['chunks'].insert(0, dict(en='I', vi='tôi', role='subject'))
        data['sentences'][0]['words'].append(dict(en='this city', vi='thành phố này', pos='noun'))
        self.assertEqual([], sb.validate_lesson(data, self.points, 'x'))
        data['sentences'][0]['words'].append(dict(en='live in this city', vi='x', pos='verb'))
        self.assertTrue(sb.validate_lesson(data, self.points, 'x'))

    def test_a_chunk_may_be_a_later_occurrence_of_its_words(self):
        data = self.lesson()
        en = 'If I had known, I would have come.'
        data['sentences'][0].update(en=en, tokens=[[w, 'noun'] for w in sb.words(en)], accepted=[],
                                    chunks=[dict(en='If I had known', vi='x', role='connector'), dict(en='I', vi='tôi', role='subject'),
                                            dict(en='would have come', vi='x', role='verb')])
        self.assertEqual([], sb.validate_lesson(data, self.points, 'x'))

    def test_rejections(self):
        cases = {
            'unknown point': lambda d: d.update(point='z9-nothing'),
            'not planned': lambda d: d.update(lesson='other'),
            'too few': lambda d: d.update(sentences=d['sentences'][:5]),
            'duplicate': lambda d: d['sentences'].__setitem__(1, copy.deepcopy(d['sentences'][0])),
            'tokens mismatch': lambda d: d['sentences'][0]['tokens'].pop(),
            'chunk not in sentence': lambda d: d['sentences'][0]['chunks'].__setitem__(0, dict(en='has lived', vi='x', role='verb')),
            'overlap': lambda d: d['sentences'][0]['chunks'].__setitem__(1, dict(en='lived in', vi='x', role='verb')),
            'bad role': lambda d: d['sentences'][0]['chunks'][0].update(role='topic'),
            'no diacritics': lambda d: d['sentences'][0].update(vi='Toi da song o day.'),
            'accepted repeats': lambda d: d['sentences'][0].update(accepted=['I have lived in this city for five years']),
            'curly quotes': lambda d: d['sentences'][0].update(en='I’ve lived in this city for five years.'),
        }
        for name, change in cases.items():
            data = self.lesson()
            if name == 'accepted repeats':
                data['sentences'][0] = sentence('I')
            change(data)
            self.assertTrue(sb.validate_lesson(data, self.points, 'x'), name)

    def test_words_match_the_api_rule(self):
        self.assertEqual(['Roy', "didn't", 'like', "girlfriend's", 'meals'], sb.words("Roy didn't like girlfriend's meals."))
        self.assertEqual(3, len(sb.words('Say good-bye — now!')))

    def test_reply_may_be_wrapped_in_a_code_fence(self):
        path = Path(sb.REPO / 'data' / 'test-reply.txt')
        path.parent.mkdir(exist_ok=True)
        path.write_text('Here you go:\n```json\n{"point": "a1-be", "lesson": "x", "sentences": []}\n```\n', encoding='utf-8')
        try:
            self.assertEqual('a1-be', sb.read_reply(path)['point'])
        finally:
            path.unlink()

    def test_prompt_names_the_lesson_and_the_schema(self):
        point = self.points['b1-present-perfect']
        text = sb.build_prompt(point, point['lessons'][0], {'sentencesPerLesson': 20})
        self.assertIn('Hiện tại hoàn thành: for, since', text)
        self.assertIn('"lesson": "for-since"', text)
        self.assertIn('exactly 20', text)


if __name__ == '__main__':
    unittest.main()
