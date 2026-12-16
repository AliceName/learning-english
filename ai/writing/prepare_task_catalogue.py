"""Build the private local Writing catalogue from the licensed prompt metadata."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import unicodedata
from uuid import UUID

ROOT = Path(__file__).resolve().parent
LEVELS = {"Beginner", "Intermediate", "Advanced"}
REVIEW_STATUS = "automated-reviewed-not-expert"


def decode_unicode_markers(value: str) -> str:
    def replace(match):
        code = int(match.group(1), 16)
        if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF or unicodedata.category(chr(code)) == "Cc":
            raise ValueError("Invalid Unicode marker in prompt")
        return chr(code)
    return re.sub(r"<U\+([0-9A-Fa-f]{4,6})>", replace, value)


def word_guidance(prompt: str, minimum: int, maximum: int) -> tuple[int, int, str]:
    # Formatting markers must not hide explicit limits such as **25** **words**.
    plain = re.sub(r"[*_]", "", prompt)
    match = re.search(r"\b(\d+)\s*[-–—]\s*(\d+)\s+words?\b", plain, re.IGNORECASE)
    if match:
        return int(match[1]), int(match[2]), "range"
    match = re.search(r"\b(?:at least|a minimum of)\s+(\d+)\s+words?\b|\b(\d+)\s+words?\s+or\s+more\b", plain, re.IGNORECASE)
    if match:
        count = int(match[1] or match[2])
        return count, max(count, maximum), "minimum"
    match = re.search(r"\b(?:about|approximately|around)\s+(\d+)\s+words?\b", plain, re.IGNORECASE)
    if match:
        count = int(match[1])
        return count, count, "about"
    return minimum, maximum, "metadata"


def task_version(task: dict) -> str:
    # Must match WritingTaskLibrary.Version: UTF-8 byte counts, not character counts.
    fields = [task[key] for key in ("id", "title", "prompt", "level", "genre", "topic")]
    fields += [str(task["minWords"]), str(task["maxWords"]), task["wordMode"], str(len(task["requirements"]))]
    fields += task["requirements"]
    fields += [task["sourceSha256"], task["sourcePromptSha256"], task["reviewStatus"]]
    material = "".join(f"{len(value.encode('utf-8'))}:{value}" for value in fields)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def task_from_row(row: dict, source_sha256: str) -> dict:
    required = ("question_id", "topic", "genre", "min_words", "max_words", "prompt_level", "prompt")
    if any(not isinstance(row.get(key), str) or not row[key].strip() for key in required):
        raise ValueError("Missing prompt metadata")
    identity = str(UUID(row["question_id"]))
    if row["prompt_level"] not in LEVELS:
        raise ValueError("Unsupported prompt level")
    raw_prompt = row["prompt"]
    prompt = decode_unicode_markers(raw_prompt)
    minimum, maximum, mode = word_guidance(prompt, int(row["min_words"]), int(row["max_words"]))
    if not 1 <= minimum <= maximum <= 1000:
        raise ValueError("Invalid word guidance")
    if len(prompt) > 8000 or len(row["topic"]) > 200 or len(row["genre"]) > 100:
        raise ValueError("Prompt metadata exceeds catalogue limits")
    # These are reading reminders, not a claim of expert task/rubric validation.
    # Keep choices in the full prompt authoritative; never turn all options into mandatory items.
    requirements = [
        "Thực hiện đúng dạng bài được yêu cầu trong đề gốc.",
        "Trả lời các câu hỏi và yêu cầu trong đề; giữ đúng số ý được chọn nếu đề cho lựa chọn.",
    ]
    if mode == "minimum":
        requirements.append(f"Theo đề: viết ít nhất {minimum} từ.")
    elif mode == "about":
        requirements.append(f"Theo đề: viết khoảng {minimum} từ.")
    elif mode == "range":
        requirements.append(f"Theo đề: viết {minimum}–{maximum} từ.")
    else:
        requirements.append(f"Độ dài gợi ý từ metadata: {minimum}–{maximum} từ; ưu tiên chỉ dẫn trong đề gốc.")
    task = dict(id=identity, title=row["topic"], prompt=prompt, level=row["prompt_level"],
                genre=row["genre"], topic=row["topic"], minWords=minimum, maxWords=maximum,
                wordMode=mode, requirements=requirements, sourceSha256=source_sha256,
                sourcePromptSha256=hashlib.sha256(raw_prompt.encode("utf-8")).hexdigest(),
                reviewStatus=REVIEW_STATUS)
    task["version"] = task_version(task)
    return task


def build_catalogue(source: Path) -> dict:
    payload = source.read_bytes()
    rows = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig")), delimiter="\t"))
    if len(rows) != 50:
        raise ValueError("Expected the 50 prompts from Write & Improve Corpus 2024 v2")
    fingerprint = hashlib.sha256(payload).hexdigest()
    items = [task_from_row(row, fingerprint) for row in rows]
    if len({task["id"] for task in items}) != len(items):
        raise ValueError("Duplicate prompt IDs")
    version = hashlib.sha256("".join(task["version"] for task in items).encode("ascii")).hexdigest()
    return dict(items=items, version=version, sourceCount=len(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT / "data/whole-corpus/en-writeandimprove2024-prompts-info.tsv")
    parser.add_argument("--output", type=Path, default=ROOT / "data/prompt-catalogue.v1.json")
    args = parser.parse_args()
    catalogue = build_catalogue(args.source)
    payload = (json.dumps(catalogue, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if args.output.exists():
        if args.output.read_bytes() != payload:
            parser.error("Catalogue already exists with different contents; choose a new output path")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("xb") as stream:
            stream.write(payload)
    print(json.dumps(dict(catalogue=str(args.output), tasks=len(catalogue["items"]),
                          levels=dict(Counter(task["level"] for task in catalogue["items"])))), flush=True)


if __name__ == "__main__":
    main()
