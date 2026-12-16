"""Train a lightweight keep/edit selector on W&I training authors only, never on reporting data."""
from collections import Counter
from difflib import SequenceMatcher
from math import log
import os
from pathlib import Path
from time import perf_counter
import joblib
from selector_data import BUNDLE, DEST, SEED, dataset, sha, write, read, PINS, SETTINGS
from audit_gector_topk import edit

FLOOR = 0.005
TOP = 10
POLICY = dict(keep_thresholds=[0, .08, .15, .22, .30, .38, .45, .52, .60, .68, .75, .82],
              add_thresholds=[1.01, .93, .88, .82, .75, .68, .60], protect_existing_the=True,
              scope="Only sentences with at least one deployed edit. Veto independent edits or add one disjoint high scoring tag. Re-verify guards and alignment.",
              select="max F0.5 on select, clean changes <= incumbent, precision >= incumbent, recall loss <= 0.025; ties favor fewer clean changes then higher precision. Require intervention.",
              report="CWEB primary, W&I first draft dev secondary. Never switch if any new clean sentence changes or precision/F0.5 declines on either, recall loss > 0.025 or historical the deletions lost.")


def offline():
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
                      TOKENIZERS_PARALLELISM="false", OMP_NUM_THREADS="4", MKL_NUM_THREADS="4")
    for p in (SETTINGS, BUNDLE/"manifest.json"):
        if sha(p) != PINS[p]:
            raise ValueError("Parent changed")
    for name,pin in read(BUNDLE/"manifest.json")["binaries"].items():
        if (name.startswith("gector") or name.startswith("verb-")) and sha(BUNDLE/name) != pin:
            raise ValueError(name)


def kind(word):
    w = word.lower()
    if not word:
        return 0
    if not any(c.isalnum() for c in word):
        return 1
    if w in ("a","an","the"):
        return 2
    if w in "at by in of from on to for as with into about out up around than over without".split():
        return 3
    if w in "is are was were am be been being has have had can could do did does would will should".split():
        return 4
    if w in "i he she it we you they my her our your its his their me him us them that this these those".split():
        return 5
    return 6


def features(words, i, event, tag, prob, rank, stay, detects, first, second, keep):
    a, b, replacement = event
    original = " ".join(words[a:b])
    n = len(words)
    other = detects[:i] + detects[i+1:]
    p = detects[i]
    def shape(w):
        return [len(w), w.istitle(), w.isupper(), w.isalpha(), w.isnumeric(), kind(w),
                w.endswith("s"), w.endswith("ed"), w.endswith("ing")]
    context = [kind(words[j]) if 0 <= j < n else -1 for j in (a-2, a-1, b, b+1)]
    return [
        prob, rank, stay, p, prob-stay, prob*p, first[i], second[i], first[i]-second[i],
        keep[i], max(other, default=0), sum(other)/max(1,len(other)), sum(v>.6 for v in other),
        detects[i-1] if i else 0, detects[i+1] if i<n else 0,
        log((prob+1e-7)/(stay+1e-7)), n, a/max(n,1), a==0, b==n, b-a, not replacement,
        tag.startswith("$TRANSFORM_"), tag.startswith("$APPEND_"), tag.startswith("$REPLACE_"),
        original.lower()==replacement.lower(), SequenceMatcher(None,original.lower(),replacement.lower()).ratio(),
        *shape(original), *shape(replacement), *context,
    ]


def candidates(model, tokenizer, examples, verbs, batch_size=32):
    """No references enter proposal generation. Include KEEP in ranks and all unedited positions."""
    import torch
    from gector.predict import process_token
    keep_id = model.config.label2id["$KEEP"]
    for start in range(0, len(examples), batch_size):
        chunk = examples[start:start+batch_size]
        inputs = [["$START", *words] for words in chunk]
        enc = tokenizer(inputs, padding=True, is_split_into_words=True, return_tensors="pt",
                        return_token_type_ids=False, add_special_tokens=not model.config.is_official_model)
        valid = [i for i, n in enumerate(enc.attention_mask.sum(-1).tolist()) if n <= model.config.max_length]
        if not valid:
            for _ in inputs:
                yield None
            continue
        tok = tokenizer([inputs[i] for i in valid], padding=True, is_split_into_words=True, return_tensors="pt",
                        return_token_type_ids=False, add_special_tokens=not model.config.is_official_model)
        with torch.inference_mode():
            result = model(**tok.to(model.device))
            scores = result.logits_labels.float().softmax(-1)
            det = result.logits_d.float().softmax(-1)[...,model.config.d_label2id[model.config.incorrect_label]].tolist()
            keep = scores[...,keep_id].tolist()
            top = scores.topk(TOP, dim=-1)
            probs, idx = top.values.tolist(), top.indices.tolist()
            del result, scores, top
        for ix, tokens in enumerate(inputs):
            if ix not in valid:
                yield None
                continue
            j = valid.index(ix)
            positions = {}
            for q, word in enumerate(tok.word_ids(j)):
                if word is not None:
                    positions.setdefault(word,q)
            if list(positions) != list(range(len(tokens))):
                raise ValueError("Truncated or unaligned token")
            pp = list(positions.values())
            errors = [det[j][q] for q in pp]
            best = [probs[j][q][0] for q in pp]
            second = [probs[j][q][1] for q in pp]
            stays = [keep[j][q] for q in pp]
            found = {}
            for i,q in enumerate(pp):
                for rank, (label_id, p) in enumerate(zip(idx[j][q], probs[j][q], strict=True), 1):
                    if p < FLOOR:
                        break
                    if label_id == keep_id:
                        continue
                    tag = model.config.id2label[label_id]
                    value = process_token(tokens[i], tag, *verbs)
                    action = edit(tokens, i, tag, value)
                    if action is None:
                        continue
                    span, change = action
                    a,b = map(int, span[2:].split())
                    key = (a,b,change)
                    if a == b and not change:
                        continue
                    if key not in found or p > found[key][0]:
                        found[key] = features(tokens[1:],i,key,tag,p,rank,stays[i],errors,best,second,stays)
            yield found


def train():
    offline()
    from writing_candidate_models import load_gector
    import torch
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    from threadpoolctl import threadpool_limits
    torch.set_num_threads(4)
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    data = dataset("fit")
    model_file = DEST/"selector.joblib"
    if model_file.exists():
        raise ValueError("Training result already exists")
    config = dict(learning_rate=.075, max_iter=140, max_leaf_nodes=17, l2_regularization=3.0,
                  min_samples_leaf=45, early_stopping=False, random_state=SEED)
    write(DEST/"training-protocol.json", dict(script=sha(Path(__file__)), split=sha(DEST/"freeze.json"),
        proposal_code=sha(Path(__file__).with_name("audit_gector_topk.py")), parent=PINS[BUNDLE/"gector/model.safetensors"],
        k=TOP, floor=FLOOR, seed=SEED, config=config, clean_negative_weight=2.0, policy=POLICY))
    model, tokenizer = load_gector(BUNDLE, "cuda")
    from gector import load_verb_dict
    verbs = load_verb_dict(str(BUNDLE/"verb-form-vocab.txt"))
    order = sorted(range(len(data)), key=lambda i:len(data[i]["words"]))
    stats = Counter()
    x,y,weights = [], [], []
    start = perf_counter()
    for j,(i,options) in enumerate(zip(order,candidates(model,tokenizer,[data[i]["words"] for i in order],verbs),strict=True)):
        r = data[i]
        if options is None:
            stats["over_budget"] += 1
            continue
        stats["processed"] += 1
        gold = set(map(tuple,r["gold"]))
        stats["with_options"] += bool(options)
        stats["clean_with_options"] += bool(options) and r["clean"]
        for key, features_ in options.items():
            x.append(features_)
            y.append(int(key in gold))
            weights.append(2.0 if r["clean"] else 1.0)
            stats["clean_negatives"] += r["clean"]
            stats["lower_rank_positive"] += key in gold and features_[1]>1
        if j % 1024 == 0:
            print(j, len(y), sum(y), flush=True)
    matrix = np.asarray(x,dtype=np.float32)
    stats.update(examples=len(y), positives=sum(y), negatives=len(y)-sum(y), features=matrix.shape[1])
    forward = perf_counter()-start
    with threadpool_limits(4):
        selector = HistGradientBoostingClassifier(**config).fit(matrix,y,sample_weight=np.asarray(weights))
    joblib.dump(selector, model_file, compress=3)
    summary = dict(stats=stats, model=sha(model_file), protocol=sha(DEST/"training-protocol.json"),
                   forward_seconds=round(forward,2), fit_seconds=round(perf_counter()-start-forward,2),
                   peak_reserved_mib=torch.cuda.max_memory_reserved()/2**20)
    write(DEST/"trained.json",summary)
    print(summary)


if __name__ == "__main__":
    train()
