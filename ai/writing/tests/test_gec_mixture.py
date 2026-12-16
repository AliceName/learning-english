"""Synthetic gold character edits, sentence alignment, user splits and integrity."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare_gec_mixture import apply_edits, checked_edits, filter_train, prepare, split_essay, verify
from prepare_clang8 import exclusion_keys, file_hash


def essay(text, edits=(), identity='essay', user='author'):
    return {'text':text, 'id':identity, 'userid':user, 'cefr':'A2.i', 'edits':[[0,list(edits)]]}


def m2(text):
    return 'S ' + text + '\nA -1 -1|||noop|||-NONE-|||REQUIRED|||-NONE-|||0\n\n'


def fixture(root):
    old, wi, jfleg = [root / name for name in ('old', 'wi', 'jfleg')]
    old.mkdir()
    sets = {
        'train':[dict(id='old-train',user_id='old-user',text='I likes apples.',corrected_text='I like apples.'),
                 dict(id='old-leak',user_id='old-other',text='New test.',corrected_text='New test.')],
        'dev':[dict(id='old-dev',user_id='old-dev-user',text='Old development.',corrected_text='Old development.')],
        'test':[dict(id='old-test',user_id='old-test-user',text='Old test.')]}
    for split,rows in sets.items():
        (old / f'gec-{split}.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf-8')
    report = {'encoding_policy':'verified-unicode-train-v2','prepared_files_sha256':{
        f'gec-{s}.jsonl':file_hash(old/f'gec-{s}.jsonl') for s in sets}}
    record = old / 'preparation-report.json'
    record.write_text(json.dumps(report),encoding='utf-8')
    record.with_suffix('.sha256').write_text(file_hash(record))
    for split in ('dev','test'):
        (jfleg/split).mkdir(parents=True)
        (jfleg/split/f'{split}.src').write_text(f'External {split} input .\n')
        for i in range(4):(jfleg/split/f'{split}.ref{i}').write_text(f'External {split} correction {i} .\n')
    for version in ('first','final'):
        (wi/f'user-prompt-{version}-versions').mkdir(parents=True)
        for split in ('dev','test'):
            for ext in (('orig','corr') if split=='dev' else ('orig',)):
                (wi/f'user-prompt-{version}-versions'/f'en-writeandimprove2024-{version}-versions-{split}-sentences.{ext}').write_text(f'Reserved {version} {split} {ext} .\n')
    data = {
        ('A','train'):(essay('She go home. Unresolved.',[(4,6,'goes'),(13,23,None)],'a-train','train-a'),['She go home .','Unresolved .']),
        ('B','train'):(essay('Shared author.',identity='b-train',user='shared'),['Shared author .']),
        ('C','train'):(essay('Already correct.',identity='c-train',user='train-c'),['Already correct .']),
        ('A','dev'):(essay('New development.',identity='a-dev',user='shared'),['New development .']),
        ('B','dev'):(essay('Other development.',identity='b-dev',user='dev-b'),['Other development .']),
        ('C','dev'):(essay('Final development.',identity='c-dev',user='dev-c'),['Final development .']),
        ('N','dev'):(essay('Native development.',[(0,6,None)],'n-dev',None),['Native development .'])}
    archive = root / 'official.tar.gz'
    with tarfile.open(archive,'w:gz') as arc:
        def add(name,text):
            payload=text.encode('utf-8');item=tarfile.TarInfo('wi+locness/'+name);item.size=len(payload)
            arc.addfile(item,io.BytesIO(payload))
        for (level,split),(row,sentences) in data.items():
            add(f'json/{level}.{split}.json',json.dumps(row)+'\n')
            add(f'm2/{level}.{split}.gold.bea19.m2',''.join(m2(s) for s in sentences))
        add('m2/ABCN.dev.gold.bea19.m2',''.join(m2(s) for (level,split),(_,ss) in data.items() if split=='dev' for s in ss))
        add('test/ABCN.test.bea19.orig','New test .\n')
        add('licence.wi.txt','Synthetic license fixture')
        add('license.locness.txt','Synthetic license fixture')
    return dict(wi2024=old,wi_root=wi,archive_path=archive,jfleg_root=jfleg,
                output=root/'mixture',report_path=root/'record.json')


class MixtureTests(unittest.TestCase):
    def test_null_is_unresolved_but_empty_string_is_deletion(self):
        text='Some bad words.'
        self.assertEqual(apply_edits(text,[[5,8,None]]),text)
        self.assertEqual(apply_edits(text,[[5,9,'']]),'Some words.')
        with self.assertRaises(ValueError):checked_edits(essay(text,[(0,8,''),(5,10,'')]))

    def test_original_m2_boundaries_preserve_raw_punctuation(self):
        row=essay('It’s fine. She go.',[(15,17,'goes')])
        chunks=split_essay(row,[("It 's fine .",[]),("She go .",['R:VERB:SVA'])],'train')
        self.assertEqual([r['text'] for r in chunks],['It’s fine.','She go.'])
        self.assertEqual(chunks[1]['corrected_text'],'She goes.')
        self.assertEqual(chunks[1]['advisory_m2_error_types'],['R:VERB:SVA'])

    def test_cross_sentence_gold_edit_is_merged_and_boundary_insertion_is_applied_once(self):
        row=essay('First. Second.',[(3,9,'X')])
        chunks=split_essay(row,[('First .',[]),('Second .',[])],'train')
        self.assertEqual(len(chunks),1)
        self.assertEqual(chunks[0]['corrected_text'],'FirXcond.')
        row=essay('A. B.',[(3,3,'New ')])
        chunks=split_essay(row,[('A .',[]),('B .',[])],'dev')
        self.assertEqual([r['corrected_text'] for r in chunks],['A.','New B.'])

    def test_unproved_sentence_alignment_fails(self):
        with self.assertRaisesRegex(ValueError,'reconstruction'):
            split_essay(essay('Original.'),[('Different .',[])],'train')

    def test_conflicting_targets_are_all_removed_but_correct_inputs_are_kept(self):
        rows=[dict(id=str(i),user_id='u',source_corpus='wi2024',text=s,corrected_text=t)
              for i,(s,t) in enumerate([('Same source.','First target.'),('Same source.','Second target.'),
                                        ('Correct.','Correct.'),('Correct.  ','Correct.')])]
        kept,stats,removed=filter_train(rows,set(),set())
        self.assertEqual([r['text'] for r in kept],['Correct.'])
        self.assertEqual(stats['wi2024']['conflicting_targets'],2)
        self.assertEqual(stats['wi2024']['duplicate_pair'],1)

    def test_pipeline_preserves_frozen_holdouts_excludes_authors_and_records_parent_exposure(self):
        with tempfile.TemporaryDirectory() as directory:
            args=fixture(Path(directory))
            original_dev=(args['wi2024']/'gec-dev.jsonl').read_bytes()
            parent=Path(directory)/'parent';parent.mkdir()
            manifest={'data_files':{'train':str(args['wi2024']/'gec-train.jsonl')},
                      'data_sha256':{'train':file_hash(args['wi2024']/'gec-train.jsonl')}}
            (parent/'run.json').write_text(json.dumps(manifest))
            result=prepare(**args,parents=[parent])
            self.assertEqual(result['train_total'],3)
            self.assertEqual(result['train']['wi2019']['author_in_official_dev'],1)
            self.assertEqual(result['train']['wi2019']['unresolved_detection_only_annotation'],1)
            self.assertEqual(result['validation']['wi2019_full'],4)
            self.assertEqual(result['validation']['wi2019_selection_eligible'],3)
            self.assertFalse(result['parent_audits'][0]['clean_holdout_warm_start'])
            self.assertEqual((args['output']/'wi2024-dev.jsonl').read_bytes(),original_dev)
            self.assertFalse(result['evaluation_plan']['application_safety_guards'])
            self.assertEqual(result['evaluation_plan']['prediction_entrypoint'],'inference.Adapter.correct')
            verify(args['report_path'])
            with self.assertRaisesRegex(ValueError,'fresh'):prepare(**args)

    def test_changed_source_preparation_and_frozen_evaluation_are_detected(self):
        for changed in ('source','frozen'):
            with self.subTest(changed=changed),tempfile.TemporaryDirectory() as directory:
                args=fixture(Path(directory));prepare(**args)
                path=args['wi2024']/'gec-train.jsonl' if changed=='source' else args['output']/'jfleg-test.jsonl'
                with path.open('a') as sink:sink.write('\n')
                with self.assertRaises(ValueError):verify(args['report_path'])


if __name__=='__main__':unittest.main()
