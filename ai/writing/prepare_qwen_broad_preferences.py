"""Broaden preference training using human train annotations and reviewed authored pairs."""
import json
import random
import re
from collections import Counter
from train_qwen_gec import ROOT,TRAIN,DEV,EXPECTED,sha,write
from prepare_clang8 import exclusion_keys
from prepare_qwen_precision import PAIRS,KEEP

OUT=ROOT/'.cache/prepared/qwen-broad-preferences-20261212-v3'
REPORT=ROOT.parent.parent/'reports/qwen-gec-broad-20261212'
RESERVED=ROOT/'.cache/prepared/qwen-target70-20261212-v2'
GROUPS={'R:VERB:TENSE':'Tense','R:VERB:SVA':'SVA','R:VERB:FORM':'Verb Form',
        'M:DET':'Articles','R:DET':'Articles','R:PREP':'Prepositions','M:PREP':'Prepositions',
        'R:NOUN:NUM':'Plural'}

def main():
    assert sha(TRAIN)==EXPECTED['train'] and sha(DEV)==EXPECTED['dev']
    OUT.mkdir(exist_ok=False);REPORT.mkdir(exist_ok=True)
    protected={bytes.fromhex(x) for x in (DEV.parent/'protected-evaluation-keys.txt').read_text().splitlines()}
    protected.update(bytes.fromhex(x) for x in (RESERVED/'reserved-test-exclusion-keys.txt').read_text().splitlines())
    original=[json.loads(x) for x in TRAIN.read_text(encoding='utf-8').splitlines()]
    candidates=[]
    for r in original:
        ts=r.get('advisory_m2_error_types',[])
        if r.get('source_corpus')!='wi2019' or r.get('has_unresolved_edits') or len(ts)!=1 or ts[0] not in GROUPS:continue
        s,t=r['text'],r['corrected_text']
        if s==t or not 5<=len(t.split())<=35:continue
        if re.search(r'\\u[0-9a-fA-F]{4}|[<>]|\.{3}',s+t) or s.count('"')%2 or t.count('"')%2:continue
        if (exclusion_keys(s)|exclusion_keys(t))&protected:continue
        candidates.append(r)
    random.Random(20261212).shuffle(candidates)
    import errant
    annotator=errant.load('en');counts=Counter();rejects=Counter();prefs=[];seen=set()
    for r in candidates:
        group=GROUPS[r['advisory_m2_error_types'][0]]
        if counts[group]>=64:continue
        s,t=r['text'],r['corrected_text'];ks=exclusion_keys(s)
        if ks&seen:continue
        source_doc=annotator.parse(s,tokenise=True);target_doc=annotator.parse(t,tokenise=True)
        edits=annotator.annotate(source_doc,target_doc)
        if len(edits)!=1:rejects['not_single_errant_edit']+=1;continue
        e=edits[0];old=e.o_str.lower();new=e.c_str.lower()
        if e.type not in GROUPS or GROUPS[e.type]!=group:rejects['tag_mismatch']+=1;continue
        if max(len(old.split()),len(new.split()))>3:rejects['large_span']+=1;continue
        if group=='Tense':
            if not re.search(r'\b(yesterday|last (week|month|year|night)|\d+ (days?|weeks?|years?) ago)\b',s,re.I):continue
            if any(w in (old+' '+new).split() for w in ['would','should','could','might','may','must','will','can']):continue
            if not any(x.tag_ in ('VBD','VBN') for x in e.c_toks):continue
            if any(x.tag_=='VBD' for x in e.o_toks):continue
        elif group=='Articles':
            # Restrict to a/an insertion or phonetic alternation, avoiding optional the.
            if not ((old=='' and new in ('a','an')) or ({old,new}=={'a','an'})):continue
            if not any(x.tag_ in ('VBZ','VBP','VBD','MD') for x in source_doc):continue
            after=target_doc[e.c_end:min(len(target_doc),e.c_end+4)]
            if not any(x.pos_=='NOUN' and x.tag_=='NN' for x in after):continue
            if any(x.lemma_.lower() in {'information','advice','knowledge','experience','business','work','hygiene','research','atmosphere','life','brand','juice','coffee','tea','music'} for x in after):continue
        elif group=='Prepositions':
            if not re.search(r'\b(interested in|depend(?:s|ed)? on|consist(?:s|ed)? of|rely on|listen to|apologis\w* for|apologiz\w* for|responsible for|capable of|afraid of|good at|belong\w* to)\b',t,re.I):continue
            if e.c_end-e.c_start!=1:continue
            before=target_doc[e.c_start-1].lemma_.lower() if e.c_start else ''
            if (before,new) not in {('interested','in'),('depend','on'),('consist','of'),('rely','on'),('listen','to'),('apologise','for'),('apologize','for'),('responsible','for'),('capable','of'),('afraid','of'),('good','at'),('belong','to')}:continue
        elif group=='Plural':
            prefix=' '.join(x.text.lower() for x in source_doc[max(0,e.o_start-2):e.o_start])
            if not re.search(r'\b(many|several|two|three|four|five|six)\b',prefix):continue
            if len(e.o_toks)!=1 or len(e.c_toks)!=1 or e.o_toks[0].lemma_!=e.c_toks[0].lemma_:continue
        elif group=='Verb Form':
            before=source_doc[e.o_start-1].lemma_.lower() if e.o_start else ''
            if before not in {'to','enjoy','avoid','finish','must','can','could','should','have','without','by','after','before'}:continue
            if before=='to' and new.endswith('ing'):continue
        elif group=='SVA':
            if re.search(r'\b(media|staff|team|family|government|committee|police|data|youth)\b',s,re.I):continue
        prefs.append(dict(id='human:'+r['id'],text=s,chosen=t,rejected=s,group=group,
                          provenance='human_train_annotation_with_structural_filters_not_individually_expert_reviewed',
                          original_annotation=r['advisory_m2_error_types'],errant_type=e.type,edit=[e.o_str,e.c_str]))
        seen.update(ks);counts[group]+=1
    # Human annotations and automatic tags are not absolute gold. Save a reproducible audit sample.
    audit=[]
    for group in sorted(counts):
        audit+=random.Random(70).sample([p for p in prefs if p['group']==group],min(6,counts[group]))
    for i,(group,s,t) in enumerate(PAIRS):
        for text,chosen,rejected,kind in [(s,t,s,group),(t,t,s,'preserve')]:
            if (exclusion_keys(text)|exclusion_keys(chosen)|exclusion_keys(rejected))&protected:continue
            prefs.append(dict(id=f'authored:{i}:{kind}',text=text,chosen=chosen,rejected=rejected,group=kind,
                              provenance='agent_authored_and_reviewed_not_expert_gold'))
    old=[json.loads(x) for x in (RESERVED/'preferences.jsonl').read_text(encoding='utf-8').splitlines()]
    prefs.extend(dict(r,id='prior:'+r['id']) for r in old if r['group']=='preserve')
    # Explicitly correct authored sentences; rejected alternatives contain grammar or meaning damage.
    more=[
        (KEEP[0],KEEP[0].replace('a splendid concert','splendid concert')),
        (KEEP[1],KEEP[1].replace('Please leave','Please leaves')),
        (KEEP[4],KEEP[4].replace('We organise','We organises')),
        (KEEP[5],KEEP[5].replace('She prefers','She prefer')),
        (KEEP[7],KEEP[7].replace('need not reserve','need not to reserve')),
        (KEEP[9],KEEP[9].replace('was absolutely delighted','were absolutely delighted')),
        (KEEP[12],KEEP[12].replace('There is little traffic','There are little traffic')),
        (KEEP[13],KEEP[13].replace('has designed','has design')),
        (KEEP[14],KEEP[14].replace('are rehearsing','are rehearse')),
        (KEEP[15],KEEP[15].replace('had checked','had check')),
        (KEEP[16],KEEP[16].replace('was reading','was read')),
        (KEEP[18],KEEP[18].replace('I finished','I finish')),
        (KEEP[20],KEEP[20].replace('would unlock','would to unlock')),
        (KEEP[23],KEEP[23].replace('deserves consideration','deserve consideration')),
        (KEEP[25],KEEP[25].replace('I will review it this afternoon.','I reviewed it yesterday.')),
        (KEEP[26],KEEP[26].replace('The tickets arrived this morning.','The tickets will arrive tomorrow.')),
        (KEEP[27],KEEP[27].replace('was flying','were flying')),
        (KEEP[28],KEEP[28].replace('are discussing','is discussing')),
        (KEEP[29],KEEP[29].replace('to working','to work')),
        (KEEP[30],KEEP[30].replace('on Thursday','in Thursday')),
    ]
    for i,(s,r) in enumerate(more):
        assert s!=r
        if (exclusion_keys(s)|exclusion_keys(r))&protected:continue
        prefs.append(dict(id=f'keep-extra:{i}',text=s,chosen=s,rejected=r,group='preserve',provenance='agent_authored_and_reviewed_not_expert_gold'))
    assert all(not (exclusion_keys(p['text'])|exclusion_keys(p['chosen'])|exclusion_keys(p['rejected']))&protected for p in prefs)
    # Pair-level deduplication. Retain different correction/no-error contexts intentionally.
    unique={ (p['text'],p['chosen'],p['rejected']):p for p in prefs};prefs=list(unique.values())
    with (OUT/'preferences.jsonl').open('w',encoding='utf-8') as f:
        for p in prefs:f.write(json.dumps(p,ensure_ascii=False)+'\n')
    write(OUT/'audit_sample.json',audit)
    manifest=dict(status='prepared_train_only',pairs=len(prefs),human_group_counts=dict(counts),
                  group_counts=dict(Counter(p['group'] for p in prefs)),rejected_filters=dict(rejects),
                  parent_train_sha256=EXPECTED['train'],dev_sha256=EXPECTED['dev'],test_manifest_sha256=sha(RESERVED/'manifest.json'),
                  overlap_count=0,review_status='human corpus references + structural gates; sample requires linguistic audit, authored rows are agent reviewed',
                  files={p.name:sha(p) for p in OUT.iterdir()})
    write(OUT/'manifest.json',manifest);write(REPORT/'data-manifest.json',manifest)
    print(json.dumps(manifest,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
