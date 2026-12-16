"""Small, local presentation layer for the frozen GECToR veto. No new edits."""
from dataclasses import dataclass
from math import isfinite

DIRECT = .90
LIMIT = 3
SENTENCE_CUTS = (.35, .40, .45, .50, .55, .60, .65, .70, .75, .80, .85, .90)
BLOCKED = frozenset("no not never nobody none neither nothing nowhere nor without hardly rarely".split())
HINTS = {
    "SPELL": "Bạn thử kiểm tra lại chính tả trong câu này.",
    "PREP": "Bạn thử đọc lại cụm từ có giới từ trong câu này.",
    "DET": "Bạn thử kiểm tra từ đứng trước danh từ, chẳng hạn a, an hoặc the.",
    "VERB:SVA": "Chủ ngữ và động từ trong câu đã hòa hợp với nhau chưa?",
    "VERB:TENSE": "Bạn thử so sánh thì của động từ với mốc thời gian trong câu.",
    "VERB:FORM": "Bạn thử kiểm tra dạng động từ đi cùng từ đứng trước nó.",
    "NOUN:NUM": "Danh từ trong câu nên ở số ít hay số nhiều?",
    "ORTH": "Bạn thử kiểm tra cách viết hoa và khoảng cách giữa các từ.",
    "PUNCT": "Bạn thử đọc lại chỗ ngắt câu. Dấu câu có giúp ý rõ hơn không?",
}
DEFAULT_HINT = "Bạn thử đọc lại câu và kiểm tra xem cách diễn đạt đã đúng ý mình chưa."


@dataclass(frozen=True)
class Focus:
    index: int
    edit: tuple
    kind: str
    score: float
    direct: bool


def focus(index, row, kept, threshold):
    """One focus per sentence. Never infer probabilities from GECToR rank alone."""
    if row["status"] != "ok" or not kept:
        return None
    kept = set(map(tuple,kept))
    categories = {(a,b,v):cat for a,b,cat,v in row["base"] if cat not in ("UNK","noop")}
    choices = []
    for a,b,value,p,_ in row["proposals"]:
        edit = (a,b,value)
        if (edit not in kept or edit not in categories or not isfinite(p)
                or not threshold <= p <= 1 or not 0 <= a <= b <= len(row["words"])):
            continue
        old = " ".join(row["words"][a:b])
        if old==value or {old.casefold(),value.casefold()} & BLOCKED:
            continue
        kind = categories[edit].partition(":")[2]
        # Restrict direct feedback to a single lexical replacement, never deletion or punctuation.
        direct = (p>=DIRECT and b==a+1 and old.isalpha() and value.isalpha() and
                  not (a>0 and old.istitle() and old.casefold()!=value.casefold()))
        choices.append(Focus(index,edit,kind,p,direct))
    return max(choices,key=lambda c:(c.direct,c.score,-c.edit[0]),default=None)


def prioritize(items):
    selected = sorted((i for i in items if i),key=lambda c:(not c.direct,-c.score,c.index))[:LIMIT]
    return sorted(selected,key=lambda c:c.index)


def expose(item, sentence, start, end, tokens):
    """Return only feedback safe to display. Offsets refer to the submitted UTF-16 string."""
    from inference import utf16_offset
    a,b,value = item.edit
    payload = dict(mode="review",start=start,end=end,message=HINTS.get(item.kind,DEFAULT_HINT))
    if item.direct:
        token = tokens[a]
        i = token.idx
        j = i+len(token.text)
        if sentence[i:j]!=token.text:
            raise ValueError("Token drift")
        payload.update(mode="suggest",original=token.text,suggestion=value,
                       targetStart=start+utf16_offset(sentence,i),targetEnd=start+utf16_offset(sentence,j))
    return payload
