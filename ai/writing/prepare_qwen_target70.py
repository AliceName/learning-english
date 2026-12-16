"""Freeze a new local holdout and minimal-edit preferences without test selection."""
import hashlib
import io
import json
import tarfile
import urllib.request
from pathlib import Path
from train_qwen_gec import ROOT, TRAIN, DEV, sha, write
from prepare_clang8 import exclusion_keys

OUT=ROOT/'.cache/prepared/qwen-target70-20261212-v2'
REPORT=ROOT.parent.parent/'reports/qwen-gec-target70-20261212'
URL='https://www.comp.nus.edu.sg/~nlp/conll14st/conll14st-test-data.tar.gz'

def main():
    OUT.mkdir(exist_ok=False)
    # Public test release, not the NUCLE training corpus requiring registration.
    payload=urllib.request.urlopen(URL,timeout=60).read()
    (OUT/'conll14-test-original.tar.gz').write_bytes(payload)
    with tarfile.open(fileobj=io.BytesIO(payload),mode='r:gz') as tar:
        name=next(m for m in tar.getnames() if m.endswith('noalt/official-2014.combined.m2'))
        m2=tar.extractfile(name).read().decode('utf-8')
    (OUT/'official-2014.combined.m2').write_text(m2,encoding='utf-8')
    seen=set()
    for p in (TRAIN,DEV):
        for line in p.read_text(encoding='utf-8').splitlines():
            r=json.loads(line)
            for field in ('text','corrected_text'):seen.update(exclusion_keys(r[field]))
    protected_file=DEV.parent/'protected-evaluation-keys.txt'
    seen.update(bytes.fromhex(x) for x in protected_file.read_text().splitlines())
    rows=[];overlaps=[];testkeys=set()
    for i,block in enumerate(m2.strip().split('\n\n')):
        lines=block.splitlines()
        if not lines:continue
        assert lines[0].startswith('S ')
        source=lines[0][2:];tokens=source.split();groups={}
        for line in lines[1:]:
            if not line.startswith('A '):continue
            parts=line[2:].split('|||');a,b=map(int,parts[0].split());who=parts[-1]
            groups.setdefault(who,[])
            if a>=0 and parts[1]!='noop':groups[who].append((a,b,parts[2]))
        refs=[]
        for edits in groups.values():
            target=tokens[:]
            for a,b,c in sorted(edits,reverse=True):target[a:b]=c.split() if c!='-NONE-' else []
            refs.append(' '.join(target))
        if not refs:refs=[source]
        keys=set().union(*(exclusion_keys(x) for x in [source]+refs));testkeys.update(keys)
        row=dict(id=f'conll14:{i}',text=source,corrections=refs,format='official_tokenized_M2')
        if keys&seen:overlaps.append(row['id'])
        else:rows.append(row)
    with (OUT/'reserved-test.jsonl').open('w',encoding='utf-8') as f:
        for r in rows:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    # Preference gold comes only from the 48 authored minimal-edit pairs, not dev.
    from prepare_qwen_precision import PAIRS, KEEP
    prefs=[]
    for i,(group,source,target) in enumerate(PAIRS):
        keys=exclusion_keys(source)|exclusion_keys(target)
        if keys&testkeys:continue
        prefs.append(dict(id=f'correct:{i}',text=source,chosen=target,rejected=source,group=group,
                          reason='Necessary grammatical edit versus leaving a deliberately injected error.'))
    # Deliberate non-equivalent or optional alternatives: author-reviewed, not human gold.
    identity=[
        ('The children practise the violin after lunch.','The children practice the violin after lunch.','British spelling need not be converted to US spelling.'),
        ('You need not reserve a seat for the lecture.','You do not need to book a seat for the lecture.','Optional lexical and structural rewrite.'),
        ('The soup tastes lovely, too.','The soup tastes lovely as well.','Optional stylistic paraphrase.'),
        ('The youngest climber was absolutely delighted.','The youngest climber was very happy.','Changes degree and wording without a grammar error.'),
        ('There is little traffic on this lane after midnight.','There is no traffic on this lane after midnight.','Changes quantity and meaning.'),
        ('I have already checked every measurement.','I checked every measurement.','Removes aspect and already without need.'),
        ('Our flat is above a bakery in the town centre.','Our apartment is above a bakery in the town center.','Dialect conversion is unnecessary.'),
        ('Please leave the red folder beside the telephone.','Please put the red folder on the telephone.','Changes the requested location.'),
        ('I think the second proposal deserves consideration.','I believe the second proposal merits consideration.','Optional lexical rewrite.'),
        ('Has the delivery not arrived yet?','Has the delivery arrived yet?','Removes negative orientation.'),
        ('The firm manufactures steel components for ships.','The company makes steel parts for ships.','Optional lexical simplification.'),
        ('Public money should be spent carefully.','Public money must be spent carefully.','Changes modal force.'),
        ('The exhibition opened in March and is still open.','The exhibition opened in March and was still open.','Changes present state to past.'),
        ('I will phone you if the replacement arrives tomorrow.','I would phone you if the replacement arrived tomorrow.','Changes the conditional and commitment.'),
        ('A flock of geese was flying over the valley.','A flock of geese was flying under the valley.','Changes a spatial relationship.'),
        ('No one is obliged to answer this question.','Everyone is obliged to answer this question.','Reverses meaning.'),
    ]
    for i,(s,r,reason) in enumerate(identity):
        if (exclusion_keys(s)|exclusion_keys(r))&testkeys:continue
        prefs.append(dict(id=f'preserve:{i}',text=s,chosen=s,rejected=r,group='preserve',reason=reason))
    existing={bytes.fromhex(x) for x in protected_file.read_text().splitlines()}
    for r in prefs:
        assert not (exclusion_keys(r['text'])|exclusion_keys(r['chosen'])|exclusion_keys(r['rejected']))&existing
    with (OUT/'preferences.jsonl').open('w',encoding='utf-8') as f:
        for r in prefs:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    (OUT/'reserved-test-exclusion-keys.txt').write_text(''.join(x.hex()+'\n' for x in sorted(testkeys)),encoding='ascii')
    manifest=dict(status='prepared_not_test_evaluated',source=URL,archive_sha256=hashlib.sha256(payload).hexdigest(),
                  retained_test_sentences=len(rows),excluded_overlap_ids=overlaps,preferences=len(prefs),
                  preference_provenance='agent authored/reviewed, not expert validated',
                  holdout_policy='No test outputs used for checkpoint/decoding selection. Existing corpus overlap removed by source and all reconstructed gold references. Pretraining contamination cannot be excluded.',
                  test_format='official tokenized M2; do not compare numeric scores with raw dev without a declared tokenization protocol',
                  files={p.name:sha(p) for p in OUT.iterdir()})
    write(OUT/'manifest.json',manifest);write(REPORT/'new-data-manifest.json',manifest)
    print(json.dumps({k:v for k,v in manifest.items() if k not in ('excluded_overlap_ids','files')},indent=2))

if __name__=='__main__':main()
