"""Approve a single proposed deletion using the locked human-label classifier."""
from functools import lru_cache
from math import log

from .specialists import phrase

RESTRICTORS = frozenset({"only","other","rest","same","former","latter","remaining",
                        "following","specific","particular","first","last","next",
                        "previous","sole","selected"})
NOUN_CHILDREN = frozenset({"det","amod","compound","cc","conj","punct"})
NOUN_ROLES = frozenset({"nsubj","nsubjpass","pobj","dobj","attr"})



def simple_plural(noun, relations):
    return noun.tag_ == "NNS" and all(child.dep_ in relations for child in noun.children)


def generic_coordinated_subject(noun, article):
    verb = noun.head
    if noun.dep_ != "nsubj" or not any(c.dep_ == "aux" and c.lower_ == "can" for c in verb.children):
        return False
    if not simple_plural(noun, {"det", "cc", "conj"}) or any(c.dep_ == "det" and c != article for c in noun.children):
        return False
    conjuncts = [c for c in noun.children if c.dep_ == "conj"]
    if (len(conjuncts) != 1 or not simple_plural(conjuncts[0], set())
            or not any(c.dep_ == "cc" and c.lower_ == "and" for c in noun.children)):
        return False
    # An earlier bare noun of the same class in a "by" phrase supports a generic reading.
    for mention in noun.doc[:article.i]:
        if mention.lemma_ != noun.lemma_ or not simple_plural(mention, {"cc", "conj", "punct"}):
            continue
        anchor = mention.head if mention.dep_ == "conj" else mention
        if (anchor.dep_ == "pobj" and anchor.head.lower_ == "by"
                and simple_plural(anchor, {"cc", "conj", "punct"})):
            return True
    return False


def generic_classification(noun, article):
    copula = noun.head
    if (noun.dep_ != "attr" or copula.lower_ != "are" or not simple_plural(noun, {"det", "amod"})
            or not any(c.dep_ == "amod" for c in noun.children)
            or any(c.dep_ == "det" and c != article for c in noun.children)):
        return False
    if any(c.lemma_ in {"only", "specific", "particular", "same", "remaining", "last", "other"}
           or c.tag_ != "JJ" or c.n_lefts or c.n_rights for c in noun.children if c.dep_ == "amod"):
        return False
    subjects = [c for c in copula.children if c.dep_ == "nsubj"]
    return (len(subjects) == 1 and subjects[0].lemma_ == noun.lemma_
            and simple_plural(subjects[0], {"amod", "compound"}))


def allows_tag(mode, tag):
    return mode == "common" or tag == {"plural": "NNS", "singular": "NN"}.get(mode)


class PriorGate:
    def __init__(self, assets):
        self.vectorizer = assets["vectorizer"]
        self.estimator = assets["estimator"]
        self.classes = {name: i for i, name in enumerate(self.estimator.classes_)}
        self.policy = None
        self.probe = None

    @lru_cache(maxsize=4096)
    def odds(self, encoded):
        features = dict(encoded)
        x = self.vectorizer.transform(features)
        values = self.estimator.predict_proba(x)[0]
        bare, definite = (float(values[self.classes[name]]) for name in ("bare", "definite"))
        return log((bare + .01) / (definite + .01))

    def support(self, doc, position):
        article = next((t for t in doc if t.idx == position), None)
        if article is None or article.dep_ != "det":
            return None
        head = article.head
        if (head.pos_ != "NOUN" or head.dep_ not in NOUN_ROLES or head.lemma_ in RESTRICTORS
                or any(c.dep_ not in NOUN_CHILDREN or c.pos_ in {"NUM", "PROPN", "PRON"}
                       or c.lemma_ in RESTRICTORS for c in head.children if c != article)):
            return None
        for earlier in doc[:article.i]:
            if earlier.lemma_ == head.lemma_ and earlier.pos_ == "NOUN" and any(
                    child.dep_ in {"det", "poss", "nummod"} for child in earlier.children):
                return None
        node = next((chunk for chunk in doc.noun_chunks if chunk.start == article.i and chunk.root == head), None)
        info = phrase(node) if node is not None else None
        if info is None or info[1] != "the" or info[3]:
            return None
        return head.tag_, self.odds(tuple(sorted(info[2].items())))



def describe(doc, position, gate):
    support = gate(doc, position)
    if support is None:
        return None
    tag, odds = support
    token = next(t for t in doc if t.idx == position)
    head = token.head
    governor = head.head
    before = doc[token.i-1] if token.i else None
    before_phrase = before.lemma_.lower() if before is not None else "<start>"
    after = doc[head.i+1] if head.i+1<len(doc) else None
    shape = head.dep_+"|"+tag
    features = {
        "odds":odds, "bare_estimate":min(4.,max(-4.,odds)), "noun":head.lemma_.lower(),
        "tag":tag, "role":head.dep_, "shape":shape, "prior_word":before_phrase,
        "prior_word_shape":before_phrase+"|"+shape, "governor":governor.lemma_.lower(),
        "governor_tag":governor.tag_, "previous_tag":before.tag_ if before is not None else "<start>",
        "after":after.lemma_.lower() if after is not None else "<end>",
        "after_tag":after.tag_ if after is not None else "<end>",
        "mention":float(any(t.lemma_==head.lemma_ for t in doc[:token.i])),
        "phrase_width":float(head.i-token.i), "initial":float(token.i==0),
        "genre_like_plural":float(tag=="NNS"),
        "coordinated":float(any(c.dep_=="conj" for c in head.children)),
        "has_adjective":float(any(c.dep_=="amod" for c in head.children)),
        "generic_modal":float(any(c.dep_=="aux" and c.lower_ in {"can","could","should","may","will"}
                                   for c in governor.children)),
    }
    return tag,features


class SupervisedGate(PriorGate):
    def __init__(self, prior, assets):
        super().__init__(prior)
        self.transforms = assets["vector"]
        self.linear = assets["linear"]
        self.forest = assets["forest"]

    def support(self, doc, position):
        evidence = describe(doc,position,super().support)
        if evidence is None:
            return None
        tag,features = evidence
        encoded = self.transforms.transform(features)
        linear = float(self.linear.predict_proba(encoded)[0,1])
        forest = float(self.forest.predict_proba(encoded)[0,1])
        return tag, (linear+forest)/2


def deletion_guard(prior, model, policy):
    gate = SupervisedGate(prior, model)

    def allows(doc, position, word):
        article = next((token for token in doc if token.idx == position), None)
        if article is None or article.dep_ != "det":
            return False
        noun = article.head
        if word == "the" and (generic_coordinated_subject(noun, article)
                              or generic_classification(noun, article)):
            return True
        supported = gate.support(doc, position)
        return (supported is not None and allows_tag(policy["mode"], supported[0])
                and supported[1] >= policy["cut"])

    return allows
