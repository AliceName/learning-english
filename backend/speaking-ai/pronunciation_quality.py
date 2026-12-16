"""Versioned sentence calibration and supplementary consonant error detection.

All inputs come from the current recording. The small JSON model needs no
training data or scikit-learn at inference. Phone scores remain on their own
0-2 rubric, independently of the 0-100 sentence rubric.
"""
import hashlib
import json
import math
from pathlib import Path

import numpy as np


CONSONANTS = 'B CH D DH F G HH JH K L M N NG P R S SH T TH V W Y Z ZH'.split()
DETECTOR_INPUTS = ['near', 'peak', 'surprise', 'entropy', 'other', 'blank', 'initial', 'final',
                   'cluster', 'voiced_competitor'] + CONSONANTS
VOICE_PAIRS = [('B', 'P'), ('D', 'T'), ('G', 'K'), ('S', 'Z'), ('F', 'V'), ('TH', 'DH'), ('SH', 'ZH'), ('CH', 'JH')]
OPPOSITE = dict(VOICE_PAIRS + [(b, a) for a, b in VOICE_PAIRS])


def source_digest(path, *, crlf=False):
    """Reproduce the training snapshot's line endings on Windows and Linux."""
    data = Path(path).read_bytes().replace(b'\r\n', b'\n')
    return hashlib.sha256(data.replace(b'\n', b'\r\n') if crlf else data).hexdigest()


def features(aligned, log_probs, variants, blank_id):
    """Pool supported variants over each forced span with +/- two frames of slack."""
    lp = np.asarray(log_probs, dtype=np.float64)
    if not aligned or lp.ndim != 2 or not np.isfinite(lp).all():
        raise ValueError('Missing or invalid acoustic evidence')
    probs = np.exp(lp)
    entropy = -(probs * lp).sum(axis=1) / math.log(lp.shape[1])
    rows = []
    for i, phone in enumerate(aligned):
        base = phone['base_phone']
        ids = variants[base]
        start, end = phone['start_frame'], phone['end_frame_exclusive']
        window = probs[max(0, start - 2):end + 2]
        frames = probs[start:end]
        peak = min(1., float(frames[:, ids].sum(axis=1).max()))
        near = min(1., float(window[:, ids].sum(axis=1).max()))
        other = frames.copy()
        other[:, ids] = 0
        other[:, blank_id] = 0
        opposite = variants.get(OPPOSITE.get(base))
        initial = i == 0 or aligned[i-1]['word_index'] != phone['word_index']
        final = i == len(aligned)-1 or aligned[i+1]['word_index'] != phone['word_index']
        cluster = (not initial and aligned[i-1]['base_phone'] in CONSONANTS
                   or not final and aligned[i+1]['base_phone'] in CONSONANTS)
        rows.append(dict(base=base, near=near, peak=peak, surprise=-math.log(max(near, 1e-6))/math.log(1e6),
                         entropy=float(np.clip(entropy[start:end].mean(), 0, 1)), other=float(other.max()),
                         blank=float(frames[:, blank_id].max()), initial=initial, final=final, cluster=cluster,
                         voiced_competitor=float(frames[:, opposite].max()) if opposite else 0.))
    return rows


def detector_input(row):
    return [float(row[k]) if k not in CONSONANTS else float(row['base'] == k) for k in DETECTOR_INPUTS]


def acoustic_summary(rows):
    return round(float(np.mean([r['entropy'] for r in rows])), 8)


def sentence_inputs(scores, acoustic):
    if not len(scores) or not all(0 <= v <= 2 for v in scores) or not 0 <= acoustic <= 1:
        raise ValueError('Invalid sentence evidence')
    gap = max(0., 1 - math.fsum(scores) / (2 * len(scores)))
    return [math.sqrt(gap), 1 - min(scores) / 2, acoustic]


def sentence_score(scores, acoustic, weights):
    values = sentence_inputs(scores, acoustic)
    penalty = math.fsum(a*b for a, b in zip(values, weights, strict=True))
    # A sentence estimate cannot inflate a poor phone score.
    return round(max(0., min(100 - penalty, 50 * math.fsum(scores) / len(scores))), 2)


def candidates(x):
    """A likely omission or competing sound in a cluster, without a clear nearby variant."""
    near, blank, other, cluster = (x[..., DETECTOR_INPUTS.index(name)] for name in
                                  ('near', 'blank', 'other', 'cluster'))
    return (near < .5) & ((blank >= .5) | ((cluster > 0) & (other >= .5)))


def apply_quality(model, words, aligned, log_probs, variants, blank_id, retry):
    if retry:
        return None
    rows = features(aligned, log_probs, variants, blank_id)
    items = [(word, p) for word in words for p in word['phones']]
    for (word, phone), row in zip(items, rows, strict=True):
        if word['reason'] or row['base'] not in CONSONANTS or phone['score'] < 1.5 or phone.get('consonantReview'):
            continue
        x = np.asarray(detector_input(row))
        logit = np.dot(x, model['weights']) + model['bias']
        if candidates(x) and logit >= math.log(model['threshold'] / (1 - model['threshold'])):
            phone['detectorReview'] = True
    acoustic = acoustic_summary(rows)
    return sentence_score([p['score'] for _, p in items], acoustic, model['sentence']), acoustic


def model_id(document):
    payload = {k: v for k, v in document.items() if k != 'id'}
    return 'qa1-' + hashlib.sha256(json.dumps(payload, sort_keys=True, allow_nan=False).encode()).hexdigest()[:16]


def load_model(path, base_version):
    doc = json.loads(Path(path).read_text(encoding='utf8'))
    if (doc.get('schema') != 1 or doc.get('base_version') != base_version or doc.get('id') != model_id(doc)
            or doc.get('inputs') != DETECTOR_INPUTS or len(doc['weights']) != len(DETECTOR_INPUTS)
            or not 0 < doc['threshold'] < 1 or len(doc['sentence']) != 3
            or not all(math.isfinite(w) and w >= 0 for w in doc['sentence'])
            or not all(math.isfinite(w) for w in [*doc['weights'], doc['bias']])):
        raise ValueError('Invalid quality model or incompatible base scorer')
    return doc
