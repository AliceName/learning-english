"""Mix verified W&I 2024 train with Cambridge BEA-2019 gold data, without training.

Read only the official archive's JSON/M2 as data. M2 supplies proved original
sentence boundaries; character edits supply RAW targets. Null means detection
only (not deletion), as in Cambridge's json_to_m2.py. No model/LLM or application
grammar rules generate labels. Frozen evaluation strings are never training rows.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import shutil
import tarfile

from data import read_jsonl, validate_splits
from prepare_clang8 import exclusion_key, exclusion_keys, file_hash, invalid_reason, load_holdouts, normalize
from training_preparation import preparation_provenance

POLICY = "verified-wi2024-plus-bea2019-raw-character-edits-v1"
# Cambridge json_to_m2.py's ONE-codepoint punctuation normalization, used for
# alignment evidence only. Training text retains the original punctuation.
_MATCH = {ord(c): "'" for c in "’´‘′`"}
_MATCH.update({ord(c): '"' for c in "“”˝¨„『』"})
_MATCH.update({ord(c): "-" for c in "–—―¬"})
_MATCH.update(dict(zip(map(ord, "、，：；？！ِ\u200b"), ",,:;?!  ")))


def compact(text):
    return "".join(text.translate(_MATCH).split())


def checked_edits(row):
    annotations = row.get("edits")
    if not isinstance(annotations, list) or len(annotations) != 1 or annotations[0][0] != 0:
        raise ValueError("Expected the official single annotator 0")
    edits = sorted(annotations[0][1], key=lambda e: (e[0], e[1]))
    previous_end = 0
    for edit in edits:
        if len(edit) < 3:
            raise ValueError("Malformed character edit")
        start, end, replacement = edit[:3]
        if (type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(row["text"])
                or start < previous_end or replacement is not None and not isinstance(replacement, str)):
            raise ValueError("Overlapping or invalid character edits")
        previous_end = end
    return edits


def apply_edits(text, edits):
    for start, end, replacement, *_ in reversed(edits):
        if replacement is not None:  # None is an unresolved error; '' is deletion.
            text = text[:start] + replacement + text[end:]
    return text


def m2_sources(content):
    result = []
    for block in content.strip().split("\n\n"):
        lines = block.splitlines()
        if not lines or not lines[0].startswith("S "):
            raise ValueError("Malformed official M2 source")
        types = []
        for line in lines[1:]:
            if not line.startswith("A "):
                raise ValueError("Malformed official M2 annotation")
            fields = line[2:].split("|||")
            if len(fields) < 6:
                raise ValueError("Malformed official M2 fields")
            if fields[1] != "noop":
                types.append(fields[1])
        result.append((lines[0][2:], types))
    return result


def split_essay(row, blocks, split):
    text, edits = row["text"], checked_edits(row)
    if compact(text) != "".join(compact(source) for source, _ in blocks):
        raise ValueError("JSON/M2 source reconstruction failed")
    positions = [i for i, character in enumerate(text) if compact(character)]
    cuts, consumed = [0], 0
    m2_ends = []
    for source, _ in blocks:
        consumed += len(compact(source))
        m2_ends.append(consumed)
        if consumed < len(positions):
            cuts.append(positions[consumed])
    cuts.append(len(text))
    # Gold edits that cross a sentence boundary must stay together; never zip
    # independently segmented source and target sentences.
    cuts = [cut for cut in cuts if cut in (0, len(text)) or
            not any(start < cut < end for start, end, *_ in edits)]
    records, corrected_pieces, used = [], [], 0
    start_sentence = 0
    for start, end in zip(cuts, cuts[1:]):
        local = [edit for edit in edits if edit[0] >= start and edit[1] <= end and
                 not (edit[0] == edit[1] == end and end < len(text))]
        target = apply_edits(text[start:end], [[a-start, b-start, replacement, *rest]
                                              for a, b, replacement, *rest in local])
        corrected_pieces.append(target)
        used += len(local)
        consumed = len(compact(text[:end]))
        end_sentence = bisect_right(m2_ends, consumed - 1) + 1
        user = row.get("userid")
        available = user is not None and str(user).strip() != ""
        records.append({
            "id": f"wi2019:{row['id']}:{start_sentence+1}", "essay_id": f"wi2019:{row['id']}",
            "user_id": f"wi2019:{user}" if available else f"wi2019:unknown:{row['id']}",
            "author_id_available": available, "text": normalize(text[start:end]),
            "corrected_text": normalize(target), "split": split, "source_corpus": "wi2019",
            "label_source": "human_character_edits_annotator_0", "has_unresolved_edits": any(e[2] is None for e in local),
            "json_source_offsets": [start, end], "m2_sentences": [start_sentence+1, end_sentence],
            "advisory_m2_error_types": sorted({kind for _, types in blocks[start_sentence:end_sentence] for kind in types})})
        start_sentence = end_sentence
    if (used != len(edits) or "".join(corrected_pieces) != apply_edits(text, edits) or
            "".join(text[a:b] for a, b in zip(cuts, cuts[1:])) != text):
        raise ValueError("Character edits lost, duplicated or misaligned during sentence splitting")
    return records


def read_wi2019(archive_path):
    parts = {"train": [], "dev": []}
    stats, hashes = {}, {}
    with tarfile.open(archive_path, "r:gz") as archive:
        for split, levels in (("train", "ABC"), ("dev", "ABCN")):
            for level in levels:
                json_name = f"wi+locness/json/{level}.{split}.json"
                m2_name = f"wi+locness/m2/{level}.{split}.gold.bea19.m2"
                payloads = [archive.extractfile(name).read() for name in (json_name, m2_name)]
                hashes.update({name: hashlib.sha256(payload).hexdigest() for name, payload in zip((json_name, m2_name), payloads)})
                essays = [json.loads(line) for line in payloads[0].decode("utf-8").splitlines() if line.strip()]
                blocks = m2_sources(payloads[1].decode("utf-8"))
                cursor, merged = 0, 0
                for row in essays:
                    required, length, start = len(compact(row["text"])), 0, cursor
                    while length < required and cursor < len(blocks):
                        length += len(compact(blocks[cursor][0]))
                        cursor += 1
                    if length != required:
                        raise ValueError("Official JSON/M2 document inventories do not align")
                    chunks = split_essay(row, blocks[start:cursor], split)
                    merged += cursor - start - len(chunks)
                    parts[split].extend(chunks)
                if cursor != len(blocks):
                    raise ValueError("Unused official M2 sentences")
                stats[f"{level}_{split}"] = {"essays": len(essays), "m2_sentences": len(blocks), "boundaries_merged": merged}
    return parts, stats, hashes


def write_jsonl(path, rows):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def training_reason(row, protected, reserved_users, max_length):
    if row["source_corpus"] == "wi2019" and row.get("author_id_available") and row["user_id"] in reserved_users:
        return "author_in_official_dev"
    if row.get("has_unresolved_edits"):
        return "unresolved_detection_only_annotation"
    reason = invalid_reason(row["text"]) or invalid_reason(row["corrected_text"])
    if reason:
        return reason
    if exclusion_keys(row["text"]) & protected or exclusion_keys(row["corrected_text"]) & protected:
        return "evaluation_text_overlap"
    if len(row["text"].encode("utf-8")) + 1 > max_length:
        return "input_over_budget"
    if len(row["corrected_text"].encode("utf-8")) + 1 > max_length:
        return "target_over_budget"
    return None


def filter_train(rows, protected, reserved_users, max_length=384):
    counts, removals, groups = defaultdict(Counter), [], defaultdict(list)
    for row in rows:
        counts[row["source_corpus"]]["input_rows"] += 1
        reason = training_reason(row, protected, reserved_users, max_length)
        if reason:
            counts[row["source_corpus"]][reason] += 1
            removals.append({"id": row["id"], "corpus": row["source_corpus"], "reason": reason})
        else:
            groups[normalize(row["text"])].append(row)
    kept = []
    for candidates in groups.values():
        if len({normalize(r["corrected_text"]) for r in candidates}) > 1:
            dropped = candidates
            reason = "conflicting_targets"
        else:
            kept.append(candidates[0])
            dropped, reason = candidates[1:], "duplicate_pair"
        for row in dropped:
            counts[row["source_corpus"]][reason] += 1
            removals.append({"id": row["id"], "corpus": row["source_corpus"], "reason": reason})
    for row in kept:
        counts[row["source_corpus"]]["kept"] += 1
        counts[row["source_corpus"]]["unchanged_kept" if row["text"] == row["corrected_text"] else "edited_kept"] += 1
    return kept, {key: dict(value) for key, value in counts.items()}, removals


def verify(report_path):
    report_path = Path(report_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report_path.with_suffix(".sha256").read_text().strip() != file_hash(report_path):
        raise ValueError("Mixture report checksum differs")
    output = Path(report["output"])
    for path, expected in report["source_files_sha256"].items():
        if file_hash(path) != expected:
            raise ValueError(f"Mixture input changed: {path}")
    for name, expected in report["prepared_files_sha256"].items():
        if Path(name).is_absolute() or ".." in Path(name).parts or file_hash(output / name) != expected:
            raise ValueError(f"Prepared mixture changed: {name}")
    if report["preparer_sha256"] != file_hash(Path(__file__)):
        raise ValueError("Mixture preparer changed")
    if report["helper_sha256"] != file_hash(Path(__file__).with_name("prepare_clang8.py")):
        raise ValueError("Mixture exclusion helpers changed")
    parts = {split: read_jsonl(output / f"gec-{split}.jsonl") for split in ("train", "dev")}
    validate_splits(parts, "gec")
    protected = {bytes.fromhex(line) for line in (output / "protected-evaluation-keys.txt").read_text().splitlines()}
    seen = set()
    for row in parts["train"]:
        if (row.get("has_unresolved_edits") or invalid_reason(row["text"]) or invalid_reason(row["corrected_text"])
                or exclusion_keys(row["text"]) & protected or exclusion_keys(row["corrected_text"]) & protected):
            raise ValueError("Unresolved, invalid or evaluation-overlapping training example")
        key = normalize(row["text"])
        if key in seen:
            raise ValueError("Duplicate normalized training input")
        seen.add(key)
        if any(len(row[field].encode("utf-8")) + 1 > report["max_input_length"] for field in ("text", "corrected_text")):
            raise ValueError("Training example exceeds the ByT5 budget")
    if len(parts["train"]) != report["train_total"]:
        raise ValueError("Mixture training count differs")
    preparation_provenance(report_path, "gec", output / "gec-train.jsonl", output / "gec-dev.jsonl")
    return report


def prepare(wi2024, wi_root, archive_path, jfleg_root, output, report_path, max_length=384, parents=()):
    wi2024, wi_root, archive_path, jfleg_root, output, report_path = map(
        Path, (wi2024, wi_root, archive_path, jfleg_root, output, report_path))
    if output.exists() or report_path.exists():
        raise ValueError("Use fresh output/report paths; do not overwrite existing corpora")
    base_report_path = wi2024 / "preparation-report.json"
    base_report = json.loads(base_report_path.read_text(encoding="utf-8"))
    if base_report.get("encoding_policy") != "verified-unicode-train-v2":
        raise ValueError("W&I 2024 must be the verified Unicode train preparation")
    if base_report_path.with_suffix(".sha256").read_text().strip() != file_hash(base_report_path):
        raise ValueError("Verified W&I 2024 report checksum differs")
    for name in (f"gec-{split}.jsonl" for split in ("train", "dev", "test")):
        if file_hash(wi2024 / name) != base_report["prepared_files_sha256"][name]:
            raise ValueError("Verified W&I 2024 data changed")
    parts2019, stats2019, member_hashes = read_wi2019(archive_path)
    output.mkdir(parents=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    protected, source_hashes, holdout_stats = load_holdouts(jfleg_root, wi_root, output)
    source_hashes.update({str(archive_path.resolve()): file_hash(archive_path),
                          str(base_report_path.resolve()): file_hash(base_report_path)})
    old = {split: read_jsonl(wi2024 / f"gec-{split}.jsonl") for split in ("train", "dev", "test")}
    for split in old:
        path = wi2024 / f"gec-{split}.jsonl"
        source_hashes[str(path.resolve())] = file_hash(path)
    reserved_users = {r["user_id"] for r in parts2019["dev"] if r["author_id_available"]}
    for row in parts2019["dev"] + old["dev"] + old["test"]:
        for field in ("text", "corrected_text"):
            if row.get(field):
                protected.update(exclusion_keys(row[field]))
    frozen = output / "frozen"
    frozen.mkdir()
    with tarfile.open(archive_path, "r:gz") as archive:
        for member, name in (("wi+locness/m2/ABCN.dev.gold.bea19.m2", "wi2019-dev.gold.m2"),
                             ("wi+locness/test/ABCN.test.bea19.orig", "wi2019-test.orig"),
                             ("wi+locness/licence.wi.txt", "licence.wi.txt"),
                             ("wi+locness/license.locness.txt", "license.locness.txt")):
            payload = archive.extractfile(member).read()
            (frozen / name).write_bytes(payload)
            member_hashes[member] = hashlib.sha256(payload).hexdigest()
            if name == "wi2019-test.orig":
                for line in payload.decode("utf-8").splitlines():
                    if line.strip():
                        protected.update(exclusion_keys(line))
    for split in ("dev", "test"):
        shutil.copyfile(wi2024 / f"gec-{split}.jsonl", output / f"wi2024-{split}.jsonl")
    write_jsonl(output / "wi2019-dev.jsonl", parts2019["dev"])
    selection2019 = [r for r in parts2019["dev"] if not r["has_unresolved_edits"]
                     and not invalid_reason(r["text"]) and not invalid_reason(r["corrected_text"])]
    train_input = [dict(r, source_corpus="wi2024") for r in old["train"]] + parts2019["train"]
    train, train_stats, removals = filter_train(train_input, protected, reserved_users, max_length)
    dev = old["dev"] + selection2019
    validate_splits({"train": train, "dev": dev}, "gec")
    write_jsonl(output / "gec-train.jsonl", train)
    write_jsonl(output / "gec-dev.jsonl", dev)
    write_jsonl(output / "training-removals.jsonl", removals)
    (output / "protected-evaluation-keys.txt").write_text("".join(key.hex() + "\n" for key in sorted(protected)), encoding="ascii")
    parent_audits = []
    for parent in map(Path, parents):
        manifest = json.loads((parent / "run.json").read_text(encoding="utf-8"))
        path = Path(manifest["data_files"]["train"])
        if file_hash(path) != manifest["data_sha256"]["train"]:
            raise ValueError("Parent training data hash differs")
        source_hashes[str((parent / "run.json").resolve())] = file_hash(parent / "run.json")
        source_hashes[str(path.resolve())] = file_hash(path)
        rows = read_jsonl(path)
        count = sum(bool(exclusion_keys(r["text"]) & protected or exclusion_keys(r["corrected_text"]) & protected) for r in rows)
        parent_audits.append({"run": parent.name, "train_rows_matching_any_frozen_eval_text": count,
                              "clean_holdout_warm_start": count == 0})
    plan = {"status": "prepared_not_trained_or_evaluated", "training_file": "gec-train.jsonl",
            "selection_file": "gec-dev.jsonl", "separate_dev_sets": ["wi2024-dev.jsonl", "wi2019-dev.jsonl", "jfleg-validation.jsonl"],
            "final_test": "jfleg-test.jsonl", "final_test_references": 4,
            "prediction_entrypoint": "inference.Adapter.correct", "application_safety_guards": False,
            "tense_checks": False, "email_layout_filters": False,
            "test_use": "final evaluation after model/settings lock; never checkpoint selection",
            "metrics_intended": {"wi_dev": "ERRANT precision/recall/F0.5 plus changes to correct inputs", "jfleg_test": "multi-reference GLEU"}}
    (output / "evaluation-plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    prepared_hashes = {str(path.relative_to(output)).replace("\\", "/"): file_hash(path)
                       for path in output.rglob("*") if path.is_file()}
    report = {"status": "prepared_not_trained", "encoding_policy": POLICY, "preparer_sha256": file_hash(Path(__file__)),
              "helper_sha256": file_hash(Path(__file__).with_name("prepare_clang8.py")),
              "output": str(output.resolve()), "source_files_sha256": source_hashes,
              "archive_members_sha256": member_hashes, "prepared_files_sha256": prepared_hashes,
              "wi2019": stats2019, "holdouts": holdout_stats, "train": train_stats, "train_total": len(train),
              "validation": {"wi2024": len(old["dev"]), "wi2019_full": len(parts2019["dev"]),
                             "wi2019_selection_eligible": len(selection2019), "combined_selection": len(dev)},
              "max_input_length": max_length, "max_target_length": max_length,
              "unknown_annotations": "JSON null = detection only; retain source span in derived reference; exclude affected TRAIN chunks",
              "deduplication": "case-preserving NFC/whitespace input; retain one equal pair; remove ALL conflicting target groups",
              "author_policy": "reserve all known BEA-2019 dev authors; remove their train essays; unknown authors use essay groups; cross-release author identities cannot be linked",
              "wi2024_dev_test_bytewise_unchanged": True, "near_or_semantic_duplicates": "not_checked",
              "parent_audits": parent_audits, "model_weights_changed": False,
              "evaluation_plan": plan}
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report_path.with_suffix(".sha256").write_text(file_hash(report_path) + "\n", encoding="ascii")
    verify(report_path)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wi2024", required=True, type=Path)
    parser.add_argument("--wi-root", required=True, type=Path)
    parser.add_argument("--wi2019-archive", required=True, type=Path)
    parser.add_argument("--jfleg-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--audit-parent", action="append", type=Path, default=[])
    args = parser.parse_args()
    report = prepare(args.wi2024, args.wi_root, args.wi2019_archive, args.jfleg_root, args.output, args.report, parents=args.audit_parent)
    print(json.dumps({key: report[key] for key in ("status", "train_total", "train", "validation", "parent_audits", "output")}))
