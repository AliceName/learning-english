"""Build a versioned precision experiment; audit dev but never train on it."""
import json
import random
import re
import unicodedata
import hashlib
from pathlib import Path
from collections import Counter
from train_qwen_gec import ROOT, TRAIN, DEV, EXPECTED, sha, write

PARENT = ROOT/'artifacts/qwen-gec-1p5b-e2-pilot-20261211-r2'
REPORT = ROOT.parent.parent/'reports/qwen-gec-precision-20261212'
OUT = ROOT/'.cache/prepared/qwen-gec-precision-20261212-v3'

# Author-reviewed, synthetic minimal-edit pairs. No sentences copied from dev.
PAIRS = [
('Tense','Last Monday, the courier leave a parcel beside the gate.','Last Monday, the courier left a parcel beside the gate.'),
('Tense','Yesterday afternoon, Rosa buys a ticket for the exhibition.','Yesterday afternoon, Rosa bought a ticket for the exhibition.'),
('Tense','Last winter, our pipes freeze during the storm.','Last winter, our pipes froze during the storm.'),
('Tense','The alarm ring at six yesterday morning.','The alarm rang at six yesterday morning.'),
('Tense','Two days ago, the council approves the new bridge.','Two days ago, the council approved the new bridge.'),
('Tense','Last night, the goalkeeper catch the ball with one hand.','Last night, the goalkeeper caught the ball with one hand.'),
('Tense','Yesterday, I choose the smaller suitcase. Then I packed my clothes.','Yesterday, I chose the smaller suitcase. Then I packed my clothes.'),
('Tense','The lights went out last night. We light a candle and waited.','The lights went out last night. We lit a candle and waited.'),
('SVA','Each passenger receive a numbered card.','Each passenger receives a numbered card.'),
('SVA','Those blue containers belongs to the laboratory.','Those blue containers belong to the laboratory.'),
('SVA','The list of ingredients include fresh ginger.','The list of ingredients includes fresh ginger.'),
('SVA','Our neighbours keeps bees behind their garage.','Our neighbours keep bees behind their garage.'),
('SVA','Every one of these keys fit the cupboard.','Every one of these keys fits the cupboard.'),
('SVA','The river near these farms flood every spring.','The river near these farms floods every spring.'),
('SVA','This machine and that printer requires separate cables.','This machine and that printer require separate cables.'),
('SVA','A pair of leather gloves were lying on the bench.','A pair of leather gloves was lying on the bench.'),
('Preposition','The committee consists from five volunteers.','The committee consists of five volunteers.'),
('Preposition','The child apologised with breaking the vase.','The child apologised for breaking the vase.'),
('Preposition','We are waiting the replacement battery.','We are waiting for the replacement battery.'),
('Preposition','Please listen the safety announcement.','Please listen to the safety announcement.'),
('Preposition','The rescue team succeeded to locating the hikers.','The rescue team succeeded in locating the hikers.'),
('Preposition','You can rely of this thermometer.','You can rely on this thermometer.'),
('Preposition','We thanked the driver to returning our luggage.','We thanked the driver for returning our luggage.'),
('Preposition','The technician is familiar of this control panel.','The technician is familiar with this control panel.'),
('Article','We spotted owl above the empty barn.','We spotted an owl above the empty barn.'),
('Article','Marta is an skilled carpenter.','Marta is a skilled carpenter.'),
('Article','I borrowed a umbrella from reception.','I borrowed an umbrella from reception.'),
('Article','Please pass me a orange.','Please pass me an orange.'),
('Article','She gave me an useful map of the harbour.','She gave me a useful map of the harbour.'),
('Article','There is an university near this railway station.','There is a university near this railway station.'),
('Article','They rented small cabin beside the lake.','They rented a small cabin beside the lake.'),
('Article','He waited for an hour and half.','He waited for an hour and a half.'),
('Verb Form','The workers avoided touch the exposed wire.','The workers avoided touching the exposed wire.'),
('Verb Form','We decided repairing the fence ourselves.','We decided to repair the fence ourselves.'),
('Verb Form','The tutor made us to repeat the exercise.','The tutor made us repeat the exercise.'),
('Verb Form','Please let the paint to dry overnight.','Please let the paint dry overnight.'),
('Verb Form','She enjoys to solve difficult puzzles.','She enjoys solving difficult puzzles.'),
('Verb Form','Remember to locking the storage room tonight.','Remember to lock the storage room tonight.'),
('Verb Form','They insisted on inspect the damaged roof.','They insisted on inspecting the damaged roof.'),
('Verb Form','The guide suggested take a different path.','The guide suggested taking a different path.'),
('Plural','There are three empty shelf in the pantry.','There are three empty shelves in the pantry.'),
('Plural','Several child were drawing on the pavement.','Several children were drawing on the pavement.'),
('Plural','Both ox were resting beneath the tree.','Both oxen were resting beneath the tree.'),
('Plural','We counted six mouse near the grain store.','We counted six mice near the grain store.'),
('Plural','The museum displays two ancient tooth.','The museum displays two ancient teeth.'),
('Plural','Five woman joined the expedition in June.','Five women joined the expedition in June.'),
('Plural','The mechanic replaced four damaged wheel.','The mechanic replaced four damaged wheels.'),
('Plural','Many visitor arrived before the gallery opened.','Many visitors arrived before the gallery opened.'),
]
KEEP = [
    'The orchestra gave a splendid concert on Saturday.',
    'Please leave the red folder beside the telephone.',
    'Our flat is above a bakery in the town centre.',
    'The children practise the violin after lunch.',
    'We organise a neighbourhood clean-up every autumn.',
    'She prefers tea without sugar.',
    'I have already checked every measurement.',
    'You need not reserve a seat for the lecture.',
    'The soup tastes lovely, too.',
    'The youngest climber was absolutely delighted.',
    'The firm manufactures steel components for ships.',
    'Public money should be spent carefully.',
    'There is little traffic on this lane after midnight.',
    'The architect has designed three libraries so far.',
    'Yesterday, the band played outside. Today, they are rehearsing indoors.',
    'The inspector arrived yesterday. She had checked the documents before the visit.',
    'I was reading in the kitchen when the doorbell rang.',
    'The exhibition opened in March and is still open.',
    'After I finished the report, I emailed it to the editor.',
    'I will phone you if the replacement arrives tomorrow.',
    'If I knew the code, I would unlock the cabinet.',
    'Has the delivery not arrived yet?',
    'Surely we can find a better solution?',
    'I think that the second proposal deserves consideration.',
    'I think the second proposal deserves consideration.',
    'Dear Professor Evans,\n\nThank you for sending the reading list. I will review it this afternoon.\n\nYours sincerely,\nPetra',
    'Hi Leo,\n\nThe tickets arrived this morning. Shall we meet outside the theatre at seven?\n\nCheers,\nOmar',
    'A flock of geese was flying over the valley.',
    'The pilot and the engineer are discussing the weather.',
    'I am accustomed to working with delicate instruments.',
    'The meeting will take place on Thursday at noon.',
    'No one is obliged to answer this question.',
]

# These are judgments about isolated dev examples, not replacement gold labels.
AUDIT = [
('unnecessary_rewrite','over/about and consortiums/consortia are valid alternatives.'),
('context_needed','business may describe commerce or a particular business; article depends on meaning.'),
('meaning_or_context_risk','Conditional tense and unity/union are changed without resolving context.'),
('mixed_source_error_and_rewrite','work/worker is a likely source error; tip at/for lunch is a separate change.'),
('unnecessary_rewrite','rugged may be a metaphor; stronger changes lexical choice.'),
('mixed_source_error_and_rewrite','Source has a comma splice; additional so-that wording is a separate rewrite.'),
('context_needed','Fragment depends on preceding discourse; progressive/simple both possible.'),
('context_needed','A collective performance is possible; plural is not compulsory.'),
('source_label_suspect','Source likely lacks an article and has awkward adjective coordination.'),
('unnecessary_rewrite','played in teams is acceptable; extra prepositions change wording.'),
('meaning_or_context_risk','Changing singular accidents/diseases changes scope.'),
('mixed_source_error_and_rewrite','amount of hours may need correction; changing past to present is unjustified.'),
('meaning_or_context_risk','Present/perfect choice depends on time frame.'),
('context_needed','Article before Duomo depends on naming convention; Milano is a local name.'),
('mixed_source_error_and_rewrite','The-ve is malformed; expansion plus both is beyond the minimum.'),
('unnecessary_rewrite','newborn girl and newborn daughter are both grammatical.'),
('unnecessary_rewrite','have not/havent is an optional contraction.'),
('meaning_or_context_risk','Past perfect needs an appropriate past reference point.'),
('meaning_or_context_risk','not even born does not mean never been born.'),
('meaning_or_context_risk','Singular mental effect can describe an aggregate.'),
('unnecessary_rewrite','for discussion/to discuss things are both possible.'),
('unnecessary_rewrite','70s/1970s is an expansion, not a compulsory grammar edit.'),
('source_label_suspect','divided into zones is the conventional construction.'),
('unnecessary_rewrite','Optional that complementizer.'),
('unnecessary_rewrite','rapid reaction force is established terminology.'),
('meaning_or_context_risk','Rewrites a yes/no question as a what question.'),
('meaning_or_context_risk','Adding should changes the proposition.'),
('meaning_or_context_risk','Original slogan is grammatical; replacement loses the core meaning.'),
('unnecessary_rewrite','British practise and US practice are valid dialect variants.'),
('source_label_suspect','at their hands is the expected idiom, but needs meaning/context review.'),
('context_needed','Past event with future consequence is possible; do not force present.'),
('context_needed','our life can express a shared life; plural is not always compulsory.'),
('unnecessary_rewrite','make great pets is grammatical.'),
('format_only','Space before punctuation removed; not evidence of grammar correction failure.'),
('context_needed','Comma before though can be optional depending on discourse.'),
('format_only','Comma after otherwise is a punctuation choice in this sentence.'),
('unnecessary_rewrite','spiraling circle is lexical/metaphorical; no compulsory grammar change.'),
('unnecessary_rewrite','do feel and ethically incorrect are grammatical.'),
('source_label_suspect','last 0 years is anomalous; few invents unspecified information.'),
('mixed_source_error_and_rewrite','Source semicolon leaves a fragment; tense change is a separate context choice.'),
('context_needed','Definite young people can refer to an identified group.'),
('format_only','Literal escaped apostrophe normalized; source encoding issue.'),
('meaning_or_context_risk','Present it is with past had to do can be valid.'),
('context_needed','Past simple may need context; progressive/plural is not uniquely required.'),
('meaning_or_context_risk','Negative declarative question can be valid; replacement removes negative orientation.'),
('unnecessary_rewrite','more than happy is grammatical and carries stronger meaning.'),
('meaning_or_context_risk','like to and want to express different conditions.'),
('meaning_or_context_risk','Bring/take depends on direction and context.'),
('source_label_suspect','Lowercase l likely intended to be pronoun I.'),
('unnecessary_rewrite','Capitalizing this after a comma is not required and may introduce an error.'),
('unnecessary_rewrite','cars owners possessive is possible; when driving is grammatical.'),
('source_label_suspect','Surname capitalization likely needs correction; name/signature context matters.'),
('unnecessary_rewrite','in their lifetime is grammatical.'),
('unnecessary_rewrite','little/small is a lexical preference.'),
('context_needed','pages from a book is valid when referring to selected passages.'),
('unnecessary_rewrite','Rewording does not resolve the abstract collocation circumstances.'),
('unnecessary_rewrite','First/Firstly are alternatives.'),
('meaning_or_context_risk','May be a signature block; new sentence invents a relationship.'),
('context_needed','Singular ability may refer to an aggregate skill.'),
('meaning_or_context_risk','Present main clause with a past embedded event is grammatical.'),
('unnecessary_rewrite','price/cost and a/one changes wording without a compulsory fix.'),
('context_needed','any and at the moment are plausible improvements but meaning and dialect matter.'),
('format_only','Removes quotation marks that can be intentional.'),
('unnecessary_rewrite','too/also are grammatical alternatives.'),
]

def key(s):
    s=unicodedata.normalize('NFKC',s).replace('’',"'").replace('‘',"'").casefold()
    return hashlib.sha256(''.join(s.split()).encode()).hexdigest()

def main():
    assert len(PAIRS)==48 and len(AUDIT)==64
    assert sha(TRAIN)==EXPECTED['train'] and sha(DEV)==EXPECTED['dev']
    REPORT.mkdir(parents=True,exist_ok=True);OUT.mkdir(parents=True,exist_ok=False)
    predictions=json.loads((PARENT/'finetuned-evaluation/predictions.json').read_text(encoding='utf-8'))
    changed=[x for x in predictions if x['source']==x['reference'] and x['prediction']!=' '.join(x['source'].split())]
    audit=[dict(case=i+1,**x,decision=d,note=n,reviewer='Codex linguistic review; not independently expert validated') for i,(x,(d,n)) in enumerate(zip(changed,AUDIT,strict=True))]
    write(REPORT/'dev-64-review.json',audit)
    # The existing protected keys cover dev/test sources and references.
    protected_file=DEV.parent/'protected-evaluation-keys.txt'
    protected=set(protected_file.read_text(encoding='utf-8').splitlines())
    protected.update(key(r['source']) for r in predictions)
    protected.update(key(r['reference']) for r in predictions)
    additions=[]
    for i,(group,source,target) in enumerate(PAIRS):
        for kind,s,t in [('correction',source,target),('no_error',target,target)]:
            from prepare_clang8 import exclusion_keys
            protected_bytes={bytes.fromhex(x) for x in protected}
            assert not (exclusion_keys(s) | exclusion_keys(t)) & protected_bytes,'Evaluation overlap'
            assert key(s) not in protected and key(t) not in protected,'Evaluation overlap'
            additions.append(dict(id=f'precision-curated:{i}:{kind}',text=s,corrected_text=t,group=group,
                                  kind=kind,provenance='agent_authored_and_reviewed_synthetic_not_human_gold'))
    for i,s in enumerate(KEEP):
        assert key(s) not in protected and not exclusion_keys(s) & protected_bytes
        additions.append(dict(id=f'precision-keep:{i}',text=s,corrected_text=s,group='preserve_meaning_style_dialect',
                              kind='no_error',provenance='agent_authored_and_reviewed_synthetic_not_human_gold'))
    original=[json.loads(l) for l in TRAIN.read_text(encoding='utf-8').splitlines()]
    selected=random.Random(20261212).sample(original,3072)
    # Same replay data in both branches. Candidate changes only the curated mixture.
    basekeys={key(r['text']) for r in original}
    assert not any(key(r['text']) in basekeys for r in additions),'Train duplicate additions'
    for name,rows in [('control',selected),('curated',selected+additions*8)]:
        path=OUT/f'{name}.jsonl'
        with path.open('w',encoding='utf-8',newline='\n') as f:
            for row in rows:f.write(json.dumps(row,ensure_ascii=False)+'\n')
    write(OUT/'curated_unique.json',additions)
    manifest=dict(kind='precision_calibration_train_only',parent_train_sha256=EXPECTED['train'],
                  dev_sha256=EXPECTED['dev'],protected_keys_sha256=sha(protected_file),seed=20261212,
                  control_rows=3072,candidate_rows=4096,curated_unique=128,curated_noerror_unique=80,
                  deliberate_curated_weight=8,curated_provenance='agent authored and linguistically reviewed, not expert validated',
                  dev_audit_counts=dict(Counter(x['decision'] for x in audit)),
                  files={p.name:sha(p) for p in OUT.iterdir()},
                  policy='No reviewed dev example is trained on. Original train/dev and gold references unchanged. Reused dev is not an independent benchmark.')
    write(OUT/'manifest.json',manifest);write(REPORT/'data-manifest.json',manifest)
    print(json.dumps(manifest,indent=2))

if __name__=='__main__':main()
