"""Use the frozen practice selector with the already loaded local engine."""
from pathlib import Path
from io import BytesIO
from hashlib import sha256

from inference import utf16_offset
from train_gec_selector import candidates
from evaluate_gec_selector import canonical, signature
from guided_feedback import expose, focus
from guided_groups import feedback_groups
from veto_policy import decide

SELECTOR_SHA = "a6551d92a99e420cea5dbb240a792aa9647aa2a91fdfb4b27d177d595d0a2f3e"
SELECTOR = Path(__file__).resolve().parent / "artifacts/writing-guided-v1/selector.joblib"


class GuidedSelector:
    def __init__(self, engine, bundle):
        import joblib
        from gector import load_verb_dict

        payload = SELECTOR.read_bytes()
        if sha256(payload).hexdigest() != SELECTOR_SHA:
            raise ValueError("Unexpected practice selector")
        self.engine = engine
        self.model = engine.gec.model
        self.verbs = load_verb_dict(str(bundle / "verb-form-vocab.txt"))
        self.selector = joblib.load(BytesIO(payload))
        self.cut = .35
        self.veto_cut = (.40, .15)

    def __call__(self, analysis):
        import torch

        with torch.inference_mode():
            groups = self.visible(analysis["errors"])
        coverage = analysis["gecCoverage"]
        # A practice response only contains the chosen hints. Never expose the full answer key.
        return {**analysis, "correctedText": None, "errors": [], "gecCoverage": None,
                "guidance": {"groups": groups, "checked": coverage["changed"] + coverage["unchanged"],
                             "total": coverage["totalBodySentences"]}}

    def visible(self, errors):
        import numpy as np
        from approved_article.proposals import parse
        g = self.engine.gec
        items, tokens, anchors = [],[],[]
        for error in errors:
            raw = error["original"]
            source = raw.strip()
            approved = error["suggestion"].strip()
            start = error["sourceStart"] + utf16_offset(raw,len(raw)-len(raw.lstrip()))
            words = [t for t in g.ann.nlp.make_doc(source) if not t.is_space]
            block = canonical(g.ann,source,approved)
            if block.splitlines()[0][2:].split()!=[t.text for t in words]:
                continue
            base = parse(block)
            if not base:
                continue
            items.append(dict(source=source,approved=approved,words=[t.text for t in words],
                              base=base,status="ok",proposals=[]))
            tokens.append(words)
            anchors.append((start,start+utf16_offset(source,len(source))))
        features, pointers = [],[]
        pools = candidates(self.model,g.tokenizer,[r["words"] for r in items],self.verbs,batch_size=16)
        for row,pool in zip(items,pools,strict=True):
            for edit,x in (pool or {}).items():
                features.append(x)
                pointers.append((row,edit,x[1]))
        if features:
            scores = self.selector.predict_proba(np.asarray(features,dtype=np.float32))[:,1]
            for (row,edit,rank),score in zip(pointers,scores,strict=True):
                row["proposals"].append([*edit,float(score),rank])
        possible=[]
        for i,row in enumerate(items):
            kept_text = decide(g.ann,g.detok,row,self.veto_cut)
            kept = signature(canonical(g.ann,row["source"],kept_text))
            possible.append(focus(i,row,kept,self.cut))
        return [
            [expose(item,items[item.index]["source"],*anchors[item.index],tokens[item.index])
             for item in group]
            for group in feedback_groups(possible)
        ]
