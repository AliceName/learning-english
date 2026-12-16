"""Bounded continuous-score calibration and conservative recording feedback."""
import json
import hashlib
import math
from pathlib import Path

import numpy as np


class ScoreCalibration:
    def __init__(self, document):
        if document.get('schema_version') != 1 or not str(document.get('calibration_id', '')).startswith('cal1-'):
            raise ValueError('Unknown score calibration artifact')
        payload = {k: v for k, v in document.items() if k != 'calibration_id'}
        expected_id = 'cal1-' + hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
        if document['calibration_id'] != expected_id:
            raise ValueError('Calibration artifact fingerprint mismatch')
        self.document = document
        self.spec = document['transform']
        self.threshold = float(document['practice_threshold'])
        self.minimum_coverage = float(document['minimum_coverage'])
        if not .25 <= self.threshold <= 1.95 or not 0 < self.minimum_coverage <= 1:
            raise ValueError('Invalid feedback thresholds')
        if self.spec['kind'] not in ('identity', 'affine', 'isotonic'):
            raise ValueError('Unsupported score calibration')
        if self.spec['kind'] == 'affine' and (not math.isfinite(self.spec['slope']) or self.spec['slope'] < 0 or not math.isfinite(self.spec['intercept'])):
            raise ValueError('Non-monotone affine calibration')
        if self.spec['kind'] == 'isotonic':
            x, y = np.asarray(self.spec['x']), np.asarray(self.spec['y'])
            if x.ndim != 1 or len(x) < 2 or x.shape != y.shape or not np.isfinite(x).all() or not np.isfinite(y).all() or not (np.diff(x) > 0).all() or not (np.diff(y) >= 0).all() or not ((0 <= y) & (y <= 2)).all():
                raise ValueError('Invalid monotone calibration knots')

    @classmethod
    def load(cls, path, *, scorer_sha256, mapping_sha256, reference_mapping_sha256, feature_signature):
        document = json.loads(Path(path).read_text(encoding='utf-8'))
        for key, expected in (('scorer_sha256', scorer_sha256), ('mapping_sha256', mapping_sha256), ('reference_mapping_sha256', reference_mapping_sha256), ('feature_signature', feature_signature)):
            if document.get(key) != expected:
                raise ValueError('Score calibration does not match the loaded scorer/reference: ' + key)
        return cls(document)

    def apply(self, values):
        values = np.asarray(values, dtype=np.float64)
        if values.ndim != 1 or not np.isfinite(values).all():
            raise ValueError('Invalid raw phoneme predictions')
        if self.spec['kind'] == 'affine':
            values = self.spec['slope'] * values + self.spec['intercept']
        elif self.spec['kind'] == 'isotonic':
            values = np.interp(values, self.spec['x'], self.spec['y'])
        return np.clip(values, 0, 2)

    def interpretation(self, coverage, recording_issue):
        return {'calibrationVersion': self.document['calibration_id'], 'calibrationMethod': self.spec['kind'],
                'practiceThreshold': self.threshold, 'reviewThreshold': max(1.5, self.threshold), 'thresholdFitted': self.document['threshold_fitted'],
                'minimumCoverage': self.minimum_coverage,
                'feedbackMode': 'record_again' if recording_issue else 'limited_coverage' if coverage < self.minimum_coverage else 'normal',
                'evidenceScope': self.document['evidence_scope']}


def mark_consonant_reviews(words, aligned, log_probs, consonant_variants, interpretation):
    """Attach optional listening cues, never a point penalty or a diagnosis.

    A forced CTC path can place a phone with almost no supporting signal.
    Require weak evidence even after pooling variants (e.g. T and its flap)
    and allowing two frames of timing uncertainty on either side (~40 ms).
    """
    if interpretation['feedbackMode'] == 'record_again':
        return
    scored = ((word, phone) for word in words for phone in word['phones'])
    for (word, phone), span in zip(scored, aligned, strict=True):
        ids = consonant_variants.get(span['base_phone'])
        if not ids or word['reason'] or phone['score'] < interpretation['reviewThreshold']:
            continue
        start = max(0, span['start_frame'] - 2)
        end = span['end_frame_exclusive'] + 2
        mass = np.exp(log_probs[start:end, ids]).sum(axis=1)
        if mass.max() < .01:
            phone['consonantReview'] = True


def build_feedback(words, coverage, interpretation):
    if interpretation['feedbackMode'] == 'record_again':
        if any(word.get('feedbackEligible') for word in words):
            return 'Xem điểm ở những từ có đủ tín hiệu. Hãy ghi âm lại để đánh giá cả câu.'
        return 'Bản ghi cần rõ hơn để đánh giá phát âm. Hãy nghe lại và ghi âm lại.'
    threshold = interpretation['practiceThreshold']
    targets = sorted((w for w in words if w['phones'] and min(p['score'] for p in w['phones']) < threshold),
                     key=lambda w: min(p['score'] for p in w['phones']))[:3]
    listen = [w for w in words if w['phones'] and threshold <= min(p['score'] for p in w['phones']) < 1.5]
    if targets:
        advice = 'Ưu tiên nghe mẫu và luyện lại: ' + ', '.join(w['text'] for w in targets) + '.'
    elif listen:
        advice = 'Có âm ở vùng cần nghe lại và so sánh với mẫu, chưa đủ căn cứ kết luận sai.'
    elif first_review := next((w for w in words if any(p.get('consonantReview') for p in w['phones'])), None):
        advice = (f'Bạn thử nghe lại phụ âm trong từ “{first_review["text"]}” và so sánh với mẫu. '
                  'Âm này có điểm cao nhưng tín hiệu chưa rõ. Gợi ý thử nghiệm này không làm giảm điểm.')
    else:
        advice = 'Chưa có âm đã chấm nào dưới ngưỡng gợi ý luyện lại. Bạn có thể nghe mẫu và đọc lại cả câu.'
    if interpretation['feedbackMode'] == 'limited_coverage':
        advice = f'Chỉ đánh giá được {coverage:.0%} số âm tham chiếu; chưa đủ phần được chấm để nhận xét toàn câu. ' + advice
    return advice + ' Phần chưa hỗ trợ không được xem là phát âm sai; điểm không xác định lỗi thay âm cụ thể.'
