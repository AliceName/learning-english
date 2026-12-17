from pathlib import Path
import csv
import hashlib
import sys
import tempfile
import unittest
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare_task_catalogue import build_catalogue, decode_unicode_markers, task_from_row, task_version, word_guidance


def row(**changes):
    return dict(question_id="11111111-1111-4111-8111-111111111111", topic="A test task",
                genre="An email", min_words="50", max_words="200", prompt_level="Beginner",
                prompt="Choose TWO of these FOUR ideas. Write **25** **words** or more.") | changes


class TaskCatalogueTests(unittest.TestCase):
    def test_explicit_word_count_takes_precedence_over_metadata(self):
        self.assertEqual(word_guidance("Write your **email** in about **100 words.**", 150, 200), (100, 100, "about"))
        self.assertEqual(word_guidance("Write **25** **words** or more.", 30, 200), (25, 200, "minimum"))
        self.assertEqual(word_guidance("Write in **140 – 190** words.", 150, 300), (140, 190, "range"))
        self.assertEqual(word_guidance("Write at least two paragraphs.", 75, 150), (75, 150, "metadata"))

    def test_full_prompt_choices_and_raw_source_fingerprint_are_preserved(self):
        original = row(prompt="Choose TWO of FOUR ideas. Don<U+2019>t answer all four.<U+00A0>Write about 70 words.")
        task = task_from_row(original, "a" * 64)
        self.assertEqual(task["prompt"], "Choose TWO of FOUR ideas. Don’t answer all four.\u00a0Write about 70 words.")
        self.assertEqual(task["sourcePromptSha256"], hashlib.sha256(original["prompt"].encode()).hexdigest())
        self.assertEqual((task["minWords"], task["maxWords"], task["wordMode"]), (70, 70, "about"))
        self.assertFalse(any("all four" in item.lower() for item in task["requirements"]))

    def test_version_uses_utf8_lengths_and_changes_when_requirements_change(self):
        task = task_from_row(row(prompt="A full prompt with ’ and 😀."), "b" * 64)
        fields = [task[key] for key in ("id", "title", "prompt", "level", "genre", "topic")]
        fields += [str(task["minWords"]), str(task["maxWords"]), task["wordMode"], str(len(task["requirements"]))]
        fields += task["requirements"] + [task["sourceSha256"], task["sourcePromptSha256"], task["reviewStatus"]]
        wrong_character_hash = hashlib.sha256("".join(f"{len(value)}:{value}" for value in fields).encode()).hexdigest()
        self.assertNotEqual(task["version"], wrong_character_hash)
        changed = dict(task, requirements=[*task["requirements"], "An extra instruction."])
        self.assertNotEqual(task_version(task), task_version(changed))

    def test_invalid_metadata_and_unicode_scalars_are_rejected(self):
        for changes in ({"question_id": "bad"}, {"prompt_level": "C2 certified"}, {"prompt": ""},
                        {"min_words": "201", "max_words": "100", "prompt": "Describe your town."}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                task_from_row(row(**changes), "c" * 64)
        for value in ("<U+D800>", "<U+110000>", "<U+0000>"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                decode_unicode_markers(value)

    def test_complete_catalogue_is_deterministic_and_rejects_missing_or_duplicate_prompts(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prompts.tsv"
            rows = [row(question_id=str(UUID(int=index + 1))) for index in range(50)]
            def write(values):
                with path.open("w", encoding="utf-8-sig", newline="") as stream:
                    writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t")
                    writer.writeheader(); writer.writerows(values)
            write(rows)
            first = build_catalogue(path)
            self.assertEqual(first, build_catalogue(path))
            self.assertEqual((first["sourceCount"], len(first["items"])), (50, 50))
            write(rows[:-1])
            with self.assertRaises(ValueError): build_catalogue(path)
            write(rows[:-1] + [rows[0]])
            with self.assertRaises(ValueError): build_catalogue(path)


if __name__ == "__main__":
    unittest.main()
