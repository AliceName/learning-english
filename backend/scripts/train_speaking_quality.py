"""Train the supplemental Speaking models locally, never on the benchmark speakers.

Run in the EnglishPronunciationTraining environment. See SPEAKING.md for usage.
The optional CTC cache is produced by the same inference pipeline, with neither
teacher scores nor utterance identity as model inputs.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'speaking-ai'))
from evaluate_l2_arctic import SPLITS, manual_words, positions, recordings
from pronunciation_quality import (CONSONANTS, DETECTOR_INPUTS, acoustic_summary, detector_input,
                                   features, model_id, sentence_inputs)


def check_split(name):
    if name not in (*SPLITS['dev'], 'so-train', 'so-validation'):
        raise ValueError('This split is reserved for evaluation or unknown')


def fit_detector(x, y, speakers):
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import LeaveOneGroupOut, cross_val_predict
    if len(np.unique(speakers)) < 2:
        raise ValueError('Need disjoint speakers to estimate false positives')
    classifier = LogisticRegression(C=1., solver='lbfgs', max_iter=500, tol=1e-8)
    held = cross_val_predict(classifier, x, y, groups=speakers, cv=LeaveOneGroupOut(),
                             method='predict_proba')[:, 1]
    classifier.fit(x, y)
    return dict(weights=classifier.coef_[0].tolist(), bias=float(classifier.intercept_[0])), held


def fit_sentence(x, expert):
    from scipy.optimize import nnls
    if not len(expert) or not np.all((expert >= 0) & (expert <= 100)):
        raise ValueError('Invalid expert targets')
    return nnls(x, 100-expert)[0].tolist()


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def audio_rows(root, corpus, split, labels):
    check_split(split)
    if split.startswith('so-'):
        manifest = root / 'data/manifests' / (split[3:] + '.jsonl')
        for line in manifest.read_text(encoding='utf8').splitlines():
            m = json.loads(line)
            uid = m['utterance_id']
            if m['split'] != split[3:] or labels[uid]['text'] != m['text']:
                raise ValueError('Different sentence or split')
            yield uid, (root / m['audio_path']).read_bytes(), m['text'], (labels[uid]['accuracy'] * 10, m)
    else:
        for speaker, uid, z, audio, text in recordings(corpus, [split]):
            raw = z.read(f'{speaker}/annotation/{uid}.TextGrid')
            yield uid, audio, text, manual_words(raw.decode('utf-16' if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig'))


def training_rows(root, corpus, cache):
    """Yield only reportable recordings, optionally reading local logits."""
    labels = read(root / 'speechocean762-main/resource/scores.json')
    engine = None
    saved = []
    for split in (*SPLITS['dev'], 'so-train', 'so-validation'):
        for uid, wav, text, target in audio_rows(root, corpus, split, labels):
            if cache:
                path = cache / split / (uid + '.json')
                if not path.exists():
                    # A filtered cache must explicitly account for every refusal.
                    raise ValueError(f'Missing cache entry {split}/{uid}')
                row = read(path)
                if (row['audioSha256'] != hashlib.sha256(wav).hexdigest() or row['text'] != text
                        or row['speaker'] != split or row['uid'] != uid):
                    raise ValueError('Acoustic cache input mismatch')
                if row.get('result', {}).get('interpretation', {}).get('feedbackMode') not in ('normal', 'limited_coverage'):
                    continue
                lp = np.load(path.with_suffix('.npy'), allow_pickle=False)
            else:
                from engine import SpeakingEngine, RecordingError
                if engine is None:
                    engine = SpeakingEngine(training_root=root)
                    engine.model.register_forward_hook(
                        lambda module, args, output: saved.append(output.logits[0].log_softmax(-1).cpu().numpy()))
                saved.clear()
                row = {'trace': {}}
                try:
                    row['result'] = engine.score(wav, text, trace=row['trace'])
                except RecordingError:
                    continue
                if row['result']['interpretation']['feedbackMode'] == 'record_again':
                    continue
                lp, = saved
            yield split, row, lp, target


def aligned_rows(row, lp, vocab, variants, blank):
    from gop_ctc import viterbi_align
    trace = row['trace']
    targets = [vocab[t] for t in trace['referenceTokens']]
    _, spans, _ = viterbi_align(lp, targets, blank)
    aligned = [{**p, **spans[p['target_index']]} for p in trace['supportedReferencePhones']]
    inputs = features(aligned, lp, variants, blank)
    words = row['result']['words']
    phones = [(w['index'], j, p) for w in words for j, p in enumerate(w['phones'])]
    for (w, _, p), a in zip(phones, aligned, strict=True):
        if w != a['word_index'] or p['sourcePhone'] != a['source_phone']:
            raise ValueError('Misaligned labels')
    return phones, inputs, aligned


def collect(root, corpus, cache):
    sys.path.insert(0, str(root/'scripts'))
    from training_common import config, snapshot_path
    vocab = read(snapshot_path(config()) / 'vocab.json')
    mapping = read(root/'configs/phone_mapping.json')
    variants = {base: [r['id'] for r in spec['reference_variants']] for base, spec in mapping['phones'].items()}
    versions = set()
    detector, controls, sentences = [], [], []
    for split, row, lp, target in training_rows(root, corpus, cache):
        check_split(split)
        result = row['result']
        versions.add(result['modelVersion'].split('-qa1-')[0])
        phones, rows, aligned = aligned_rows(row, lp, vocab, variants, mapping['ctc_blank_id'])
        if split.startswith('so-'):
            y, m = target
            scores = [p['score'] for _, _, p in phones]
            sentences.append((split, sentence_inputs(scores, acoustic_summary(rows)), y, m['speaker_id']))
            if split != 'so-validation' or m['reference_tokens'] != row['trace']['referenceTokens']:
                continue
            truth = {(p['word_index'], p['target_index'], p['base_phone']): p['teacher_score'] < 1.5
                     for p in m['supervised_phones']}
        else:
            truth = {k: error for k, (error, _) in positions(result, target).items()}
        for (w, j, p), feat, meta in zip(phones, rows, aligned, strict=True):
            if result['words'][w]['reason'] or feat['base'] not in CONSONANTS:
                continue
            is_control = split == 'so-validation'
            key = (w, meta['target_index'], feat['base']) if is_control else (w, j)
            if key in truth:
                old = p['score'] < 1.5 or feat['near'] < .01
                (controls if is_control else detector).append((split, detector_input(feat), int(truth[key]), old))
    if len(versions) != 1:
        raise ValueError('Need exactly one base model')
    return dict(base_version=versions.pop(), detector=detector, controls=controls, sentences=sentences)


def select_threshold(extra_risk, truth, good_control):
    """Use out-of-speaker additions, with a 1% budget on labelled good controls."""
    if len(good_control):
        for level in range(50, 100):
            cutoff = level / 100
            added = truth[extra_risk >= cutoff]
            if len(added) >= 20 and added.mean() >= .85 and np.mean(good_control >= cutoff) <= .01:
                return cutoff
    raise ValueError('No validated threshold for additional review cues')


def train(data):
    from scipy.special import expit
    from pronunciation_quality import candidates
    speakers, x, y, old = map(np.array, zip(*data['detector']))
    _, vx, vy, vold = map(np.array, zip(*data['controls']))
    model, oof = fit_detector(x, y, speakers)
    extra = candidates(x) & ~old
    control = expit(vx @ model['weights'] + model['bias'])
    good = np.where(candidates(vx) & ~vold, control, 0)[vy == 0]
    threshold = select_threshold(oof[extra], y[extra], good)
    added = y[extra & (oof >= threshold)]

    split, inputs, target, groups = map(np.array, zip(*data['sentences']))
    fit = split == 'so-train'
    valid = split == 'so-validation'
    if not fit.any() or not valid.any() or set(groups[fit]) & set(groups[valid]):
        raise ValueError('Require disjoint sentence training and validation speakers')
    weights = fit_sentence(inputs[fit], target[fit])
    raw = 100*(1-inputs[valid, 0]**2)
    scores = np.clip(100-inputs[valid] @ weights, 0, raw)
    before, after = [float(np.abs(pred-target[valid]).mean()) for pred in (raw, scores)]
    if after >= before:
        raise ValueError('Sentence calibration did not improve validation MAE')
    model.update(schema=1, base_version=data['base_version'], inputs=DETECTOR_INPUTS,
                 threshold=threshold, sentence=weights)
    model['id'] = model_id(model)
    return model, dict(sentence_train=int(fit.sum()), train_speakers=len(set(groups[fit])),
                       sentence_validation=int(valid.sum()), mae_before=before, mae_after=after,
                       detector_train=len(x), detector_errors=int(y.sum()), speakers=sorted(set(speakers)),
                       cross_speaker_added=len(added), cross_speaker_correct=int(added.sum()),
                       validation_good_consonants=len(good), additional_good_flagged=int((good>=threshold).sum()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--training-root', required=True, type=Path)
    parser.add_argument('--corpus', required=True, type=Path)
    parser.add_argument('--cache', type=Path, help='Optional local cache of baseline CTC outputs')
    parser.add_argument('--output', type=Path, required=True, help='New candidate JSON file')
    args = parser.parse_args()
    data = collect(args.training_root.resolve(), args.corpus, args.cache)
    model, metrics = train(data)
    print(json.dumps(metrics, indent=2))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf8') as f:
        json.dump(model, f, indent=2, allow_nan=False)
        f.write('\n')
    print(model['id'], args.output)


if __name__ == '__main__':
    main()
