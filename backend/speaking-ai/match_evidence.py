"""Acoustic checks for prompted reading. Prompt similarity is separate from grading."""
import math

import numpy as np


# Discounts help recognize the prompt. These pairs never extend the pronunciation
# lexicon or grant credit for a substitution in the phone scorer.
_CLOSE = (
    ('i', 'iː', 'ɪ', 'ᵻ'), ('u', 'uː', 'ʉ', 'ʊ'), ('æ', 'ɛ'), ('ɚ', 'ɜː', 'ɜ'),
    ('ɐ', 'ə', 'ʌ'), ('ɑ', 'ɑː', 'a', 'aː'), ('ɔ', 'ɔː'), ('ɹ', 'r'),
    ('l', 'ɫ'), ('t', 'ɾ'), ('d', 'ɾ'),
)
_VOICING = (('t', 'd'), ('s', 'z'), ('k', 'ɡ'), ('p', 'b'), ('f', 'v'), ('θ', 'ð'), ('ʃ', 'ʒ'), ('tʃ', 'dʒ'))
_VOWELS = frozenset('a ɑ ɑː æ ɛ ɚ ɜː ɜ ɪ i iː ᵻ ɐ ə ʌ ɒ ɔ ɔː aɪ aʊ eɪ oʊ ɔɪ ʊ u uː ʉ e o aː oː'.split())
_COSTS = {(a, b): 5 for group in _CLOSE for a in group for b in group if a != b}
_COSTS.update({pair: 10 for a, b in _VOICING for pair in ((a, b), (b, a))})
_GAP = 20


def _cost(a, b):
    if a == b:
        return 0
    return _COSTS.get((a, b), 13 if a in _VOWELS and b in _VOWELS else _GAP)


def _aligned_costs(expected, decoded):
    """Minimum-cost ordered alignment, preferring a substitution on ties."""
    rows = [[j * _GAP for j in range(len(decoded) + 1)]]
    for i, a in enumerate(expected, 1):
        row, previous = [i * _GAP], rows[-1]
        for j, b in enumerate(decoded, 1):
            row.append(min(previous[j] + _GAP, row[-1] + _GAP, previous[j - 1] + _cost(a, b)))
        rows.append(row)
    i, j = len(expected), len(decoded)
    costs = []
    while i or j:
        if i and j and rows[i][j] == rows[i - 1][j - 1] + _cost(expected[i - 1], decoded[j - 1]):
            costs.append(rows[i][j] - rows[i - 1][j - 1])
            i -= 1
            j -= 1
        elif i and rows[i][j] == rows[i - 1][j] + _GAP:
            costs.append(_GAP)
            i -= 1
        else:
            costs.append(_GAP)
            j -= 1
    return costs[::-1]


def matches_prompt(expected, decoded, raw_ratio):
    """Keep the raw edit ratio for diagnostics. Only rescue well-supported readings."""
    if not expected or not decoded or raw_ratio > .6:
        return False
    if raw_ratio <= .3:
        return True
    length = max(len(expected), len(decoded))
    costs = _aligned_costs(expected, decoded)
    anchors = [i for i, cost in enumerate(costs) if cost <= 10]
    if not anchors:
        return False
    edge = max(anchors[0], len(costs) - 1 - anchors[-1])
    if raw_ratio <= .4:
        # A shared middle can otherwise hide an entire missing beginning or ending.
        return edge < max(5, math.ceil(length / 5))
    exact = [i for i, cost in enumerate(costs) if cost == 0]
    if (len(expected) < 7 or len(exact) < max(4, .4 * length) or len(anchors) < .6 * length
            or sum(costs) > .4 * _GAP * length or edge > 2):
        return False
    # Require exact evidence near both ends and no long unmatched run in between.
    exact_edge = max(exact[0], len(costs) - 1 - exact[-1])
    return (exact_edge < max(3, math.ceil(length / 4))
            and all(b - a - 1 <= max(3, math.ceil(length / 10)) for a, b in zip(anchors, anchors[1:])))


def limit_contradicted_scores(prediction, aligned, words, log_probs, consonant_variants,
                              targets, blank_id, recording_issue):
    """A weak forced path alone is insufficient to lower a score.

    Only cap a consonant in a fully supported word when even its variants
    are nearly absent and a different consonant or blank dominates the span.
    Leave the original MLP prediction available for inspection.
    """
    adjusted = prediction.copy()
    if recording_issue:
        return adjusted
    consonant_ids = {i for ids in consonant_variants.values() for i in ids}
    for k, span in enumerate(aligned):
        ids = consonant_variants.get(span['base_phone'])
        if not ids or words[span['word_index']]['reason'] or round(float(prediction[k]), 4) <= 1.4:
            continue
        start, end = span['start_frame'], span['end_frame_exclusive']
        # Allow a two-frame timing error on either side of the CTC path.
        peak = np.exp(log_probs[max(0, start - 2):end + 2, ids]).sum(axis=1).max()
        if peak >= .001:
            continue
        i = span['target_index']
        neighbors = targets[max(0, i - 1):i + 2]
        frames = log_probs[start:end]
        for frame in frames:
            winner = int(frame.argmax())
            if frame[winner] < math.log(.90):
                continue
            competing = winner in consonant_ids and winner not in neighbors
            missing = winner == blank_id and peak < .0001
            if competing or missing:
                adjusted[k] = 1.4
                break
    return adjusted
