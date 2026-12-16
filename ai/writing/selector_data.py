"""Create a reproducible offline split for a GECToR selector. Never write to serving paths."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
from random import Random
import tarfile
import unicodedata

from data import ROOT, tsv

W = ROOT / ".cache/writing-checkpoints-20261209"
DEST = W / "gector-selector-20261213"
H = W / "gector-human-data-20261211"
WI = Path.home() / "Downloads/write-and-improve-corpus-2024-v2"
CORPUS = WI / "whole-corpus/en-writeandimprove2024-corpus.tsv"
BEA = W / "author-repro/wi+locness_v2.1.bea19.tar.gz"
FCE = W / "gector-targeted-20261210/fce-v2.1.tar.gz"
PAST = W / "languagetool-spell-det-20261210/grammar-frozen.private.json"
VIET = W / "benchmark-v3/reference.m2"
OLD_TRAIN, OLD_TEST = H/"train.private.json", H/"cweb-holdout.private.json"
SETTINGS = ROOT / "model-defaults.json"
BUNDLE = ROOT / "artifacts/writing-article-jfleg-v1"
SEED = 20261213


def wi(split):
    return WI / f"user-prompt-first-versions/en-writeandimprove2024-first-versions-{split}-sentences.m2"


PINS = {
    SETTINGS: "aae6499e5b95ab24b03cf05463cce11c3a855bb1e03ab47d9238afe58b9356b2",
    BUNDLE/"manifest.json": "9af883b882487f0b137a6c988cbfe78fc381589f041303bcbe2550752e97515b",
    BUNDLE/"gector/model.safetensors": "f399c999ba19811601d685016fad4589fd397859b4ac1eca0c42fd8aeb0c9fe4",
    CORPUS: "796ee17403efbaa4073980af177f0d2e54b4e7316972c2da07ba1201736aeca0",
    wi("train"): "112ccd419e5fee936a3c67123055cc3cc8f03be21965ed96a650a42dc082501f",
    wi("train").with_suffix(".ids"): "c9f444996d3207080f6356f23b91dd6c45139253071ae7e9cd5ad68505c01dd6",
    wi("dev"): "1308acd603a0a6924f0857f1ab719376c9d21a47ea9d9471874f39b71b969663",
    wi("dev").with_suffix(".ids"): "3404c3c64bcbe72a8ef6048ae23cbcdcc1f935a4ea8ab1a1e02dadb21ffeb203",
    H/"CWEB-G.test.m2": "0469935194e2220d0f9cc4f7d629aa2e5568585e8ba7d45ca2fb90018ff0314e",
    H/"CWEB-S.test.m2": "9e63a88b946c400199ef14c80eeb127b39650570c864ea9ac481c69259f763a0",
    OLD_TRAIN: "30a2e81dbe029b78a52ff1dd1568e6cc069b440d157090e6bc0c3c7660d6cc21",
    OLD_TEST: "33819e20a3892e55fa5f074da595934cc87eb4d5c0ebb05076114df7623893c3",
    PAST: "a5af21b6f350843fd207d9234d728c8be2a8eb1832753d50b3f10893d6fcbda4",
    VIET: "9f2aa8ecaaf6fc1298a270b1d3cc9296bb6ec3c737c0a7755b65466428edfb2e",
    BEA: "d5cbf68cda3da0c3af69dd672614d07287bfe996b87da0c75051d5349d76c666",
    FCE: "c574c1cdba6d3ab5a87280f180133cdcf0609848f5dc87cfa2c3f4b0c07ec67e",
    WI/"user-prompt-final-versions/en-writeandimprove2024-final-versions-dev-sentences.m2":
        "7b8c884630ca46638e8b24300790717468fd0d2b5c0389dd82a7d0d6ad87c24a",
}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def key(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def identities(row):
    return {key(" ".join(words)) for words in [row["words"], *row["refs"]]} - {""}


def parse(block, name, multi=False):
    src, *lines = block.splitlines()
    if not src.startswith("S "):
        raise ValueError("Malformed source")
    words = src[2:].split()
    coders = defaultdict(list)
    for line in lines:
        span, kind, value, _, _, who = line.split("|||")
        group = coders[who]
        a, b = map(int, span[2:].split())
        if kind == "noop" and a == -1:
            continue
        if a < 0 or b < a or b > len(words) or kind in {"Um", "UNK"}:
            raise ValueError("Unscorable reference")
        group.append([a, b, value])
    if set(coders) != ({"0", "1"} if multi else {"0"}):
        raise ValueError("Unexpected reference count")
    refs = []
    for who in sorted(coders):
        ref = words.copy()
        boundary = len(words)
        for a, b, value in reversed(coders[who]):
            if b > boundary:
                raise ValueError("Overlapping human edits")
            ref[a:b] = value.split()
            boundary = a
        refs.append(ref)
    return dict(id=name, words=words, refs=refs, clean=not any(coders.values()), gold=coders["0"])


def blocks(path):
    return path.read_text(encoding="utf-8-sig").strip().split("\n\n")


def old_keys():
    previous = read(PAST)
    keys = {key(t) for subset in previous.values() for r in subset for t in [r["text"], *r.get("refs", [])]}
    for path in (OLD_TRAIN, OLD_TEST):
        for r in read(path):
            keys.add(key(r["text"]))
            for edits in r["coders"].values():
                words = r["words"].copy()
                for a, b, _, text in reversed(edits):
                    words[a:b] = text.split()
                keys.add(key(" ".join(words)))
    for path in (BEA, FCE):
        with tarfile.open(path) as data:
            for name in data.getnames():
                if name.endswith(".m2"):
                    for line in data.extractfile(name).read().decode("utf-8-sig").splitlines():
                        if line.startswith("S "):
                            keys.add(key(line[2:]))
                if name.endswith("ABCN.test.bea19.orig"):
                    keys.update(key(t) for t in data.extractfile(name).read().decode("utf-8-sig").splitlines())
    for path in (VIET, next(p for p in PINS if "final-versions-dev" in p.name)):
        keys.update(key(b.splitlines()[0][2:]) for b in blocks(path))
    return keys


def prepare():
    for path, pin in PINS.items():
        if sha(path) != pin:
            raise ValueError("Unexpected input " + path.name)
    DEST.mkdir(exist_ok=True)
    if (DEST/"freeze.json").exists():
        raise ValueError("Split already frozen")
    rows = {r["public_essay_id"]: r for r in tsv(CORPUS.read_text(encoding="utf-8-sig"))}
    prompts = sorted({r["public_prompt_id"] for r in rows.values()})
    authors = sorted({r["public_user_id"] for r in rows.values() if r["split"] == "train"})
    rng = Random(SEED)
    rng.shuffle(prompts)
    rng.shuffle(authors)
    val_authors = set(authors[:len(authors)//3])
    if len(prompts) != 50:
        raise ValueError("Unexpected prompt inventory")
    sets = defaultdict(list)
    for split in ("train", "dev"):
        ids = wi(split).with_suffix(".ids").read_text(encoding="utf-8-sig").splitlines()
        for i, (essay, block) in enumerate(zip(ids, blocks(wi(split)), strict=True)):
            meta = rows[essay]
            if meta["split"] != split or meta["is_first_version"].upper() != "TRUE":
                raise ValueError("Unexpected draft")
            u, p = meta["public_user_id"], meta["public_prompt_id"]
            rank = prompts.index(p)
            if split == "dev" and rank < 12:
                name = "learner"
            elif split == "train" and 12 <= rank < 23 and u in val_authors:
                name = "select"
            elif split == "train" and rank >= 23 and u not in val_authors:
                name = "fit"
            else:
                continue
            record = parse(block, f"wi-{split}-{i}")
            record.update(user=u, prompt=p, essay=essay)
            sets[name].append(record)
    for domain in ("G", "S"):
        for idx, block in enumerate(blocks(H/f"CWEB-{domain}.test.m2"), 1):
            row = parse(block, f"CWEB-{domain}.test:{idx:06d}", multi=True)
            del row["gold"]  # This set has two references. Never use its labels to fit.
            sets["cweb"].append(row)

    previous = old_keys()
    past_ids = {r["id"] for r in read(OLD_TEST)}
    if len(past_ids.intersection(r["id"] for r in sets["cweb"])) != 379:
        raise ValueError("Historical CWEB membership changed")
    seen, users, tasks = set(), set(), set()
    counts = {}
    for name in ("cweb", "learner", "select", "fit"):
        split = []
        stats = Counter()
        for row in sets[name]:
            keys = identities(row)
            if row["id"] in past_ids:
                stats["previous_379"] += 1
            elif not key(" ".join(row["words"])):
                stats["no_alphanumeric"] += 1
            elif name in ("cweb", "learner") and keys & previous:
                stats["previous_text"] += 1
            elif keys & seen:
                stats["duplicate_source_or_target"] += 1
            else:
                split.append(row)
                seen.update(keys)
        uu = {r["user"] for r in split if "user" in r}
        pp = {r["prompt"] for r in split if "prompt" in r}
        if uu & users or pp & tasks:
            raise ValueError("Author or prompt split violation")
        users.update(uu)
        tasks.update(pp)
        file = DEST/f"{name}.private.json"
        write(file, split)
        counts[name] = dict(available=len(sets[name]), excluded=stats, n=len(split), clean=sum(r["clean"] for r in split),
                            users=len(uu) if uu else None, prompts=len(pp) if pp else None, sha=sha(file))
    write(DEST/"freeze.json", dict(inputs={p.name: v for p,v in PINS.items()}, seed=SEED, counts=counts,
                                   script=sha(Path(__file__)), disjoint_by_normalized_source_or_target=True))
    print(counts)


def dataset(name):
    index = read(DEST/"freeze.json")
    file = DEST/f"{name}.private.json"
    if sha(file) != index["counts"][name]["sha"] or sha(Path(__file__)) != index["script"]:
        raise ValueError("Split changed")
    return read(file)


if __name__ == "__main__":
    prepare()
