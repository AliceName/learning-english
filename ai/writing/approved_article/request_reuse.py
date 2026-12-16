"""Reuse identical GEC work inside one analysis without storing essay results."""
from contextvars import ContextVar
from functools import wraps

import torch


class ProposalForwards:
    def __init__(self, model):
        self.model = model
        self.config, self.device = model.config, model.device
        self.scope = ContextVar("proposal_forwards", default=None)

    def __call__(self, **inputs):
        batches = self.scope.get()
        if batches is not None:
            for i, (saved, output) in enumerate(batches):
                if inputs.keys() == saved.keys() and all(torch.equal(x, saved[k]) for k, x in inputs.items()):
                    batches.pop(i)
                    return output
        output = self.model(**inputs)
        if batches is not None and len(batches) < 2:
            batches.append((inputs, output))
        return output


def reuse_proposal_forwards(gector):
    original_layers = gector.layers
    model = ProposalForwards(gector.model)
    gector.model = model

    @wraps(original_layers)
    def layers(rows):
        token = model.scope.set([])
        try:
            return original_layers(rows)
        finally:
            model.scope.reset(token)

    gector.layers = layers


def reuse_sentence_parses(engine):
    scope = ContextVar("sentence_parses", default=None)
    original_parse = engine.gec.ann.parse
    original_analyze = engine.analyze

    @wraps(original_parse)
    def parse(text, tokenise=False):
        values = scope.get()
        if values is None:
            return original_parse(text, tokenise)
        key = (text, tokenise)
        if key in values:
            return values[key]
        doc = original_parse(text, tokenise)
        if len(values) < 256:
            values[key] = doc
        return doc

    @wraps(original_analyze)
    def analyze(*args, **kwargs):
        token = scope.set({})
        try:
            return original_analyze(*args, **kwargs)
        finally:
            scope.reset(token)

    engine.gec.ann.parse = parse
    engine.analyze = analyze


def install(engine, policy="both"):
    if policy in {"forwards", "both"}:
        reuse_proposal_forwards(engine.gec)
    if policy in {"parse", "both"}:
        reuse_sentence_parses(engine)
