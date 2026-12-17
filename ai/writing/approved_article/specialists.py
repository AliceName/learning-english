"""Score spelling and article candidates with the verified specialist models."""
from functools import lru_cache
from math import log, log1p

from . import proposals as pilot
from .proposals import GROUPS



def observation(row,doc,edit,raw,language):
    counts,bigrams,trigrams,pairs,*_=language
    a,b,kind,new=edit
    delta,new_context,frequency,old,new=pilot.local_evidence(counts,bigrams,trigrams,row["words"],edit)
    feats={f"pred_{i}":float(x) for i,x in enumerate(raw)}
    feats.update(delta=delta,new_context=new_context,frequency=log1p(frequency),
                 attested=log1p(pairs[old,new]), old_freq=log1p(counts[old]))
    position=doc[min(a,len(doc)-1)]
    head=position.head if position.dep_=="det" else position
    if position.dep_ in {"amod","advmod","compound"} and position.head.pos_ in {"NOUN","PROPN"}:
        head=position.head
    feats.update(kind=kind,token_pos=position.pos_,token_dep=position.dep_,head_tag=head.tag_,
                 head_dep=head.dep_,governor_pos=head.head.pos_, edited_at_start=float(a==0),
                 left_pos=doc[a-1].pos_ if a else "<s>", right_pos=doc[b].pos_ if b<len(doc) else "</s>",
                 addressed=float(head.pos_=="PROPN"),
                 restricted=float(any(c.dep_ in pilot.POSTMODIFIERS|{"poss","appos"} for c in head.children)),
                 head_frequency=log1p(counts[head.lower_]))
    if kind!="R:SPELL":
        feats.update(article_old=old,article_new=new)
    return feats


def observe(ann,model,tokenizer,rows,language,status):
    counts,bigrams,_,_,known,lexicon,_=language
    pilot.MIN_TAG_PROB=.016
    pilot.MIN_DETECT=.045
    observed=[]
    for i,(row,options) in enumerate(zip(rows,pilot.proposals(model,tokenizer,rows,counts,bigrams,known,lexicon),strict=True),1):
        if options:
            doc=ann.parse(" ".join(row["words"]),tokenise=False)
            assert len(doc)==len(row["words"])
            observed.append([(edit,observation(row,doc,edit,features,language)) for edit,features in options])
        else:
            observed.append([])
        if i%900==0:
            print("Proposal features",status,i,len(rows),flush=True)
    return observed


def rank(proposals,models):
    ranked=[dict(spell=[],det=[]) for _ in proposals]
    for kind,parameters in models.items():
        items=[(i,e,f) for i,opts in enumerate(proposals) for e,f in opts if e[2] in GROUPS[kind]]
        if not items:
            continue
        x=parameters["vector"].transform([f for _,_,f in items])
        logit=parameters["linear"].predict_proba(parameters["scaler"].transform(x))[:,1]
        tree=parameters["trees"].predict_proba(x)[:,1]
        for (i,e,f),l,t in zip(items,logit,tree,strict=True):
            ranked[i][kind].append((e, float(l),float(t),float((l+t)/2), f["pred_1"], f["restricted"], f["addressed"]))
    return ranked


def pick(options,conf,row,fixed):
    if conf is None:
        return []
    cut,model,policy=conf["cut"],conf["model"],conf["policy"]
    which={"linear":1,"trees":2,"average":3}[model]
    if policy=="anchor" and not row["base"]:
        return []
    accepted=[]
    for option in sorted(options,key=lambda e:(-e[which],e[0])):
        edit=option[0]
        if option[which]<cut:
            break
        if not row["base"] and (option[which]<max(.93,cut+.12)
                               or option[4]<.24 or option[5] or option[6]):
            continue
        if not any(pilot.intersects(edit,e) for e in [*accepted,*fixed]):
            accepted.append(edit)
    return accepted


def stripped(mapping):
    return {**{k:v for k,v in mapping.items() if not k.startswith("pred_")},"pred_1":.5}


def from_archive(ann,rows,old,language):
    candidates=[]
    for row, history in zip(rows,old,strict=True):
        edits=[e for group in history.values() for e in group
               if not any(pilot.intersects(e,blocked) for blocked in row["base"])]
        if not edits:
            candidates.append([])
            continue
        doc=ann.parse(" ".join(row["words"]),tokenise=False)
        candidates.append([(e,stripped(observation(row,doc,e,[],language))) for e in edits])
    return candidates


def accepted(row,ranked,seed,actions):
    result=[]
    for operation in OPS:
        result.extend(pick([p for p in ranked if p[0][2]==operation],actions[operation],row,[*seed,*result]))
    return result


def merge(a,b):
    result=list(a)
    for e in b:
        if not any(pilot.intersects(e,x) for x in result):
            result.append(e)
    return result


OPS = ("M:DET", "R:DET", "U:DET")


def category(article):
    return "definite" if article=="the" else "indefinite" if article in pilot.ARTICLES else "bare"


def lemma(token):
    return (token.lemma_ or token.lower_).lower()


def phrase(chunk):
    doc=chunk.doc
    first=doc[chunk.start]
    head=chunk.root
    if head.pos_ not in {"NOUN","PROPN"}:
        return None
    if first.lower_ in pilot.ARTICLES:
        article=first.lower_
        start=chunk.start+1
    else:
        if first.pos_ in {"DET","PRON","NUM"} or first.dep_=="poss":
            return None
        article=""
        start=chunk.start
    if start>=chunk.end:
        return None
    left=doc[chunk.start-1] if chunk.start else None
    left_lemma=lemma(left) if left else "<s>"
    right=doc[chunk.end] if chunk.end<len(doc) else None
    right_pos=right.pos_ if right else "</s>"
    noun=lemma(head)
    governor=lemma(head.head) if head.head.i!=head.i else "<self>"
    mode=head.tag_+"|"+head.dep_
    prepos=left.pos_ if left else "<s>"
    topic=doc[start]
    restricted=any(c.dep_ in pilot.POSTMODIFIERS | {"poss","appos"} for c in head.children)
    features={
        "bias":1., "noun":noun, "mode":mode, "tag":head.tag_, "dependency":head.dep_,
        "governor":governor, "before":left_lemma, "before_pos":prepos, "after_pos":right_pos,
        "r":str(restricted), "initial":lemma(topic), "initial_pos":topic.pos_,
        "noun_mode":noun+"|"+mode, "noun_before":noun+"|"+left_lemma,
        "head_before":noun+"|"+governor, "after_mode":right_pos+"|"+mode,
        "mentioned":str(any(t.i<chunk.start and t.pos_ in {"NOUN","PROPN"} and lemma(t)==noun for t in doc[:chunk.start])),
    }
    return chunk.start,article,features,restricted


def scorer(ann, vectorizer, estimator):
    classes={c:i for i,c in enumerate(estimator.classes_)}
    @lru_cache(maxsize=4096)
    def slots(words):
        doc=ann.parse(" ".join(words),tokenise=False)
        named_phrases=[p for node in doc.noun_chunks if (p:=phrase(node))]
        if not named_phrases:
            return {}
        values=estimator.predict_proba(vectorizer.transform([row[2] for row in named_phrases]))
        return {row[0]:(row[1],row[3],score) for row,score in zip(named_phrases,values,strict=True)}
    def candidate(row,edit):
        a,b,kind,new=edit
        info=slots(tuple(row["words"])).get(a)
        if info is None:
            return None
        old,restricted,probs=info
        if (a==b)!=(old=="") or (old and row["words"][a].lower()!=old):
            return None
        if old=="the" and restricted:
            return None
        p_old=probs[classes[category(old)]]
        p_new=probs[classes[category(new.lower())]]
        if not row["base"] and (p_old>.38 or p_new<.48):
            return None
        return float(log((p_new+.01)/(p_old+.01)))
    return candidate
