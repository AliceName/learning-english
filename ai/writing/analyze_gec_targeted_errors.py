"""Detailed ERRANT drill-down for verb tense, prepositions, articles and 530 unusual pairs."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")
DATA = ROOT / ".cache" / "prepared" / "wi2024-bea2019-20261117-v1"
OUT = ROOT.parent.parent / "reports" / "gec-data-analysis-20261121"
PREPARATION = ROOT.parent.parent / "reports" / "gec-mixture-20261117" / "preparation.json"
REPORT = OUT / "targeted_analysis.md"
BATCH = 128
EXAMPLES_PER_KEY = 5
AUX = {"be", "do", "have", "will", "would", "shall", "should", "can", "could", "may", "might", "must"}


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def token_info(doc):
    lexical = [t for t in doc if not t.is_space and not t.is_punct]
    verbs = [t for t in lexical if t.pos_ in {"VERB", "AUX"}]
    tense = []
    for t in verbs:
        tenses = list(t.morph.get("Tense"))
        if tenses:
            tense.extend(tenses)
    aux = [t for t in verbs if t.pos_ == "AUX" or t.lemma_.lower() in AUX]
    if aux and not any(t.pos_ == "VERB" for t in verbs):
        aux_class = "aux_only_or_modal"
    else:
        aux_class = "contains_auxiliary" if aux else "no_auxiliary"
    return verbs, sorted(set(tense)), aux_class


def classify_tense(edit, source_doc, target_doc):
    orig = edit.o_str.strip()
    corr = edit.c_str.strip()
    odoc = source_doc[edit.o_start:edit.o_end]
    cdoc = target_doc[edit.c_start:edit.c_end]
    overbs, otenses, oaux = token_info(odoc)
    cverbs, ctenses, caux = token_info(cdoc)
    etype = str(edit.type)
    if etype.startswith("M:") and ("VERB" in etype or any(t.lemma_.lower() in AUX for t in cverbs)):
        kind = "Missing auxiliary" if caux == "contains_auxiliary" or caux == "aux_only_or_modal" else "Missing verb (inspect)"
    elif etype.startswith("U:") and ("VERB" in etype or any(t.lemma_.lower() in AUX for t in overbs)):
        kind = "Unnecessary auxiliary" if oaux == "contains_auxiliary" or oaux == "aux_only_or_modal" else "Unnecessary verb (inspect)"
    elif "TENSE" in etype or (otenses and ctenses and otenses != ctenses):
        if "Past" in otenses and "Pres" in ctenses:
            kind = "Past → Present"
        elif "Pres" in otenses and "Past" in ctenses:
            kind = "Present → Past"
        elif "Pres" in otenses and ("Perf" in {x for t in cverbs for x in t.morph.get("Aspect")} or caux == "contains_auxiliary"):
            kind = "Present → Present Perfect/auxiliary construction"
        elif "Past" in otenses and ("Perf" in {x for t in cverbs for x in t.morph.get("Aspect")} or caux == "contains_auxiliary"):
            kind = "Past → Past Perfect/auxiliary construction"
        elif not orig:
            kind = "Missing auxiliary/verb (inspect)"
        elif not corr:
            kind = "Unnecessary auxiliary/verb (inspect)"
        else:
            kind = "Other/unclear tense edit"
    else:
        kind = "Verb edit requiring context"
    return kind, orig, corr, " ".join(odoc.text.split()), " ".join(cdoc.text.split())


def write_csv(path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


def snippet(text, start, end, window=5):
    words = text.split()
    lo, hi = max(0, start-window), min(len(words), end+window)
    return " ".join(words[lo:hi])


def main():
    import errant
    OUT.mkdir(parents=True, exist_ok=True)
    prep = json.loads(PREPARATION.read_text(encoding="utf-8"))
    annotator = errant.load("en")
    counters = {s: {g: Counter() for g in ("tense", "preposition", "article")} for s in ("train", "dev")}
    details = {s: {g: {} for g in ("tense", "preposition", "article")} for s in ("train", "dev")}
    examples = {s: {g: {} for g in ("tense", "preposition", "article")} for s in ("train", "dev")}
    tense_paragraphs = {s: [] for s in ("train", "dev")}
    anomalous = []
    total_rows = Counter()
    for split in ("train", "dev"):
        path = DATA / f"gec-{split}.jsonl"
        if digest(path) != prep["prepared_files_sha256"][path.name]:
            raise ValueError(f"Pinned input hash mismatch: {path}")
        pending = []
        processed = 0
        def process(rows):
            nonlocal processed
            docs = iter(annotator.nlp.pipe([" ".join(r[k].split()) for r in rows for k in ("text", "corrected_text")], batch_size=128))
            for row in rows:
                source_doc, target_doc = next(docs), next(docs)
                edits = [] if source_doc.text == target_doc.text else annotator.annotate(source_doc, target_doc)
                source, target = row.get("text", ""), row.get("corrected_text", "")
                total_rows[split] += 1
                changed = " ".join(source.split()) != " ".join(target.split())
                stripped_same = re.sub(r"[^\w]", "", source.casefold()) == re.sub(r"[^\w]", "", target.casefold())
                if split == "train" and changed and not edits:
                    punctuation_case = stripped_same
                    suggestion = "normalization_candidate" if punctuation_case else "pair_requires_content_review"
                    anomalous.append({"id": row.get("id", ""), "source_corpus": row.get("source_corpus", ""),
                        "source": source, "corrected_text": target, "errant_edit_count": 0,
                        "automatic_finding": "source_target_differ_but_ERRANT_found_no_edit",
                        "review_suggestion_only": suggestion, "allowed_review_decisions": "valid_keep|normalize|source_error|target_error|unsuitable_for_GEC",
                        "reviewer_decision": "", "reviewer_notes": ""})
                tense_edits = []
                for edit in edits:
                    typ = str(edit.type)
                    if "VERB" in typ:
                        kind, orig, corr, _, _ = classify_tense(edit, source_doc, target_doc)
                        if "TENSE" in typ or kind != "Verb edit requiring context":
                            group = "tense"
                            key = (kind, orig or "∅", corr or "∅")
                            counters[split][group][key] += 1
                            details[split][group][key] = details[split][group].get(key, 0) + 1
                            ex = examples[split][group].setdefault(key, [])
                            if len(ex) < EXAMPLES_PER_KEY:
                                ex.append({"id": row.get("id", ""), "source_corpus": row.get("source_corpus", ""),
                                           "source": source, "corrected_text": target, "edit_source": orig, "edit_target": corr})
                            tense_edits.append((edit.o_start, edit.o_end, edit.c_start, edit.c_end, kind, orig, corr))
                    if "PREP" in typ:
                        orig, corr = edit.o_str.strip(), edit.c_str.strip()
                        action = "missing_preposition" if typ.startswith("M:") else "unnecessary_preposition" if typ.startswith("U:") else "replacement_or_other"
                        key = (action, orig or "∅", corr or "∅")
                        counters[split]["preposition"][key] += 1
                        details[split]["preposition"][key] = details[split]["preposition"].get(key, 0) + 1
                        ex = examples[split]["preposition"].setdefault(key, [])
                        if len(ex) < EXAMPLES_PER_KEY:
                            ex.append({"id": row.get("id", ""), "source_corpus": row.get("source_corpus", ""),
                                "source": source, "corrected_text": target, "context": snippet(source, edit.o_start, edit.o_end),
                                "edit_source": orig, "edit_target": corr})
                    if "DET" in typ:
                        orig, corr = edit.o_str.strip(), edit.c_str.strip()
                        o_words, c_words = re.findall(r"[a-z]+", orig.casefold()), re.findall(r"[a-z]+", corr.casefold())
                        articles = {"a", "an", "the"}
                        oa, ca = [x for x in o_words if x in articles], [x for x in c_words if x in articles]
                        if oa or ca:
                            if not oa and ca:
                                kind = "Missing " + "/".join(ca)
                            elif oa and not ca:
                                kind = "Unnecessary " + "/".join(oa)
                            elif oa != ca:
                                kind = "Article replacement: " + "/".join(oa) + " → " + "/".join(ca)
                            else:
                                kind = "Article in mixed determiner edit"
                            key = (kind, orig or "∅", corr or "∅")
                            counters[split]["article"][key] += 1
                            details[split]["article"][key] = details[split]["article"].get(key, 0) + 1
                            ex = examples[split]["article"].setdefault(key, [])
                            if len(ex) < EXAMPLES_PER_KEY:
                                ex.append({"id": row.get("id", ""), "source_corpus": row.get("source_corpus", ""),
                                    "source": source, "corrected_text": target, "context": snippet(source, edit.o_start, edit.o_end),
                                    "edit_source": orig, "edit_target": corr})
                if len(re.findall(r"[.!?](?:\s|$)", source)) >= 2 and len(tense_edits) >= 2:
                    if len(tense_paragraphs[split]) < 1000:
                        tense_paragraphs[split].append({"id": row.get("id", ""), "source_corpus": row.get("source_corpus", ""),
                            "tense_edit_count": len(tense_edits), "source": source, "corrected_text": target,
                            "tense_edits": "; ".join(f"{k}: {o or '∅'} → {c or '∅'}" for _,_,_,_,k,o,c in tense_edits)})
            processed += len(rows)
            state_path = OUT / "targeted_analysis_state.json"
            state_path.write_text(json.dumps({"stage":"scanning","split":split,"processed":processed,
                "total":82153 if split == "train" else 10654,"utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime())}, indent=2),encoding="utf-8")
        with path.open(encoding="utf-8-sig") as f:
            for line in f:
                if line.strip():
                    pending.append(json.loads(line))
                if len(pending) >= BATCH:
                    process(pending)
                    pending.clear()
        if pending:
            process(pending)
        (OUT / "targeted_analysis_state.json").write_text(json.dumps({"stage":"completed_split","split":split,"rows":total_rows[split],"utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime())}, indent=2), encoding="utf-8")

    for group in ("tense", "preposition", "article"):
        rows=[]
        for split in ("train", "dev"):
            for key,count in details[split][group].items():
                kind, orig, corr = key
                for ex in examples[split][group][key]:
                    rows.append({"split":split,"category":kind,"count_for_category":count,"edit_source":orig,"edit_target":corr,**ex})
        write_csv(OUT / f"{group}_detailed_edits.csv", rows, ["split","category","count_for_category","edit_source","edit_target","id","source_corpus","source","corrected_text","context"])
        summary_rows=[]
        for split in ("train", "dev"):
            if group == "preposition":
                fields = ["split", "category", "edit_source", "edit_target", "count"]
                summary_rows.extend({"split":split,"category":k[0],"edit_source":k[1],"edit_target":k[2],"count":v}
                                    for k,v in details[split][group].items())
            else:
                fields = ["split", "category", "edit_source", "edit_target", "count"]
                summary_rows.extend({"split":split,"category":k[0],"edit_source":k[1],"edit_target":k[2],"count":v}
                                    for k,v in details[split][group].items())
        write_csv(OUT / f"{group}_transition_summary.csv", summary_rows, fields)
    write_csv(OUT / "multi_sentence_tense_examples.csv", [dict(split=s,**r) for s in ("train","dev") for r in tense_paragraphs[s]],
              ["split","id","source_corpus","tense_edit_count","source","corrected_text","tense_edits"])
    write_csv(OUT / "train_530_pair_review.csv", anomalous,
              ["id","source_corpus","source","corrected_text","errant_edit_count","automatic_finding","review_suggestion_only","allowed_review_decisions","reviewer_decision","reviewer_notes"])

    q=json.loads((OUT/"dataset_quality.json").read_text(encoding="utf-8"))
    expected=q["splits"]["train"]["stats"]["changed_pairs_without_errant_edits"]
    if len(anomalous) != expected:
        raise RuntimeError(f"Review queue count mismatch: {len(anomalous)} != {expected}")
    report=["# Giai đoạn 3.5 — Phân tích chi tiết trước khi train", "",
      "Phân tích dùng bản train/dev đã khóa checksum; các nhãn và nhóm dưới đây là gợi ý tự động bằng ERRANT/spaCy, không thay cho duyệt ngữ cảnh.", "",
      "## 3.5.1 Verb Tense", "",
      f"Số edit ERRANT `VERB:TENSE` trong train/dev lần lượt là {q['splits']['train']['edit_counts_by_group']['Verb Tense']:,} và {q['splits']['dev']['edit_counts_by_group']['Verb Tense']:,}. Bảng tổng hợp theo dạng chuyển: [tense_transition_summary.csv](tense_transition_summary.csv); ví dụ source/target: [tense_detailed_edits.csv](tense_detailed_edits.csv).",
      f"Các ví dụ nhiều câu có ít nhất hai edit động từ liên quan thì: train {len(tense_paragraphs['train']):,}, dev {len(tense_paragraphs['dev']):,} (tệp [multi_sentence_tense_examples.csv](multi_sentence_tense_examples.csv); kết quả bị giới hạn tối đa 1.000 ví dụ mỗi split).",
      "Phân loại Present/Past/Perfect dựa trên phân tích hình thái tự động; động từ phụ thuộc ngữ cảnh dài có thể bị gắn nhóm chưa rõ.", "",
      "## 3.5.2 Prepositions", "",
      f"Tổng edit ERRANT thuộc Prepositions: train {q['splits']['train']['edit_counts_by_group']['Prepositions']:,}, dev {q['splits']['dev']['edit_counts_by_group']['Prepositions']:,}. Bảng tần suất theo cặp thêm/bỏ/thay: [preposition_transition_summary.csv](preposition_transition_summary.csv); ví dụ có ngữ cảnh: [preposition_detailed_edits.csv](preposition_detailed_edits.csv). Các collocation như interested in, depend on, arrive at/in cần được người duyệt xác nhận trong ngữ cảnh.", "",
      "## 3.5.3 Articles", "",
      f"Tổng edit ERRANT DET: train {q['splits']['train']['edit_counts_by_group']['Articles']:,}, dev {q['splits']['dev']['edit_counts_by_group']['Articles']:,}. Bảng tần suất theo loại `a/an/the`: [article_transition_summary.csv](article_transition_summary.csv); ví dụ source/target: [article_detailed_edits.csv](article_detailed_edits.csv). Một phần DET là từ hạn định khác, nên không được tính nhầm thành article.", "",
      "Recall 2,27% đã nêu là từ bộ chẩn đoán model trước đó; tập con dữ liệu và giao thức đánh giá khác với thống kê edit train/dev ở đây.", "",
      "## 3.5.4 Kiểm duyệt 530 cặp", "",
      f"Đã tách đủ {len(anomalous):,}/{expected:,} cặp train khác nhau nhưng ERRANT không tìm được edit: [train_530_pair_review.csv](train_530_pair_review.csv). Tệp giữ nguyên source/target, có cột quyết định và ghi chú để trống cho reviewer. `review_suggestion_only` chỉ hướng dẫn ưu tiên xem (ví dụ chuẩn hóa dấu câu/hoa thường), không phải nhãn quyết định; không dòng nào bị xóa hay tự xác nhận hợp lệ.",
      "Các lựa chọn quyết định đề nghị cho người duyệt: valid_keep, normalize, source_error, target_error, unsuitable_for_GEC. Chỉ cập nhật `reviewer_decision` sau khi đã xem cặp câu và nguồn dữ liệu.", "",
      "## Giới hạn", "",
      "ERRANT/spaCy có thể phân loại sai hoặc không giải được edit phụ thuộc đoạn văn. Những mục có tần suất cao nên kiểm tra ngẫu nhiên theo nhóm trước khi dùng để cân bằng dữ liệu train.", ""]
    REPORT.write_text("\n".join(report),encoding="utf-8")
    print(json.dumps({"stage":"completed","rows":dict(total_rows),"review_530":len(anomalous),"paragraph_tense_examples":{s:len(tense_paragraphs[s]) for s in tense_paragraphs},"report":str(REPORT)},indent=2))


if __name__ == "__main__":
    main()
