"""Prepare English cLang-8 locally, preserving frozen JFLEG/W&I holdouts.

Requires the official Lang-8 raw JSONL plus Google's five-column English target
TSV. With no --lang8-raw, audit/index targets and prepare the protected JFLEG
evaluation files only; never create an empty or fabricated training corpus.
Uses SQLite so the full English corpus need not fit in RAM. No training occurs.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata


POLICY = "clang8-nfc-whitespace-raw-byt5-v1"
_ARTIFACT = re.compile(r"<[^>]*>|\[/?(?:sline|f-[\w-]+)\]|\\u[0-9a-fA-F]{4}")
_QUOTES = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})
_ESCAPE = re.compile(r"\\u([0-9a-fA-F]{4})")


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def normalize(text):
    # Preserve case, punctuation, contractions and spelling. Do not infer repairs.
    return " ".join(unicodedata.normalize("NFC", text).split())


def exclusion_key(text):
    # Stronger matching is ONLY for exclusion, never for the training strings:
    # catch tokenized punctuation/contractions, whitespace, case and quote variants.
    compact = "".join(unicodedata.normalize("NFKC", text).translate(_QUOTES).casefold().split())
    return hashlib.sha256(compact.encode("utf-8")).digest()


def exclusion_keys(text):
    keys = {exclusion_key(text)}
    # Some frozen W&I streams serialize Unicode as literal \\uXXXX. Add a
    # conservative matching alias without rewriting their evaluation records or
    # authorizing that representation as a training target.
    if _ESCAPE.search(text):
        def scalar(match):
            character = chr(int(match.group(1), 16))
            return match.group() if unicodedata.category(character) in {"Cs", "Cc"} else character
        keys.add(exclusion_key(_ESCAPE.sub(scalar, text)))
    return keys


def invalid_reason(text):
    if not text.strip():
        return "empty"
    if "\ufffd" in text or any(unicodedata.category(c) == "Cs" or
                               (unicodedata.category(c) == "Cc" and not c.isspace()) for c in text):
        return "invalid_unicode_or_control"
    if _ARTIFACT.search(text):
        return "markup_or_unverified_escape"
    if not any(c.isalpha() for c in text):
        return "no_letters"
    return None


def load_holdouts(jfleg_root, wi_root, output):
    protected, hashes, counts = set(), {}, {}
    for split in ("dev", "test"):
        paths = [jfleg_root / split / f"{split}.src"] + [
            jfleg_root / split / f"{split}.ref{i}" for i in range(4)]
        streams = []
        for path in paths:
            hashes[str(path.resolve())] = file_hash(path)
            streams.append(path.read_text(encoding="utf-8-sig").splitlines())
        if len({len(lines) for lines in streams}) != 1:
            raise ValueError(f"Misaligned JFLEG {split} source/references")
        kept, empty = 0, 0
        destination = output / f"jfleg-{'validation' if split == 'dev' else 'test'}.jsonl"
        with destination.open("x", encoding="utf-8", newline="\n") as sink:
            for index, group in enumerate(zip(*streams, strict=True), 1):
                if all(not value.strip() for value in group):
                    empty += 1
                    continue
                if any(not value.strip() for value in group):
                    raise ValueError(f"Incomplete JFLEG {split} record {index}")
                # Evaluation remains byte-for-byte equivalent at the string level;
                # the normalised exclusion keys never replace its original text.
                sink.write(json.dumps({"id": f"jfleg:{split}:{index}", "text": group[0],
                                       "corrections": list(group[1:]), "split": split}, ensure_ascii=False) + "\n")
                for value in group:
                    protected.update(exclusion_keys(value))
                kept += 1
        counts[f"jfleg_{split}"] = {"sentences": kept, "empty_aligned_rows_removed": empty}
    for version in ("first", "final"):
        prefix = wi_root / f"user-prompt-{version}-versions"
        for split in ("dev", "test"):
            for extension in (("orig", "corr") if split == "dev" else ("orig",)):
                path = prefix / f"en-writeandimprove2024-{version}-versions-{split}-sentences.{extension}"
                hashes[str(path.resolve())] = file_hash(path)
                lines = path.read_text(encoding="utf-8-sig").splitlines()
                for value in lines:
                    if value.strip():
                        protected.update(exclusion_keys(value))
                counts[f"wi_{version}_{split}_{extension}"] = len(lines)
    return protected, hashes, counts


def index_targets(connection, path, protected):
    connection.execute("CREATE TABLE targets (journal TEXT, sentence TEXT, ordinal INTEGER, target TEXT, "
                       "PRIMARY KEY(journal,sentence,ordinal)) WITHOUT ROWID")
    counts, batch = Counter(), []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for line_number, line in enumerate(stream, 1):
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != 5:
                raise ValueError(f"Expected five target columns at line {line_number}; check for a Git LFS pointer")
            journal, sentence, ordinal, flag, target = fields
            if not journal or not sentence or not ordinal.isdecimal() or flag not in ("True", "False"):
                raise ValueError(f"Invalid target identity/flag at line {line_number}")
            batch.append((journal, sentence, int(ordinal), target))
            counts["rows"] += 1
            if exclusion_key(normalize(target)) in protected:
                counts["target_evaluation_overlap"] += 1
            reason = invalid_reason(target)
            if reason:
                counts[f"target_{reason}"] += 1
            if len(normalize(target).encode("utf-8")) + 1 > 384:
                counts["target_over_384_byt5_tokens"] += 1
            if len(batch) >= 10000:
                connection.executemany("INSERT INTO targets VALUES (?,?,?,?)", batch)
                connection.commit()
                batch.clear()
            if counts["rows"] % 250000 == 0:
                print(json.dumps({"indexed_targets": counts["rows"]}), flush=True)
    if not counts["rows"]:
        raise ValueError("Empty English target corpus")
    connection.executemany("INSERT INTO targets VALUES (?,?,?,?)", batch)
    connection.commit()
    return counts


def filter_raw(connection, path, protected, max_input, max_target):
    connection.execute("CREATE TABLE documents (journal TEXT, sentence TEXT, digest TEXT, "
                       "PRIMARY KEY(journal,sentence)) WITHOUT ROWID")
    connection.execute("CREATE TABLE candidates (key BLOB PRIMARY KEY, target_key BLOB, text TEXT, "
                       "target TEXT, identity TEXT, journal TEXT, ambiguous INTEGER, occurrences INTEGER) WITHOUT ROWID")
    counts = Counter()
    with path.open(encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, 1):
            counts["raw_lines"] += 1
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                counts["raw_invalid_json_lines"] += 1
                continue
            if not isinstance(row, list) or len(row) < 5 or not isinstance(row[4], list):
                raise ValueError(f"Wrong Lang-8 raw schema at line {line_number}")
            journal, sentence = str(row[0]), str(row[1])
            targets = connection.execute("SELECT ordinal,target FROM targets WHERE journal=? AND sentence=? ORDER BY ordinal",
                                         (journal, sentence)).fetchall()
            if not targets:
                continue
            if str(row[2]).casefold() != "english":
                raise ValueError("English targets aligned to a non-English raw document")
            digest = hashlib.sha256(json.dumps(row[4], ensure_ascii=True).encode("utf-8")).hexdigest()
            seen = connection.execute("SELECT digest FROM documents WHERE journal=? AND sentence=?", (journal, sentence)).fetchone()
            if seen:
                if seen[0] != digest:
                    raise ValueError("Repeated raw identity has conflicting source sentences")
                counts["raw_duplicate_documents"] += 1
                continue
            connection.execute("INSERT INTO documents VALUES (?,?,?)", (journal, sentence, digest))
            for ordinal, target in targets:
                if ordinal >= len(row[4]) or not isinstance(row[4][ordinal], str):
                    raise ValueError("cLang-8 target/source sentence indices do not align")
                source = row[4][ordinal]
                counts["aligned_pairs"] += 1
                reason = invalid_reason(source) or invalid_reason(target)
                if reason:
                    counts[reason] += 1
                    continue
                source, target = normalize(source), normalize(target)
                if exclusion_key(source) in protected or exclusion_key(target) in protected:
                    counts["evaluation_overlap"] += 1
                    continue
                # ByT5 uses UTF-8 bytes plus EOS. No input/target is truncated.
                if len(source.encode("utf-8")) + 1 > max_input:
                    counts["input_over_budget"] += 1
                    continue
                if len(target.encode("utf-8")) + 1 > max_target:
                    counts["target_over_budget"] += 1
                    continue
                key = hashlib.sha256(source.encode("utf-8")).digest()
                target_key = hashlib.sha256(target.encode("utf-8")).digest()
                old = connection.execute("SELECT target_key FROM candidates WHERE key=?", (key,)).fetchone()
                if old:
                    connection.execute("UPDATE candidates SET ambiguous=MAX(ambiguous,?),occurrences=occurrences+1 WHERE key=?",
                                       (int(old[0] != target_key), key))
                    counts["repeated_valid_source_rows"] += 1
                else:
                    connection.execute("INSERT INTO candidates VALUES (?,?,?,?,?,?,0,1)",
                                       (key, target_key, source, target, f"clang8:{journal}:{sentence}:{ordinal}", journal))
            if counts["raw_lines"] % 10000 == 0:
                connection.commit()
    connection.commit()
    expected = connection.execute("SELECT COUNT(*) FROM targets").fetchone()[0]
    if counts["aligned_pairs"] != expected:
        raise ValueError(f"Incomplete alignment: {counts['aligned_pairs']} of {expected} targets. No training file created.")
    counts["ambiguous_source_groups"] = connection.execute("SELECT COUNT(*) FROM candidates WHERE ambiguous=1").fetchone()[0]
    counts["valid_rows_in_ambiguous_groups"] = connection.execute("SELECT COALESCE(SUM(occurrences),0) FROM candidates WHERE ambiguous=1").fetchone()[0]
    return counts


def prepare(targets, jfleg_root, wi_root, output, report_path, raw=None, max_input=384, max_target=384):
    targets, jfleg_root, wi_root, output, report_path = map(Path, (targets, jfleg_root, wi_root, output, report_path))
    inputs = [targets] + ([Path(raw)] if raw else [])
    if any(not path.is_file() for path in inputs):
        raise ValueError("A required input file is missing")
    if report_path.exists() or output.exists():
        raise ValueError("Use new output/report paths; existing artifacts are never overwritten")
    if any(path.resolve().is_relative_to(output.resolve()) for path in inputs):
        raise ValueError("Output cannot contain source files")
    output.mkdir(parents=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    protected, hashes, holdout_counts = load_holdouts(jfleg_root, wi_root, output)
    hashes.update({str(path.resolve()): file_hash(path) for path in inputs})
    connection = sqlite3.connect(output / "preparation.sqlite3")
    try:
        connection.execute("PRAGMA cache_size=-16384")
        target_counts = index_targets(connection, targets, protected)
        train_counts = filter_raw(connection, Path(raw), protected, max_input, max_target) if raw else None
        if raw:
            destination = output / "gec-train.jsonl"
            kept = unchanged = 0
            with destination.with_suffix(".jsonl.partial").open("x", encoding="utf-8", newline="\n") as sink:
                for source, target, identity, journal in connection.execute(
                        "SELECT text,target,identity,journal FROM candidates WHERE ambiguous=0 ORDER BY key"):
                    # The raw release has no author ID. Keep that absence explicit;
                    # journal grouping is not a claim of author-disjoint splits.
                    row = {"id": identity, "user_id": "clang8:author-unavailable", "journal_id": journal,
                           "author_id_available": False, "text": source, "corrected_text": target,
                           "split": "train", "source_corpus": "clang8", "label_source": "gt5_generated"}
                    sink.write(json.dumps(row, ensure_ascii=False) + "\n")
                    kept += 1
                    unchanged += source == target
            if not kept:
                raise ValueError("Filtering left no usable training examples")
            destination.with_suffix(".jsonl.partial").rename(destination)
            train_counts.update(kept=kept, unchanged_kept=unchanged, edited_kept=kept-unchanged)
    finally:
        connection.close()
    report = {"status": "filtered" if raw else "awaiting_lang8_raw", "encoding_policy": POLICY,
              "preparer_sha256": file_hash(Path(__file__)),
              "train_file_created": bool(raw), "required_raw_file": "lang-8-20111007-L1-v2.dat",
              "normalization": "NFC + whitespace only; preserve case/punctuation/spelling; no guessed unescaping/detokenization",
              "exclusion_matching": "NFKC + quote folding + casefold + ignore whitespace + scalar Unicode-escape aliases for matching only; both sides vs holdout sources/references",
              "deduplication": "case-preserving normalized input; keep one identical pair; exclude ALL conflicting target groups",
              "semantic_label_quality": "not_verified; gT5-generated targets are not human gold corrections",
              "near_duplicate_or_semantic_overlap": "not_checked",
              "author_disjointness": "not_verifiable; raw release provides journal/sentence IDs, no author ID",
              "max_input_byt5_tokens": max_input, "max_target_byt5_tokens": max_target,
              "source_files_sha256": hashes, "holdouts": holdout_counts, "protected_unique_keys": len(protected),
              "targets": dict(target_counts), "train": dict(train_counts) if train_counts is not None else None,
              "prepared_files_sha256": {path.name: file_hash(path) for path in output.glob("*.jsonl")},
              "output": str(output.resolve())}
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    report_path.with_suffix(".sha256").write_text(file_hash(report_path) + "\n", encoding="ascii")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targets", required=True, type=Path)
    parser.add_argument("--jfleg-root", required=True, type=Path)
    parser.add_argument("--wi-root", required=True, type=Path)
    parser.add_argument("--lang8-raw", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--max-input-length", type=int, default=384)
    parser.add_argument("--max-target-length", type=int, default=384)
    args = parser.parse_args()
    result = prepare(args.targets, args.jfleg_root, args.wi_root, args.output, args.report,
                     args.lang8_raw, args.max_input_length, args.max_target_length)
    print(json.dumps({key: result[key] for key in ("status", "train_file_created", "targets", "train", "output")}, ensure_ascii=False))
    raise SystemExit(0 if result["train_file_created"] else 2)
