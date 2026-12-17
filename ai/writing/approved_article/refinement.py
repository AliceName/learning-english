"""Keep the tested syntax, pronunciation and essay-context refinements."""
from collections import defaultdict
from functools import lru_cache
import gzip
import re

from . import proposals as pilot

REFERENTIAL = {"other","rest","same","former","latter","remaining","following"}
QUOTES = {"'", '"', "“", "”", "‘", "’", chr(96), chr(96)*2, "''"}
PAST_TIME = {"ago","yesterday","formerly","previously","once","last","earlier"}
PAST_TIME.add("previous")
VOWELS = set("aeiouɑɒæɐəɚɛɜɝɞɪɨɔøɵœɘɤɯʊʌɶʉʏ")



def protects_definite(doc, edit, mode):
    a,b,kind,new=edit
    if a==b or doc[a].lower_!="the":
        return False
    article=doc[a]
    noun=article.head if article.dep_=="det" else article
    around={t.lower_ for t in doc[a+1:min(noun.i+2,a+8)]}
    if noun.lemma_.lower() in REFERENTIAL or (noun.pos_=="PROPN" and around&QUOTES):
        return True
    tail=[t.lower_ for t in doc[noun.i+1:noun.i+9]]
    prev=doc[a-1].lower_ if a else ""
    if kind=="R:DET":
        return new.lower() in {"a","an"} and (
            noun.dep_ in {"appos","npadvmod"} or
            (prev=="," and any(c.dep_ in {"prep","relcl"} for c in noun.children)))
    if kind!="U:DET":
        return False
    if tail[:2]==["such","as"] or tail[:1] in (["about"],["regarding"],["concerning"]):
        return True
    if (tail[:1] in (["at"],["near"],["in"],["from"]) and len(tail)>1
            and tail[1] in {"the","this","that","our","their","his","her","its"}):
        return True
    if noun.dep_=="pobj" and prev in {"for","to","with"} and any(c.dep_=="amod" for c in noun.children):
        return True
    if tail[:1]==[","] and any(tail[i:i+2] in (["and","the"],["or","the"]) for i in range(len(tail)-1)):
        return True
    return mode=="protect-attached" and any(c.dep_ in {"relcl","acl","poss"} for c in noun.children)


def phonetics(lexicon):
    readings=defaultdict(set)
    with gzip.open(lexicon,mode="rt",encoding="utf-8") as body:
        for line in body:
            word,*values=line.strip().split("\t")
            if not values or not re.fullmatch(r"[a-z]{3,30}",word):
                continue
            for part in re.split(r",\s*",values[0]):
                sound=part.strip().strip("/[]ˈˌ ")
                if sound:
                    readings[word].add(sound[0] in VOWELS)
    return {key:next(iter(options)) for key,options in readings.items() if len(options)==1}


def certain_articles(doc, lex, mode):
    out=[]
    for t,u in zip(doc,doc[1:]):
        if t.lower_ not in {"a","an"} or t.dep_!="det" or not re.fullmatch(r"[a-z]{3,28}",u.text):
            continue
        if mode=="plural":
            if t.head==u and u.tag_=="NNS" and u.lemma_.lower()!=u.lower_:
                out.append((t.i,t.i+1,"U:DET",""))
            continue
        if u.text not in lex or u.pos_ not in {"ADJ","ADV","NOUN"} or u.text.startswith("h"):
            continue
        required="an" if lex[u.text] else "a"
        if required!=t.lower_:
            out.append((t.i,t.i+1,"R:DET",required.title() if t.text.istitle() else required))
    return out


def add_available(fixed,new):
    accepted=[]
    for e in new:
        if e not in fixed and not any(pilot.intersects(e,a) for a in [*fixed,*accepted]):
            accepted.append(e)
    return accepted


def syntax(ann):
    @lru_cache(maxsize=6000)
    def parse(words):
        doc=ann.parse(" ".join(words),tokenise=False)
        assert len(doc)==len(words)
        return doc
    return parse


def plural_subjects(verb):
    return {tuple(t.lower_ for t in s.subtree) for s in verb.children if s.dep_=="nsubj" and s.tag_=="NNS"}


def spell_repair(parse,rows,essay_ids,edits_by_row):
    parent_words=defaultdict(lambda:defaultdict(set))
    for row,essay in zip(rows,essay_ids,strict=True):
        if essay is None:
            continue
        for a,b,k,new in row["base"]:
            if k=="R:SPELL" and b==a+1 and re.fullmatch(r"[a-z]+",new):
                parent_words[essay][row["words"][a].lower()].add(new)
    changes={}
    for i,(row,essay,edits) in enumerate(zip(rows,essay_ids,edits_by_row,strict=True)):
        if essay is None or not edits:
            continue
        for a,b,kind,new in edits:
            if kind!="R:SPELL" or b!=a+1 or not re.fullmatch(r"[a-z]+",new):
                continue
            old=row["words"][a].lower()
            if not pilot._unknown_word(old):
                continue
            replaced=tuple([*row["words"][:a],new,*row["words"][b:]])
            proposal=parse(replaced)
            target=proposal[a]
            previous=proposal[a-1].lower_ if a else ""
            alternative=None
            cause=None
            known=parent_words[essay].get(old,set())
            if len(known)==1 and previous in {"a","an"} and a+1<len(proposal) and proposal[a+1].is_punct:
                option=next(iter(known))
                if option!=new and target.pos_=="ADJ":
                    checked=parse((*replaced[:a],option,*replaced[b:]))
                    if checked[a].pos_=="NOUN":
                        alternative,cause=option,"repeated essay noun"
            if alternative is None and old.endswith("ed") and target.tag_=="VBD":
                base=target.lemma_.lower()
                local=plural_subjects(target)
                past=any(t.lower_ in PAST_TIME or (t.like_num and re.fullmatch(r"(?:19|20)\d{2}",t.text)) for t in proposal)
                if local and not past and base!=new and re.fullmatch(r"[a-z]{3,28}",base) and not pilot._unknown_word(base):
                    for j in range(max(0,i-2),min(len(rows),i+3)):
                        if j==i or essay_ids[j]!=essay:
                            continue
                        neighbor=parse(tuple(rows[j]["words"]))
                        if any(v.tag_=="VBP" and local&plural_subjects(v) for v in neighbor):
                            alternative,cause=base,"same essay generic present"
                            break
            if alternative:
                changes.setdefault(i,{})[(a,b,kind,new)]=((a,b,kind,alternative),cause)
    return changes


def validate_repair(ann,d,row,edits,repairs):
    result=list(edits)
    audit=[]
    for old,(new,reason) in repairs.items():
        if old not in result:
            continue
        next_seed=[new if e==old else e for e in result]
        _, accepted,_=pilot.apply(ann,d,row,next_seed)
        if set(accepted)==set(next_seed):
            result=accepted
            audit.append(dict(removed=old,added=new,reason=reason,
                               hit_old=old in row["refs"],hit_new=new in row["refs"]))
    return result,audit


def veto(doc, edit, mode):
    if protects_definite(doc,edit,mode):
        return True
    start,end,kind,new=edit
    current=doc[start]
    if kind=="U:DET" and current.lower_=="the" and start>=2:
        # A return to a place already mentioned can retain its definite article.
        if doc[start-1].lower_ in {"to","into","onto"} and doc[start-2].lower_=="back":
            return True
    if kind!="M:DET" or start==0:
        return False
    before=doc[start-1]
    if before.text=="," and current.pos_=="ADV":
        # Permit bare appositive descriptions instead of inserting an article automatically.
        return True
    if current.dep_=="compound" and before.pos_=="CCONJ":
        # Coordinated nouns can share a preceding determiner.
        return any(w.pos_=="DET" or w.dep_=="poss" for w in doc[max(0,start-4):start-1])
    return False


def resolve(parse,rows,essays,edits_by_row):
    changes=spell_repair(parse,rows,essays,edits_by_row)
    examples=defaultdict(lambda:defaultdict(set))
    for row,essay in zip(rows,essays,strict=True):
        if essay is None:
            continue
        for a,b,k,new in row["base"]:
            if k=="R:SPELL" and b==a+1 and re.fullmatch(r"[a-z]+",new):
                examples[essay][row["words"][a].lower()].add(new)
    for i,(row,essay,candidates) in enumerate(zip(rows,essays,edits_by_row,strict=True)):
        if essay is None:
            continue
        for edit in candidates:
            a,b,k,value=edit
            words=row["words"]
            if (k!="R:SPELL" or b!=a+1 or not a or b>=len(words)
                    or words[a-1].lower() not in {"a","an"}):
                continue
            old=words[a].lower()
            options=examples[essay].get(old,set())-{value}
            if not options or not pilot._unknown_word(old):
                continue
            prediction=tuple([*words[:a],value,*words[b:]])
            doc=parse(prediction)
            if doc[a].pos_!="ADJ" or not doc[b].is_punct:
                continue
            nouns=[]
            for option in sorted(options):
                altered=parse((*prediction[:a],option,*prediction[b:]))
                if altered[a].pos_=="NOUN" and altered[a].tag_=="NN":
                    nouns.append(option)
            if len(nouns)==1:
                changes.setdefault(i,{})[edit]=((a,b,k,nouns[0]),"repeated essay noun compatible with indefinite article")
    return changes
