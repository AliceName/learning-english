"""Stream ERRANT labels and structural quality checks for the frozen GEC train/dev pair files."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.environ.setdefault("HF_HOME", str(ROOT / ".cache" / "huggingface"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("OMP_NUM_THREADS", "2")
os.environ.setdefault("MKL_NUM_THREADS", "2")

DATA = ROOT / ".cache" / "prepared" / "wi2024-bea2019-20261117-v1"
PREPARATION = ROOT.parent.parent / "reports" / "gec-mixture-20261117" / "preparation.json"
OUT = ROOT.parent.parent / "reports" / "gec-data-analysis-20261121"
GROUPS = ("Verb Tense", "Subject-Verb Agreement", "Verb Form", "Articles", "Prepositions", "Singular/Plural", "Other")
BATCH_ROWS = 32


def normalized(value: str) -> str:
    return " ".join(value.split()).casefold()


def group_for(error_type: str) -> str:
    suffix = error_type.split(":", 1)[-1] if ":" in error_type else error_type
    if suffix.endswith("VERB:TENSE"):
        return "Verb Tense"
    if suffix.endswith("VERB:SVA"):
        return "Subject-Verb Agreement"
    if suffix.endswith("VERB:FORM"):
        return "Verb Form"
    if suffix.endswith("DET"):
        return "Articles"
    if suffix.endswith("PREP"):
        return "Prepositions"
    if suffix.endswith("NOUN:NUM"):
        return "Singular/Plural"
    return "Other"


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def state(stage, split, processed, total, message=""):
    data = {"stage": stage, "split": split, "processed": processed, "total": total,
            "updatedUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "message": message}
    temp = OUT / "analysis_state.tmp"
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temp.replace(OUT / "analysis_state.json")


def csv_write(path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def count_lines(path):
    with path.open("rb") as stream:
        return sum(1 for line in stream if line.strip())


def svg_chart(distributions, path):
    width, height = 1080, 550
    left, right, top, bottom = 90, 40, 70, 120
    plot_w, plot_h = width-left-right, height-top-bottom
    max_pct = max((row["pct_of_split_edits"] for split in distributions.values() for row in split), default=0)
    max_tick = max(5, int((max_pct + 4.999) // 5) * 5)
    bar_group_w = plot_w / len(GROUPS)
    bar_w = min(42, bar_group_w * .28)
    colors = {"train": "#2563eb", "dev": "#f97316"}
    labels = {"Verb Tense": "Verb tense", "Subject-Verb Agreement": "SVA", "Verb Form": "Verb form",
              "Articles": "Articles", "Prepositions": "Prepositions", "Singular/Plural": "Singular/plural", "Other": "Other"}
    lookup = {split: {r["error_group"]: r["pct_of_split_edits"] for r in rows if r["source_corpus"] == "all" and r["errant_type"] == "ALL"}
              for split, rows in distributions.items()}
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="#ffffff"/>',
             '<text x="90" y="34" font-family="Arial,sans-serif" font-size="23" font-weight="bold">ERRANT error distribution by split</text>']
    for tick in range(0, max_tick+1, 5):
        y = top + plot_h - tick / max_tick * plot_h
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{left+plot_w}" y2="{y:.1f}" stroke="#d1d5db"/>')
        parts.append(f'<text x="{left-12}" y="{y+5:.1f}" text-anchor="end" font-family="Arial,sans-serif" font-size="13">{tick}%</text>')
    parts.append(f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top+plot_h}" stroke="#111827"/>')
    parts.append(f'<line x1="{left}" y1="{top+plot_h}" x2="{left+plot_w}" y2="{top+plot_h}" stroke="#111827"/>')
    for i, group in enumerate(GROUPS):
        center = left + (i+.5)*bar_group_w
        for offset, split in ((-bar_w*.55, "train"), (bar_w*.55, "dev")):
            pct = lookup.get(split, {}).get(group, 0)
            bar_h = pct / max_tick * plot_h
            x, y = center + offset - bar_w/2, top + plot_h - bar_h
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bar_h:.1f}" fill="{colors[split]}"/>')
            parts.append(f'<text x="{x+bar_w/2:.1f}" y="{max(top+12,y-5):.1f}" text-anchor="middle" font-family="Arial,sans-serif" font-size="11">{pct:.1f}</text>')
        parts.append(f'<text x="{center:.1f}" y="{top+plot_h+25}" text-anchor="middle" font-family="Arial,sans-serif" font-size="12">{labels[group]}</text>')
    parts.extend([f'<rect x="{left+plot_w-170}" y="{top-25}" width="12" height="12" fill="{colors["train"]}"/>',
                  f'<text x="{left+plot_w-151}" y="{top-14}" font-family="Arial,sans-serif" font-size="13">Train</text>',
                  f'<rect x="{left+plot_w-90}" y="{top-25}" width="12" height="12" fill="{colors["dev"]}"/>',
                  f'<text x="{left+plot_w-71}" y="{top-14}" font-family="Arial,sans-serif" font-size="13">Dev</text>',
                  f'<text x="{left}" y="{height-25}" font-family="Arial,sans-serif" font-size="12">Percent of ERRANT edits; labels within each bar are percentages.</text>', '</svg>'])
    path.write_text("\n".join(parts), encoding="utf-8")


def analyze_split(split, path, annotator, expected_hash):
    if sha256(path) != expected_hash:
        raise ValueError(f"Input hash differs from pinned preparation: {path}")
    total = count_lines(path)
    stats = Counter()
    source_targets = {}
    source_keys = set()
    ids, users = set(), set()
    corpus_edits = defaultdict(Counter)
    corpus_pairs = defaultdict(Counter)
    corpus_types = defaultdict(Counter)
    corpus_rows = Counter()
    pair_review = []
    pending = []
    processed = 0

    def process_batch(rows):
        nonlocal processed
        texts = [" ".join(value.split()) for row in rows for value in (row["text"], row["corrected_text"])]
        docs = iter(annotator.nlp.pipe(texts, batch_size=128))
        for row in rows:
            source_doc, target_doc = next(docs), next(docs)
            edits = annotator.annotate(source_doc, target_doc)
            corpus = row.get("source_corpus", "unknown")
            source, target = row.get("text", ""), row.get("corrected_text", "")
            src_exact, tgt_exact = " ".join(source.split()), " ".join(target.split())
            src_key, tgt_key = normalized(source), normalized(target)
            punct_only = src_exact != tgt_exact and re.sub(r"[^\w]", "", source.casefold()) == re.sub(r"[^\w]", "", target.casefold())
            stats["pairs"] += 1
            corpus_rows[corpus] += 1
            stats["empty_source"] += not bool(source.strip())
            stats["empty_target"] += not bool(target.strip())
            stats["unchanged_pairs"] += src_exact == tgt_exact
            stats["exact_unchanged_pairs"] += source == target
            stats["source_chars_total"] += len(source)
            stats["target_chars_total"] += len(target)
            stats["max_source_chars"] = max(stats["max_source_chars"], len(source))
            stats["max_target_chars"] = max(stats["max_target_chars"], len(target))
            stats["unresolved_edits"] += bool(row.get("has_unresolved_edits", False))
            stats["pairs_changed_only_punctuation_or_case"] += punct_only
            stats["changed_pairs_without_errant_edits"] += bool(src_exact != tgt_exact and not edits)
            stats["duplicate_source_rows"] += src_key in source_targets
            if src_key in source_targets and source_targets[src_key] != tgt_key:
                stats["conflicting_source_targets"] += 1
            else:
                source_targets.setdefault(src_key, tgt_key)
            source_keys.add(src_key)
            if row.get("id"):
                ids.add(row["id"])
            if row.get("user_id"):
                users.add(row["user_id"])
            stats["pairs_with_errant_edits"] += bool(edits)
            per_pair_group, per_pair_type = set(), set()
            for edit in edits:
                label = str(edit.type)
                group = group_for(label)
                stats["errant_edits"] += 1
                corpus_edits[corpus][group] += 1
                corpus_edits[corpus]["ALL"] += 1
                corpus_edits["all"][group] += 1
                corpus_edits["all"]["ALL"] += 1
                corpus_types[corpus][label] += 1
                corpus_types["all"][label] += 1
                per_pair_group.add(group)
                per_pair_type.add((group, label))
            for group in per_pair_group:
                corpus_pairs[corpus][group] += 1
                corpus_pairs[corpus]["ALL"] += 1
                corpus_pairs["all"][group] += 1
                corpus_pairs["all"]["ALL"] += 1
            for group, label in per_pair_type:
                corpus_pairs[(corpus, label)][group] += 1
                corpus_pairs[(corpus, label)]["ALL"] += 1
                corpus_pairs[("all", label)][group] += 1
                corpus_pairs[("all", label)]["ALL"] += 1
            if len(edits) >= 12 or punct_only or (src_exact != tgt_exact and not edits):
                if len(pair_review) < 1000:
                    pair_review.append({"split": split, "id": row.get("id", ""), "source_corpus": corpus,
                        "source": source, "corrected_text": target,
                        "errant_types": ";".join(sorted(per_pair_type and {t for _, t in per_pair_type})),
                        "errant_edit_count": len(edits), "review_reason": ";".join(
                            reason for condition, reason in ((len(edits) >= 12, "many_edits"),
                              (src_exact != tgt_exact and not edits, "changed_pair_no_errant_edit"),
                              (punct_only, "punctuation_or_case_only")) if condition),
                        "manual_review_status": "unreviewed"})
        processed += len(rows)

    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            pending.append(json.loads(line))
            if len(pending) >= BATCH_ROWS:
                process_batch(pending)
                pending.clear()
                if processed % 1024 < BATCH_ROWS:
                    state("errant_labeling", split, processed, total)
        if pending:
            process_batch(pending)
    state("errant_labeling", split, processed, total, "finished split")
    return {"stats": dict(stats), "edit_counts": corpus_edits, "pair_counts": corpus_pairs,
            "type_counts": corpus_types, "corpus_rows": corpus_rows,
            "source_keys": source_keys, "ids": ids, "users": users,
            "pair_review": pair_review}


def write_distribution(split, result, all_total_edits):
    rows = []
    for corpus, counts in result["edit_counts"].items():
        total = counts["ALL"]
        for group in GROUPS:
            count = counts[group]
            rows.append({"split": split, "source_corpus": corpus, "error_group": group,
                "errant_type": "ALL", "edit_count": count,
                "pair_count": result["pair_counts"][corpus][group],
                "pct_of_split_edits": round(count / total * 100, 6) if total else 0,
                "pct_of_all_split_edits": round(count / all_total_edits * 100, 6) if all_total_edits else 0})
        for error_type, count in result["type_counts"][corpus].items():
            group = group_for(error_type)
            rows.append({"split": split, "source_corpus": corpus, "error_group": group,
                "errant_type": error_type, "edit_count": count,
                "pair_count": result["pair_counts"][(corpus, error_type)]["ALL"],
                "pct_of_split_edits": round(count / total * 100, 6) if total else 0,
                "pct_of_all_split_edits": round(count / all_total_edits * 100, 6) if all_total_edits else 0})
    rows.sort(key=lambda r: (r["source_corpus"] != "all", GROUPS.index(r["error_group"]), r["errant_type"]))
    csv_write(OUT / f"{split}_error_distribution.csv", rows,
        ["split", "source_corpus", "error_group", "errant_type", "edit_count", "pair_count",
         "pct_of_split_edits", "pct_of_all_split_edits"])
    return rows


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    prep = json.loads(PREPARATION.read_text(encoding="utf-8"))
    from data import read_jsonl
    import errant
    annotator = errant.load("en")
    source_reports = {}
    report_entries = (("train", DATA / "gec-train.jsonl"), ("dev", DATA / "gec-dev.jsonl"))
    for split, path in report_entries:
        expected = prep["prepared_files_sha256"][path.name]
        state("starting", split, 0, count_lines(path), "frozen-file hash checked")
        source_reports[split] = analyze_split(split, path, annotator, expected)

    train, dev = source_reports["train"], source_reports["dev"]
    duplicates_train_dev = train["source_keys"] & dev["source_keys"]
    user_overlap = train["users"] & dev["users"]
    train_rows = write_distribution("train", train, train["edit_counts"]["all"]["ALL"])
    dev_rows = write_distribution("dev", dev, dev["edit_counts"]["all"]["ALL"])
    svg_chart({"train": train_rows, "dev": dev_rows}, OUT / "error_distribution.svg")
    review_fields = ["split", "id", "source_corpus", "source", "corrected_text", "errant_types",
                     "errant_edit_count", "review_reason", "manual_review_status"]
    csv_write(OUT / "data_quality_review_queue.csv", train["pair_review"] + dev["pair_review"], review_fields)
    quality = {
        "kind": "streamed_errant_dataset_analysis_and_structural_quality_audit",
        "scoring_protocol": "errant-3.0.2-raw-spacy-v2",
        "train_file_sha256": prep["prepared_files_sha256"]["gec-train.jsonl"],
        "dev_file_sha256": prep["prepared_files_sha256"]["gec-dev.jsonl"],
        "splits": {split: {"rows": result["stats"].get("pairs", 0), "stats": result["stats"],
            "errant_edits": result["edit_counts"]["all"]["ALL"],
            "edit_counts_by_group": {g: result["edit_counts"]["all"][g] for g in GROUPS},
            "edit_pairs_by_group": {g: result["pair_counts"]["all"][g] for g in GROUPS},
            "source_corpus_rows": dict(result["corpus_rows"])}
            for split, result in source_reports.items()},
        "cross_split_casefolded_normalized_source_overlap_count": len(duplicates_train_dev),
        "cross_split_user_id_overlap_count": len(user_overlap),
        "manual_quality_review_completed": False,
        "limitations": [
            "ERRANT automatically labels edit operations; it does not certify that a reference is pedagogically correct or the only valid correction.",
            "The review queue is a candidate list of unusual pairs; it has not been human-adjudicated.",
            "Model FN/FP cases come from the previously reused 256-example balanced dev diagnostic, not an independent test.",
        ],
        "outputs": ["train_error_distribution.csv", "dev_error_distribution.csv", "error_distribution.svg", "data_quality_review_queue.csv"],
    }
    (OUT / "dataset_quality.json").write_text(json.dumps(quality, indent=2), encoding="utf-8")
    summary = {"stage": "completed", "splits": {k: {"rows": v["stats"].get("pairs"),
        "edits": v["edit_counts"]["all"]["ALL"], "groups": {g: v["edit_counts"]["all"][g] for g in GROUPS}}
        for k, v in source_reports.items()},
        "train_dev_exact_source_overlap": len(duplicates_train_dev), "train_dev_user_id_overlap": len(user_overlap),
        "outputs": str(OUT)}
    (OUT / "analysis_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    report = [
        "# Giai đoạn 3 — Phân tích dataset và lỗi model", "",
        "## 3.1. Phân bố lỗi ERRANT", "",
        "Các cặp train/dev được gắn nhãn bằng ERRANT 3.0.2. Mỗi edit thuộc một nhóm chính theo nhãn ERRANT; phần CSV còn có số edit theo nhãn chi tiết.", "",
        "| Split | Cặp câu | Tổng edit | Verb tense | SVA | Verb form | Articles | Prepositions | Singular/plural | Other |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for split, result in source_reports.items():
        counts = result["edit_counts"]["all"]
        report.append("| " + split + " | " + f"{result['stats'].get('pairs',0):,}" + " | " +
            f"{counts['ALL']:,}" + " | " + " | ".join(f"{counts[g]:,} ({counts[g]/counts['ALL']:.1%})" if counts["ALL"] else "0" for g in GROUPS) + " |")
    report.extend(["", "Biểu đồ: [error_distribution.svg](error_distribution.svg). Bảng chi tiết: [train_error_distribution.csv](train_error_distribution.csv) và [dev_error_distribution.csv](dev_error_distribution.csv).", "",
        "## 3.2–3.3. FN/FP model B", "",
        "Các tệp [fn_cases.csv](fn_cases.csv) và [fp_cases.csv](fp_cases.csv) trích từng edit mismatch từ greedy D0 trên 256 mẫu validation đã dùng trước đó. Nhãn ERRANT mismatch không chứng minh một sửa đổi là sai: FP cần người duyệt để loại trường hợp sửa hợp lệ nhưng khác reference. Nguyên nhân FN được để `unassessed`, không suy diễn từ loại lỗi.", "",
        "## 3.4. Kiểm tra cấu trúc dataset", "",
        f"- Trùng input train/dev sau chuẩn hóa không phân biệt hoa thường: **{len(duplicates_train_dev)}**.",
        f"- Trùng user ID train/dev: **{len(user_overlap)}**.",
        f"- Pair train có source/target để trống: **{train['stats'].get('empty_source',0)} / {train['stats'].get('empty_target',0)}**.",
        f"- Pair train không có ERRANT edit dù source/target khác sau bỏ khoảng trắng: **{train['stats'].get('changed_pairs_without_errant_edits',0)}**.",
        "- Pair bất thường được đưa vào [data_quality_review_queue.csv](data_quality_review_queue.csv); đây là hàng đợi cần người duyệt, chưa phải lỗi đã xác nhận.",
        "- ERRANT kiểm tra được cách căn chỉnh edit, không thể tự xác nhận target đúng ngữ pháp, đúng ý nghĩa hay không sửa quá mức.", "",
        "## 3.5. Bộ chẩn đoán", "",
        "[diagnostic_dataset_plan.json](diagnostic_dataset_plan.json) ghi quota đề xuất; [diagnostic_dataset_template.csv](diagnostic_dataset_template.csv) chỉ có header, chưa chứa mẫu. Không tạo giả 1.300 mẫu và không đưa bộ này vào dữ liệu train. Cần tuyển chọn/duyệt độc lập trước khi đóng băng làm evaluation set.", "",
        "## Giới hạn", "",
        "FN/FP đến từ mẫu validation đã dùng để chọn checkpoint và so decoding; không phải tập test độc lập. Việc đánh giá tính hợp lệ ngữ pháp và nguyên nhân FN/FP cần người duyệt.", ""])
    (OUT / "analysis.md").write_text("\n".join(report), encoding="utf-8")
    state("completed", "all", 1, 1, "ERRANT distribution and structural audit finished")
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
