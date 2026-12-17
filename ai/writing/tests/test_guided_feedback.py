"""Synthetic checks for the isolated guided practice page and scoring policy."""
from types import SimpleNamespace
from unittest import TestCase
from threading import Lock

from benchmark_guided_preview import check_groups, check_result, replay_keys, response_keys, score_live
from guided_groups import feedback_groups
from evaluate_guided_feedback import evaluate
from guided_feedback import Focus, expose, focus, prioritize
from inference import EngineBusyError, InputBudgetError
from writing_guided_preview import GuidedEngine


class GuidedTests(TestCase):
    def test_pages_preserve_priority_without_dropping_or_repeating_sentences(self):
        self.assertEqual(feedback_groups([None]),[])
        items=[Focus(i,(0,1,"word"),"SPELL",p,i==5)
               for i,p in enumerate((.38,.52,.8,.98,.9,.92,.44,.78))]
        groups=feedback_groups([None,*items])
        self.assertEqual(groups[0],prioritize(items))
        self.assertEqual([[t.index for t in group] for group in groups],[[3,4,5],[1,2,7],[0,6]])
        self.assertEqual(feedback_groups(items[:3]),[items[:3]])

    def test_browser_contract_rejects_empty_duplicate_or_overlapping_groups(self):
        def hint(start):
            return dict(mode="review",message="review",start=start,end=start+2)
        first=[hint(3),hint(6),hint(9)]
        text="aa bb cc dd"
        def check(initial,extras):
            return check_groups(text,dict(feedback=initial,moreFeedback=extras,
                                          coverage=dict(checked=4,total=4)))
        self.assertEqual(check([],[]),[[]])
        self.assertEqual(check(first,[[hint(0)]]),[first,[hint(0)]])
        for primary,additional in ((first,[[]]),(first,[[hint(3)]]),(first,[[hint(4)]]),
                                   (first[:2],[[hint(0)]]),(first,[[dict(hint(0),suggestion="x")]])):
            with self.assertRaises(AssertionError):
                check(primary,additional)

    @staticmethod
    def sample(old="freind", value="friend", probability=.9):
        return dict(words=["My",old],source="My "+old,approved="My "+value,status="ok",
                    base=[[1,2,"R:SPELL",value]],proposals=[[1,2,value,probability,1]])

    def choose(self, row):
        return focus(0,row,{(a,b,v) for a,b,_,v in row["base"]},.35)

    def test_only_scored_and_approved_edits_after_veto(self):
        r=self.sample()
        self.assertIsNone(focus(0,r,[],.35))
        self.assertIsNone(self.choose(dict(r,status="over_budget")))
        self.assertIsNone(self.choose(dict(r,proposals=[])))
        self.assertIsNone(self.choose(dict(r,proposals=[[1,2,"friends",.99,1]])))
        for p in (.349,1.1,float("nan")):
            self.assertIsNone(self.choose(self.sample(probability=p)))
        self.assertFalse(self.choose(self.sample(probability=.35)).direct)
        self.assertFalse(self.choose(self.sample(probability=.899)).direct)
        self.assertTrue(self.choose(r).direct)

    def test_no_direct_change_to_name_number_or_deletion(self):
        for old,v in (("Paris","London"),("10","20"),("the",""),("tall","very tall")):
            self.assertFalse(self.choose(self.sample(old,v)).direct)
        for old,v in (("not",""),("no","yes"),("often","never")):
            self.assertIsNone(self.choose(self.sample(old,v)))

    def test_prioritize_three_then_restore_reading_order(self):
        def item(i,p,direct):
            return Focus(i,(0,1,"test"),"SPELL",p,direct)
        selected=prioritize([item(0,.92,False),None,item(2,.95,False),
                             item(3,.9,True),item(4,.99,False)])
        self.assertEqual([i.index for i in selected],[2,3,4])

    def test_hint_contains_no_proposed_answer(self):
        h=expose(self.choose(self.sample(probability=.89)),"My freind",0,9,[])
        self.assertEqual(set(h),{"mode","start","end","message"})
        self.assertEqual(h["mode"],"review")
        self.assertNotIn("friend",h["message"])

    def test_offsets_are_utf16_and_select_correct_occurrence(self):
        s="🙂 freind freind"
        item=Focus(0,(2,3,"friend"),"SPELL",.93,True)
        h=expose(item,s,3,19,[None,None,SimpleNamespace(text="freind",idx=9)])
        self.assertEqual((h["targetStart"],h["targetEnd"]),(13,19))
        result=dict(feedback=[h],coverage=dict(checked=1,total=1))
        check_result("Hi "+s,result)
        with self.assertRaises(AssertionError):
            check_result("Hi "+s,dict(result,correctedText=s))
        with self.assertRaisesRegex(ValueError,"Token drift"):
            expose(item,s,3,19,[None,None,SimpleNamespace(text="freind",idx=8)])

    def test_evaluation_retains_hidden_sentences_and_clean_denominator(self):
        edit={(1,2,"friend")}
        samples=[("A",self.sample(probability=p),edit,False,edit) for p in (.91,.92,.95,.99)]
        samples+=[("B",self.sample(probability=.59),edit,True,set()),
                  ("C",self.sample(),set(),False,edit)]
        score=evaluate(samples,.35)
        self.assertEqual(score["visible"]["essays_with_feedback"],2)
        self.assertEqual(score["flagged_sentence"]["recall"],3/5)
        self.assertEqual(score["uncapped_sentence"]["recall"],4/5)
        self.assertEqual(score["review_sentence_precision"],0)
        self.assertEqual(score["direct_clean_rate"],0)

    def test_replay_comparison_checks_hint_and_target(self):
        sample=self.sample()
        ref=replay_keys([("A",sample,{(1,2,"friend")},False,set())],.35)["A"]
        s="My  freind"
        tip=expose(self.choose(sample),s,0,len(s),[None,SimpleNamespace(text="freind",idx=4)])
        self.assertEqual(response_keys(s,dict(feedback=[tip])),ref)
        for change in (dict(suggestion="friends"),dict(message="other"),dict(targetStart=1)):
            self.assertNotEqual(response_keys(s,dict(feedback=[dict(tip,**change)])),ref)

    def test_rejection_releases_mutex_and_overlap_does_not_steal_it(self):
        def reject(*args,**kwargs):
            raise InputBudgetError("short")
        engine=GuidedEngine.__new__(GuidedEngine)
        engine.mutex=Lock()
        engine.engine=SimpleNamespace(analyze=reject)
        with self.assertRaises(InputBudgetError):
            engine.analyze("Two words.","")
        self.assertFalse(engine.mutex.locked())
        with engine.mutex:
            with self.assertRaises(EngineBusyError):
                engine.analyze("One two three four five.","")
            self.assertTrue(engine.mutex.locked())

    def test_live_score_counts_only_annotated_spans(self):
        refs=[("A",self.sample(),set(),False,{(1,2,"friend")}),
              ("A",self.sample("cat","cats"),set(),True,set())]
        s="My freind My cat tail"
        def review(start,end):
            return dict(mode="review",start=start,end=end)
        def direct(start,end,value):
            return dict(mode="suggest",targetStart=start,targetEnd=end,suggestion=value)
        tips=[review(0,9),review(10,16),review(0,16),review(17,21),
              direct(3,9,"friend"),direct(13,16,"cats"),direct(17,21,"tails")]
        self.assertEqual(dict(score_live(s,dict(feedback=tips),refs)),
                         dict(review_error=1,review_clean=1,review_merged=1,review_unaligned=1,
                              direct_hit=1,direct_miss=1,direct_on_clean=1,direct_unaligned=1))
