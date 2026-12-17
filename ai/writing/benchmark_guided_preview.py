"""Loopback-only checks for the guided pilot. Keep student texts out of logs and reports."""
import asyncio
import hashlib
import json
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

import httpx
from benchmark_writing_preview import call
from benchmark_writing_checkpoints import cefr_metrics, timing
from evaluate_guided_feedback import VIET,REPORT,OUT,check_lock,verify,collect
from guided_feedback import focus, prioritize, HINTS, DEFAULT_HINT
from selector_data import read,sha,write,ROOT

BASE_URL="http://127.0.0.1:8793"
GROUP_OUT=OUT.parent/"guided-groups-20261213"
DEMO=dict(prompt="Tell a friend what you did last weekend.",
          text="Last Saturday I go to the park with my sister. We was very happy because the weather was nice. My sister like playing football and I enjoy taking photos. After that, we eat lunch at a small restaurant near the park.")


def check_result(text,result):
    def span(a,b):
        assert 0<=a<b<=len(raw)//2
        return raw[a*2:b*2].decode("utf-16-le")
    raw=text.encode("utf-16-le")
    assert "correctedText" not in result and "errors" not in result
    assert len(result["feedback"])<=3 and result["coverage"]["checked"]<=result["coverage"]["total"]
    end=0
    for hint in result["feedback"]:
        assert hint["start"]>=end and span(hint["start"],hint["end"]).strip()
        end=hint["end"]
        assert hint["mode"] in ("suggest","review")
        if hint["mode"]=="suggest":
            assert hint["start"]<=hint["targetStart"]<hint["targetEnd"]<=end
            assert span(hint["targetStart"],hint["targetEnd"])==hint["original"]
            assert hint["original"]!=hint["suggestion"]
        else:
            assert not {"original","suggestion","targetStart","targetEnd"}.intersection(hint)


def check_groups(text,result):
    pages=[result["feedback"],*result["moreFeedback"]]
    intervals=[]
    for i,page in enumerate(pages):
        assert len(page)==3 if i<len(pages)-1 else bool(page) or i==0
        check_result(text,dict(result,feedback=page))
        intervals.extend((item["start"],item["end"]) for item in page)
    intervals.sort()
    assert all(left[1]<=right[0] for left,right in zip(intervals,intervals[1:]))
    return pages


def compact(text):
    return "".join(text.split())


def replay_keys(references,cut):
    # Compare the actual API response with the scored replay, in order per essay.
    # Ignore only whitespace introduced by tokenization, retaining case and punctuation.
    groups={}
    for i,(essay,row,kept,_,_) in enumerate(references):
        groups.setdefault(essay,[]).append(focus(i,row,kept,cut))
    keys={}
    for essay,items in groups.items():
        keys[essay]=[]
        for item in prioritize(items):
            row=references[item.index][1]
            a,_,v=item.edit
            target=(compact("".join(row["words"][:a])),row["words"][a],v) if item.direct else None
            keys[essay].append((compact(row["source"]),HINTS.get(item.kind,DEFAULT_HINT),target))
    return keys


def response_keys(text,result):
    raw=text.encode("utf-16-le")
    def span(a,b):
        return compact(raw[2*a:2*b].decode("utf-16-le"))
    keys=[]
    for t in result.get("feedback",[]):
        target=None
        if t["mode"]=="suggest":
            target=(span(t["start"],t["targetStart"]),t["original"],t["suggestion"])
        keys.append((span(t["start"],t["end"]),t["message"],target))
    return keys


def score_live(text,result,refs):
    """Match submitted full-text offsets to unchanged runs of the annotated source.

    Never infer a label for an unannotated ending or transfer a sentence label to
    a fragment. Accept a direct target only inside an unambiguous exact block.
    """
    source=""
    sentences={}
    gold=set()
    for _,row,_,clean,edits in refs:
        start=len(source)
        offsets=[start]
        for word in row["words"]:
            source+=compact(word)
            offsets.append(len(source))
        assert source[start:]==compact(row["source"])
        sentences[start,len(source)]=not clean
        gold.update((offsets[a],offsets[b],v) for a,b,v in edits)
    live=compact(text)
    raw=text.encode("utf-16-le")
    blocks=SequenceMatcher(None,live,source,autojunk=False).get_matching_blocks()
    def anchor(a,b):
        left=len(compact(raw[:a*2].decode("utf-16-le")))
        right=len(compact(raw[:b*2].decode("utf-16-le")))
        for i,j,size in blocks:
            if i<=left<right<=i+size:
                part=live[i:i+size]
                if (live.find(part)==live.rfind(part) and source.find(part)==source.rfind(part)):
                    return left+j-i,right+j-i
        return None
    score=Counter()
    for h in result.get("feedback",[]):
        if h["mode"]=="suggest":
            target=anchor(h["targetStart"],h["targetEnd"])
            if target is None:
                score["direct_unaligned"]+=1
                continue
            hit=(*target,h["suggestion"]) in gold
            score["direct_hit" if hit else "direct_miss"]+=1
            if any(not error and a<=target[0]<target[1]<=b for (a,b),error in sentences.items()):
                score["direct_on_clean"]+=1
        else:
            span=anchor(h["start"],h["end"])
            if span in sentences:
                score["review_error" if sentences[span] else "review_clean"]+=1
            elif span and any(a==span[0] for a,_ in sentences) and any(b==span[1] for _,b in sentences):
                score["review_merged"]+=1
            else:
                score["review_unaligned"]+=1
    return score


async def main():
    base=verify()
    lock=check_lock()
    previous=REPORT/"writing-guided-api-2026-12-13.json"
    assert sha(previous)=="4ffe2e97bfa9cdf706be36f6e7feaa214ffaa1d575d83fe46ce376beffa6e366"
    assert sha(OUT/"api.private.json")==read(previous)["sample_sha"]
    control=read(OUT/"api.private.json")
    GROUP_OUT.mkdir(exist_ok=True)
    references=collect("viet",base)
    expected=replay_keys(references,lock["cut"])
    rows=[r for r in read(VIET)["essays"] if r["split"]=="dev"]
    assert len(rows)==29 and set(expected)=={r["id"] for r in rows}
    async with httpx.AsyncClient(base_url=BASE_URL,trust_env=False,timeout=60) as client:
        status=(await client.get("/health")).json()
        assert status["mode"]=="guided" and status["generative"] is False and status["threshold"]==lock["cut"] and status["groups"]
        code,warmup,warm=await call(client,"practice",DEMO)
        print("Warmup",code,warm,warmup,flush=True)
        if code!=200:
            raise ValueError("Synthetic warmup failed")
        check_groups(DEMO["text"],warmup)
        samples=[]
        aligned=Counter()
        live_scores=Counter(direct_on_clean=0)
        additional=Counter(direct_on_clean=0)
        page_counts=Counter()
        articles={}
        unchanged=0
        for i,row in enumerate(rows):
            code,result,sec=await call(client,"practice",dict(text=row["text"],prompt=row["prompt"]))
            pages=[]
            refs=[r for r in references if r[0]==row["id"]]
            if code==200:
                pages=check_groups(row["text"],result)
                page_counts[len(pages)]+=1
                live_scores.update(score_live(row["text"],result,refs))
                for page in pages[1:]:
                    additional.update(score_live(row["text"],dict(feedback=page),refs))
                for line in (44,105):
                    essay,source,*_=references[line-1]
                    if row["id"]==essay:
                        articles[line]=[k for k,page in enumerate(pages,1) for sentence,message,_ in
                                        response_keys(row["text"],dict(feedback=page))
                                        if sentence==compact(source["source"]) and message==HINTS["DET"]]
            summary=Counter(x["mode"] for x in result.get("feedback",[]))
            seen,reference=response_keys(row["text"],result),expected[row["id"]]
            matched=Counter(seen)&Counter(reference)
            aligned.update(essays_identical=int(code==200 and seen==reference),
                           direct_matched=sum(n for k,n in matched.items() if k[2] is not None),
                           hints_matched=sum(n for k,n in matched.items() if k[2] is None),
                           reference=len(reference),actual=len(seen))
            sample=dict(index=i,band=row["band"],prediction=result.get("cefr"),status=code,
                seconds=sec,topic=result.get("topic"),coverage=result.get("coverage"),suggest=summary["suggest"],
                review=summary["review"])
            unchanged+=int(code==200 and all(control[i][k]==v for k,v in sample.items() if k!="seconds"))
            packed=json.dumps(pages,ensure_ascii=False,separators=(",",":")).encode("utf-8")
            samples.append(dict(sample,groups_sha=hashlib.sha256(packed).hexdigest()))
            print("check",i+1,code,round(sec,2),flush=True)
        snapshot=GROUP_OUT/"api.private.json"
        write(snapshot,samples)
        result=dict(benchmark=sha(Path(__file__)),app=sha(ROOT/"writing_guided_preview.py"),cohort=sha(VIET),
            grouping=sha(ROOT/"guided_groups.py"),parent=sha(previous),unchanged_first_summary=unchanged,
            page_counts=page_counts,extra_live_scores=additional,article_review_pages=articles,
            extra_suggestions=sum(additional[k] for k in additional if k.startswith("direct_") and k!="direct_on_clean"),
            extra_hints=sum(additional[k] for k in additional if k.startswith("review_")),
            page=sha(ROOT/"guided_practice.html"),replay_alignment=aligned,live_scores=live_scores,
            writers=len({r["writer"] for r in rows}),
            max_visible_wrong_sentences=sum(min(lock["pins"]["cap"],sum(not r[3] for r in references if r[0]==e)) for e in expected),
            sample_sha=sha(snapshot),health=status,warmup_seconds=warm,requests=len(rows),
            statuses=Counter(r["status"] for r in samples),cefr=cefr_metrics(samples),
            suggestions=sum(r["suggest"] for r in samples),hints=sum(r["review"] for r in samples),
            with_feedback=sum(bool(r["review"]+r["suggest"]) for r in samples),
            topic=Counter(r["topic"] for r in samples),within_five=sum(r["status"]==200 and r["seconds"]<=5 for r in samples),
            full_coverage=sum(bool(r["coverage"]) and r["coverage"]["total"]==r["coverage"]["checked"] for r in samples),
            latency_all=timing(samples))
        report=REPORT/"writing-guided-groups-api-2026-12-13.json"
        write(report,result)
        short=await call(client,"practice",dict(text="Two words."))
        limit=await call(client,"practice",dict(text=" ".join(DEMO["text"].split()*20)))
        a,b=await asyncio.gather(call(client,"practice",DEMO),call(client,"practice",DEMO))
        recovery=await call(client,"practice",DEMO)
        result["controls"]=dict(short=short[0],limit=limit[0],concurrent=sorted([a[0],b[0]]),
                                first_after_overlap=recovery[0],same_response=recovery[1]==warmup)
        try:
            await client.post("/internal/writing/practice",json=DEMO,timeout=httpx.Timeout(10,read=.025))
            timed_out=False
        except httpx.ReadTimeout:
            timed_out=True
        saw_busy=False
        for _ in range(200):
            if not (await client.get("/health")).json()["busy"]:
                break
            saw_busy=True
            await asyncio.sleep(.05)
        follow=await call(client,"practice",DEMO)
        result["controls"].update(client_timeout=timed_out,saw_busy=saw_busy,after_timeout=follow[0],
                                  same_after_timeout=follow[1]==warmup)
        write(report,result)
        print(result,flush=True)


if __name__=="__main__":
    asyncio.run(main())
