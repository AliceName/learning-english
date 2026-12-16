"""Narrow past-tense checks for simple event clauses, not a general tense solver.

Only known finite verbs with a directly attached past-time expression qualify.
The next sentence can inherit that time only when coordinated verbs already
include an unambiguous simple-past verb. Quotes, questions, tense switches,
embedded clauses, auxiliaries and unknown inflections are left to the GEC model.
"""
from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import re


_PAST = dict(pair.split(":") for pair in (
    "go:went eat:ate come:came see:saw buy:bought take:took make:made write:wrote "
    "sing:sang drink:drank run:ran meet:met get:got give:gave find:found leave:left "
    "say:said tell:told think:thought feel:felt bring:brought begin:began speak:spoke "
    "swim:swam sleep:slept teach:taught read:read do:did "
    "visit:visited play:played watch:watched walk:walked work:worked study:studied "
    "enjoy:enjoyed arrive:arrived return:returned finish:finished start:started "
    "cook:cooked clean:cleaned listen:listened talk:talked open:opened close:closed "
    "help:helped need:needed want:wanted like:liked love:loved live:lived "
    "dance:danced travel:travelled stop:stopped try:tried learn:learned"
).split())
_TIME = re.compile(
    r"\byesterday(?:\s+(?:morning|afternoon|evening))?\b|"
    r"\blast\s+(?:night|weekend|week|month|year|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b|"
    r"\b(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|a|an)\s+"
    r"(?:minutes?|hours?|days?|weeks?|months?|years?)\s+ago\b", re.IGNORECASE)
_SWITCH = re.compile(
    r"\b(?:now|today|tomorrow|currently|usually|always|often|every|sometimes|normally|"
    r"since|until|but|yet|whereas|while|next)\b|\bthese\s+days\b", re.IGNORECASE)
_WORD = re.compile(r"\w+(?:['’]\w+)*", re.UNICODE)


def _third_person(verb):
    if verb.endswith("y") and verb[-2] not in "aeiou":
        return verb[:-1] + "ies"
    return verb + ("es" if verb.endswith(("s", "x", "z", "ch", "sh", "o")) else "s")


def _case(source, replacement):
    return replacement.upper() if source.isupper() else replacement.capitalize() if source.istitle() else replacement


@dataclass(frozen=True)
class TenseEdit:
    start: int
    end: int
    original: str
    replacement: str
    forms: frozenset[str]


@dataclass(frozen=True)
class TenseFinding:
    source: str
    anchor: str
    edits: tuple[TenseEdit, ...]

    def merge(self, proposed: str) -> str:
        """Keep independent model edits; discard conflicts with the finite-verb fix."""
        source = list(_WORD.finditer(self.source))
        target = list(_WORD.finditer(proposed))
        alignment = {}
        for kind, a, b, c, d in SequenceMatcher(
                a=[word.group().casefold() for word in source],
                b=[word.group().casefold() for word in target], autojunk=False).get_opcodes():
            if kind == "equal" or (kind == "replace" and b - a == d - c == 1):
                alignment.update(zip(range(a, b), range(c, d)))
        replacements = []
        for edit in self.edits:
            index = next(index for index, word in enumerate(source) if word.start() == edit.start)
            mapped = alignment.get(index)
            if mapped is None or target[mapped].group().casefold() not in edit.forms:
                # A changed/deleted clause cannot safely be aligned. Keep the
                # original sentence with just the independently supported edits.
                return self._apply(self.source, [(e.start, e.end, e.replacement) for e in self.edits])
            word = target[mapped]
            replacements.append((word.start(), word.end(), edit.replacement))
        return self._apply(proposed, replacements)

    @staticmethod
    def _apply(text, replacements):
        for start, end, value in sorted(replacements, reverse=True):
            text = text[:start] + value + text[end:]
        return text

    def explain(self, explanations):
        for explanation in explanations:
            if any(explanation["original"] == edit.original and
                   explanation["suggestion"] == edit.replacement for edit in self.edits):
                explanation.update(category="VERB:TENSE", message=(
                    f'Mốc thời gian “{self.anchor}” gợi ý đây là sự việc đã xảy ra. '
                    'Nếu các hành động đang kể cùng sự việc đó, dùng động từ quá khứ đơn tại vị trí này.'))
        return explanations


class PastTenseChecker:
    def __init__(self, nlp):
        self.nlp = nlp

    def _clause(self, text):
        if _SWITCH.search(text) or re.search(r'''[?;:"“”]|(?<!\w)['‘]''', text):
            return None
        doc = self.nlp(text)
        sentences = list(doc.sents)
        if len(sentences) != 1:
            return None
        root = sentences[0].root
        if root.pos_ != "VERB" or not any(child.dep_ == "nsubj" for child in root.children):
            return None
        # Inheritance is limited to same-subject, additive coordination. Do not
        # rewrite complements, relative clauses or verbs under did/can/to/etc.
        verbs = [root] + [token for token in doc if token.dep_ == "conj" and token.head == root
                          and token.pos_ == "VERB" and not any(child.dep_ == "nsubj" for child in token.children)]
        return doc, root, verbs

    def _anchor(self, text, clause):
        if clause is None:
            return None
        doc, root, verbs = clause
        for match in _TIME.finditer(text):
            span = doc.char_span(match.start(), match.end(), alignment_mode="expand")
            # The marker must qualify the root event or its additive conjunct,
            # rather than a noun phrase or an embedded/relative clause.
            if span is None or span.root.dep_ not in {"npadvmod", "advmod"} or span.root.head not in verbs:
                continue
            if match.start() < root.idx and text[:match.start()].strip():
                continue
            return match.group()
        return None

    def check(self, source: str, previous: str | None = None) -> TenseFinding | None:
        clause = self._clause(source)
        if clause is None:
            return None
        doc, root, verbs = clause
        anchor = self._anchor(source, clause)
        if anchor is None and previous and len(verbs) > 1:
            # Do not infer past tense from context alone. Require a coordinated
            # past verb as additional evidence within this very sentence.
            if (any(token.tag_ == "VBD" for token in verbs) and
                    any(token.lower_ == "and" and token.head in verbs for token in doc)):
                anchor = self._anchor(previous, self._clause(previous))
        if anchor is None:
            return None
        edits = []
        for verb in verbs:
            if verb.tag_ not in {"VBP", "VBZ", "VB"} or verb.lemma_ not in _PAST:
                continue
            if any(child.dep_ in {"aux", "auxpass", "neg", "mark"} for child in verb.children):
                continue
            # Shared auxiliaries also govern a coordinated bare infinitive.
            if verb != root and any(child.dep_ in {"aux", "auxpass"} for child in root.children):
                continue
            base, past = verb.lemma_, _PAST[verb.lemma_]
            forms = frozenset({base, _third_person(base), past})
            if verb.lower_ not in forms or verb.lower_ == past:
                continue
            edits.append(TenseEdit(verb.idx, verb.idx + len(verb), verb.text, _case(verb.text, past), forms))
        return TenseFinding(source, anchor, tuple(edits)) if edits else None
