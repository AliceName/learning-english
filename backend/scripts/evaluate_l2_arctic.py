"""Offline L2-ARCTIC v5 comparison. Run score before compare, with disjoint speakers.

Manual TextGrids are only opened by compare. They contain categorical phone
deviations, not grades. Never turn these results into a sentence score.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
from zipfile import ZipFile


SPLITS = {'dev': ('HQTV', 'PNV'), 'heldout': ('THV', 'TLV')}


def manual_words(text):
    """Read the long Praat format used by the release. Ignore the comment tier."""
    tiers = {}
    for chunk in re.split(r'(?m)^\s*item \[\d+\]:', text)[1:]:
        name = re.search(r'name\s*=\s*"([^"]*)"', chunk)[1].lower().strip()
        if name not in ('words', 'phones'):
            continue
        intervals = re.findall(r'intervals \[\d+\]:\s*xmin = (\S+)\s*xmax = (\S+)\s*text = "(.*)"', chunk)
        if name in tiers or len(intervals) != int(re.search(r'intervals: size = (\d+)', chunk)[1]):
            raise ValueError('Incomplete or duplicate TextGrid tier: ' + name)
        tiers[name] = [(float(s), float(e), label.strip()) for s, e, label in intervals]

    words = [(s, e, w.lower(), []) for s, e, w in tiers['words'] if w.lower() not in ('', 'sp', 'sil')]
    for start, end, label in tiers['phones']:
        fields = [part.upper().strip() for part in label.split(',')]
        if fields[0] in ('', 'SP', 'SIL'):
            continue  # Includes insertions, which have no canonical position.
        owners = [phones for s, e, _, phones in words if s <= (start + end) / 2 < e]
        if len(owners) != 1:
            continue
        if len(fields) != 1 and (len(fields) != 3 or fields[-1] not in ('S', 'D')):
            # Keep the word unmatchable rather than silently dropping a bad label.
            owners[0].append((None, None))
        else:
            owners[0].append((fields[0].rstrip('012'), len(fields) == 3))
    return [(word, phones) for _, _, word, phones in words]


def positions(result, labels):
    """Compare by word and canonical offset, never by predicted timestamps."""
    if not result or [w['text'].lower() for w in result['words']] != [w for w, _ in labels]:
        return {}
    info = result['interpretation']
    pairs = {}
    for i, (word, (_, expected)) in enumerate(zip(result['words'], labels, strict=True)):
        if word['reason'] or (info['feedbackMode'] == 'record_again' and not word.get('feedbackEligible')):
            continue
        if [p['sourcePhone'].rstrip('012') for p in word['phones']] != [p for p, _ in expected]:
            continue
        for j, (phone, (_, error)) in enumerate(zip(word['phones'], expected, strict=True)):
            cue = (phone['score'] < info['reviewThreshold'] or bool(phone.get('consonantReview'))
                   or bool(phone.get('detectorReview')))
            pairs[i, j] = error, cue
    return pairs


def metrics(pairs):
    counts = Counter(pairs)
    tp, fp, fn = counts[True, True], counts[False, True], counts[True, False]
    return dict(positions=counts.total(), tp=tp, fp=fp, fn=fn, tn=counts[False, False],
                precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None)


def extra_cue_stats(labels):
    # This subset contains only predicted positives. Recall needs the full denominator.
    count, matched = len(labels), sum(labels)
    return dict(count=count, matched=matched, unmatched=count - matched,
                precision=matched / count if count else None)


def recordings(source, speakers):
    for who in speakers:
        with ZipFile(source / (who + '.zip')) as archive:
            ids = sorted(Path(name).stem for name in archive.namelist()
                         if re.fullmatch(who + r'/annotation/arctic_[ab]\d{4}\.TextGrid', name))
            if len(ids) != 150 or len(set(ids)) != 150:
                raise ValueError(f'{who}: expected 150 unique manually annotated items')
            for uid in ids:
                audio = archive.read(f'{who}/wav/{uid}.wav')
                text = archive.read(f'{who}/transcript/{uid}.txt').decode('utf-8-sig').strip()
                yield who, uid, archive, audio, text


def score(source, speakers, run):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'speaking-ai'))
    from engine import RecordingError, SpeakingEngine
    engine = SpeakingEngine()
    for who in speakers:
        (run / who).mkdir(parents=True, exist_ok=False)
    for who, uid, _, audio, text in recordings(source, speakers):
        row = dict(speaker=who, id=uid, audioSha256=hashlib.sha256(audio).hexdigest(),
                   textSha256=hashlib.sha256(text.encode()).hexdigest(), trace={})
        try:
            row['result'] = engine.score(audio, text, trace=row['trace'])
        except RecordingError as exc:
            row.update(error=str(exc), issue=exc.recording_issue)
        (run / who / (uid + '.json')).write_text(json.dumps(row, allow_nan=False), encoding='utf-8')


def prediction(directory, who, uid, audio, text):
    row = json.loads((directory / who / (uid + '.json')).read_text(encoding='utf-8'))
    if (row['speaker'], row['id'], row['audioSha256']) != (who, uid, hashlib.sha256(audio).hexdigest()):
        raise ValueError('Different input recording: ' + who + '/' + uid)
    if row['textSha256'] != hashlib.sha256(text.encode()).hexdigest():
        raise ValueError('Different reference: ' + who + '/' + uid)
    return row['trace']['modelVersion'], row.get('result')


def compare(source, speakers, baseline, run):
    status = [Counter(), Counter()]
    versions = [set(), set()]
    before, after, extra = [], [], []
    stats = Counter()
    for who, uid, archive, audio, text in recordings(source, speakers):
        data = archive.read(f'{who}/annotation/{uid}.TextGrid')
        labels = manual_words(data.decode('utf-16' if data[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8-sig'))
        stats['recordings'] += 1
        stats['reference_phones'] += sum(len(phones) for _, phones in labels)
        results = []
        for i, directory in enumerate((baseline, run)):
            version, value = prediction(directory, who, uid, audio, text)
            versions[i].add(version)
            status[i][value['interpretation']['feedbackMode'] if value else 'rejected'] += 1
            results.append(value)
        old, new = results
        stats['newly_scored'] += int(not old and bool(new))
        stats['lost'] += int(bool(old) and not new)
        stats['changed_overall'] += int(bool(old and new) and old['overallScore'] != new['overallScore'])
        left, right = positions(old, labels), positions(new, labels)
        stats['before_comparable'] += len(left)
        stats['after_comparable'] += len(right)
        stats['all_consonant_cues'] += sum(phone.get('consonantReview') is True
                                            for word in (new or {}).get('words', []) for phone in word['phones'])
        for key in left.keys() & right.keys():
            before.append(left[key])
            after.append(right[key])
            if not left[key][1] and right[key][1]:
                extra.append(right[key][0])
    if any(len(values) != 1 for values in versions):
        raise ValueError('One model version per run required')
    return dict(speakers=speakers, versions=[next(iter(v)) for v in versions], counts=stats,
                status_before=status[0], status_after=status[1], paired_before=metrics(before),
                paired_after=metrics(after), additional_paired_cues=extra_cue_stats(extra))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('score', 'compare'))
    parser.add_argument('--corpus', type=Path, required=True)
    parser.add_argument('--split', choices=SPLITS, default='dev')
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    speakers = SPLITS[args.split]
    if args.action == 'score':
        score(args.corpus, speakers, args.run)
    else:
        if not args.baseline or not args.report:
            parser.error('compare requires --baseline and --report')
        summary = compare(args.corpus, speakers, args.baseline, args.run)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open('x', encoding='utf-8') as stream:
            json.dump(summary, stream, indent=2)
        print(json.dumps(summary, indent=2))
