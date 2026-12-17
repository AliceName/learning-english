"""Corpus GLEU-2016 with source penalties and sampled multiple references.

Algorithm: Napoles et al., JFLEG eval/gleu.py, revision
ee06ff806a208aba815ac45313f4e750a48330a5. This is not Google GLEU.
Inputs are token lists; report the tokenizer separately. Scores are 0..1.
"""
from collections import Counter
import math
import random
import statistics


def ngrams(tokens, order):
    return Counter(tuple(tokens[i:i+order]) for i in range(len(tokens)-order+1))


def sentence_stats(source, hypothesis, reference):
    values = [len(hypothesis), len(reference)]
    for order in range(1, 5):
        src, hyp, ref = [ngrams(tokens, order) for tokens in (source, hypothesis, reference)]
        # GLEU-2016 removes every source ngram type occurring in the reference,
        # rather than subtracting occurrence counts as Counter subtraction would.
        unwanted = Counter({key: count for key, count in src.items() if key not in ref})
        values.extend((max(sum((hyp & ref).values()) - sum((hyp & unwanted).values()), 0),
                       max(len(hypothesis)-order+1, 0)))
    return values


def gleu_from_stats(stats):
    if any(value == 0 for value in stats):
        return 0.0
    length, reference_length = stats[:2]
    precision = sum(math.log(numerator / denominator)
                    for numerator, denominator in zip(stats[2::2], stats[3::2])) / 4
    return math.exp(min(0.0, 1-reference_length/length) + precision)


def corpus_gleu(sources, hypotheses, references, iterations=500):
    if not sources or not len(sources) == len(hypotheses) == len(references) or iterations < 1:
        raise ValueError("GLEU requires aligned nonempty corpora and positive iterations")
    if any(not group for group in references):
        raise ValueError("Every source requires at least one reference")
    stats = [[sentence_stats(source, hypothesis, ref) for ref in group]
             for source, hypothesis, group in zip(sources, hypotheses, references, strict=True)]
    scores = []
    for iteration in range(iterations):
        rng = random.Random(iteration * 101)
        totals = [0] * 10
        for group in stats:
            selected = group[rng.randint(0, len(group)-1)]
            totals = [left+right for left, right in zip(totals, selected, strict=True)]
        scores.append(gleu_from_stats(totals))
    return {"gleu": statistics.mean(scores), "std": statistics.pstdev(scores), "iterations": iterations}
