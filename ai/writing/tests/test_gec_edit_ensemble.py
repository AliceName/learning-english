"""Source-coordinate edit invariants; no model download or GPU needed."""
import unittest
from gec_edit_ensemble import apply,choose,conflict,features,identity,union

def edit(start,end,a,b,replacement,tokens=None):
    return dict(start=start,end=end,char_start=a,char_end=b,replacement=replacement,tokens=tokens or replacement.split(),
                original='',error_type='R:OTHER',origins=['qwen'])

class EnsembleTest(unittest.TestCase):
    def test_replacements_use_original_offsets_and_preserve_email_lines(self):
        s='Hi Bo,\n\nI has two cat.\n\nCheers,\nAn'
        a=s.index('has');b=s.index('cat')
        es=[edit(4,5,a,a+3,'have'),edit(6,7,b,b+3,'cats')]
        self.assertEqual(apply(s,es),'Hi Bo,\n\nI have two cats.\n\nCheers,\nAn')
    def test_insert_article_and_delete_extra_word(self):
        self.assertEqual(apply('I am student.',[edit(2,2,5,5,'a')]),'I am a student.')
        self.assertEqual(apply('We go to home.',[edit(2,3,6,8,'')]),'We go home.')
    def test_reject_overlap_and_same_position_insertions(self):
        a=edit(1,3,2,7,'x');b=edit(2,4,4,9,'y');c=edit(1,1,2,2,'a')
        self.assertTrue(conflict(a,b));self.assertTrue(conflict(c,a));self.assertTrue(conflict(c,c))
        chosen,rejected=choose([a,b],[.8,.9],.5)
        self.assertEqual(chosen[0]['replacement'],'y');self.assertEqual(len(rejected),1)
        with self.assertRaises(ValueError):apply('0123456789',[a,b])
    def test_threshold_and_no_edit_fallback(self):
        chosen,_=choose([edit(0,1,0,1,'X')],[.1],.8)
        self.assertEqual(apply('A sentence.',chosen),'A sentence.')
    def test_features_do_not_use_reference_or_label(self):
        e=edit(1,2,2,5,'have');e['original']='has';e['reference']='LEAK';e['label']=1
        f=features('I has tea.',e)
        self.assertNotIn('reference',f);self.assertNotIn('label',f);self.assertNotIn('LEAK',str(f))

class ErrantCompositionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import errant
        cls.annotator=errant.load('en')
    def test_roundtrip_contractions_articles_and_deletion(self):
        from gec_edit_ensemble import extract
        cases=[("We'll arrive soon.",'We will arrive soon.'),('I do not agree.',"I don't agree."),
               ('I am student.','I am a student.'),('She go home.','She goes home.'),('We go to home.','We go home.')]
        for source,target in cases:
            with self.subTest(source=source):
                result=apply(source,extract(self.annotator,source,target,'qwen'))
                self.assertEqual([t.text for t in self.annotator.parse(result,tokenise=True)],
                                 [t.text for t in self.annotator.parse(target,tokenise=True)])
    def test_agreement_is_same_source_span_and_replacement(self):
        edits=union(self.annotator,'She go home.',{'qwen':'She goes home.','byt5':'She goes home.'})
        self.assertEqual(len(edits),1);self.assertEqual(set(edits[0]['origins']),{'qwen','byt5'})

if __name__=='__main__':unittest.main()
