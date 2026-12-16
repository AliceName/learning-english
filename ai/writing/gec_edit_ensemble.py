"""Edit proposals, source-coordinate composition, and reference-free selector features."""
import re

def extract(annotator, source, prediction, origin):
    src=annotator.parse(source,tokenise=True);dst=annotator.parse(prediction,tokenise=True)
    result=[]
    for e in annotator.annotate(src,dst):
        start=src[e.o_start].idx if e.o_start<len(src) else len(source)
        end=src[e.o_end-1].idx+len(src[e.o_end-1]) if e.o_end>e.o_start else start
        replacement=dst[e.c_start:e.c_end].text if e.c_end>e.c_start else ''
        result.append(dict(start=e.o_start,end=e.o_end,char_start=start,char_end=end,
                           replacement=replacement,tokens=[x.text for x in e.c_toks],
                           left_join=e.c_start>0 and dst[e.c_start-1].idx+len(dst[e.c_start-1])==dst[e.c_start].idx if replacement else False,
                           right_join=e.c_end<len(dst) and dst[e.c_end-1].idx+len(dst[e.c_end-1])==dst[e.c_end].idx if replacement else False,
                           original=source[start:end],error_type=e.type,origins=[origin]))
    return result

def identity(e):return e['start'],e['end'],tuple(e['tokens'])

def union(annotator,source,outputs):
    found={}
    for origin,pred in outputs.items():
        for e in extract(annotator,source,pred,origin):
            k=identity(e)
            if k in found:found[k]['origins']=sorted(set(found[k]['origins']+[origin]))
            else:found[k]=e
    return sorted(found.values(),key=lambda e:(e['start'],e['end'],tuple(e['tokens'])))

def features(source,e):
    a,b=e['char_start'],e['char_end'];old=e['original'];new=e['replacement']
    left=re.findall(r"[\w']+",source[max(0,a-70):a].lower())[-2:]
    right=re.findall(r"[\w']+",source[b:b+70].lower())[:2]
    return dict(qwen=float('qwen' in e['origins']),byt5=float('byt5' in e['origins']),agreement=float(len(e['origins'])==2),
                type=e['error_type'],operation='insert' if a==b else 'delete' if not new else 'replace',
                old=old.lower(),new=new.lower(),left=' '.join(left),right=' '.join(right),
                old_words=float(len(old.split())),new_words=float(len(new.split())),
                char_delta=float(len(new)-len(old)),span_fraction=(b-a)/max(len(source),1),
                position=a/max(len(source),1),punct_only=float(not re.search(r'[A-Za-z]',old+new)),
                case_only=float(old.lower()==new.lower()),source_words=float(len(source.split())))

def conflict(a,b):
    x,y=a['start'],a['end'];u,v=b['start'],b['end']
    if x==y and u==v:return x==u
    if x==y:return u<=x<=v
    if u==v:return x<=u<=y
    return max(x,u)<min(y,v)

def choose(edits,scores,threshold):
    selected=[];rejected=[]
    for e,s in sorted(zip(edits,scores),key=lambda pair:(-float(pair[1]),pair[0]['start'],pair[0]['end'])):
        e=dict(e,classifier_score=float(s))
        if s<threshold:rejected.append(dict(e,reason='below_threshold_not_a_semantic_error_verdict'))
        elif any(conflict(e,a) for a in selected):rejected.append(dict(e,reason='source_span_conflict'))
        else:selected.append(e)
    return sorted(selected,key=lambda e:(e['start'],e['end'])),rejected

def apply(source,edits):
    for i,a in enumerate(edits):
        if any(conflict(a,b) for b in edits[i+1:]):raise ValueError('Conflicting source-coordinate edits')
    result=source
    for e in sorted(edits,key=lambda e:(e['char_start'],e['char_end']),reverse=True):
        a,b=e['char_start'],e['char_end'];r=e['replacement']
        if r and 'left_join' in e:
            if e['left_join'] and a>0 and result[a-1]==' ':a-=1
            elif not e['left_join'] and a>0 and result[a-1].isalnum() and r[0].isalnum():r=' '+r
            if e['right_join'] and b<len(result) and result[b]==' ':b+=1
            elif not e['right_join'] and b<len(result) and result[b].isalnum() and r[-1].isalnum():r+=' '
        elif a==b and r:
            if a>0 and source[a-1].isalnum() and r[0].isalnum():r=' '+r
            if a<len(source) and source[a].isalnum() and r[-1].isalnum():r+=' '
        if not r and a>0 and b<len(source) and source[a-1]==' ' and source[b]==' ':b+=1
        result=result[:a]+r+result[b:]
    return result

def candidates_for_rows(annotator,rows,qwen,byt5):
    records=[]
    for r in rows:
        records.append(dict(**r,edits=union(annotator,r['text'],{'qwen':qwen[r['id']]['prediction'],'byt5':byt5[r['id']]['prediction']})))
    return records
