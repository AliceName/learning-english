"""Synthetic alignment/leakage fixtures only; no licensed corpus sentences."""
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from prepare_clang8 import exclusion_key, normalize, prepare


def fixture(root, pairs):
    jfleg, wi = root / "jfleg", root / "wi"
    for split in ("dev", "test"):
        directory = jfleg / split
        directory.mkdir(parents=True)
        (directory / f"{split}.src").write_text(f"Frozen {split} input .\n\n", encoding="utf-8")
        for i in range(4):
            (directory / f"{split}.ref{i}").write_text(f"Frozen {split} reference {i} .\n\n", encoding="utf-8")
    for version in ("first", "final"):
        directory = wi / f"user-prompt-{version}-versions"
        directory.mkdir(parents=True)
        for split in ("dev", "test"):
            for extension in (("orig", "corr") if split == "dev" else ("orig",)):
                path = directory / f"en-writeandimprove2024-{version}-versions-{split}-sentences.{extension}"
                path.write_text(f"Reserved {version} {split} {extension} .\n", encoding="utf-8")
    targets, raw = root / "targets.tsv", root / "lang8.dat"
    with targets.open("w", encoding="utf-8") as sink:
        for i, (_, target) in enumerate(pairs):
            sink.write(f"100\t200\t{i}\tTrue\t{target}\n")
    raw.write_text(json.dumps(["100", "200", "English", "Synthetic", [p[0] for p in pairs], []]) + "\n", encoding="utf-8")
    return dict(targets=targets, jfleg_root=jfleg, wi_root=wi, output=root / "out", report_path=root / "report.json"), raw


class Clang8PreparationTests(unittest.TestCase):
    def test_filter_leakage_on_both_sides_duplicates_conflicts_and_unchanged_examples(self):
        pairs = [
            ("I goes home.", "I go home."),
            ("I goes home. ", "I go home."),  # Same pair after whitespace normalization.
            ("Already correct.", "Already correct."),
            ("FROZEN dev input.", "Some correction."),  # Source matches JFLEG.
            ("Some learner text.", "Frozen test reference 2."),  # Target matches a JFLEG reference.
            ("Reserved first test orig.", "A correction."),  # W&I test sources are protected too.
            ("Ambiguous sentence.", "First correction."),
            ("Ambiguous sentence.", "Another correction."),
            ("Sentence with <b>markup</b>.", "Sentence with markup."),
            ("", "Nonempty target."),
            (r"Unproven \u00e9 escape.", "Some correction."),
        ]
        with tempfile.TemporaryDirectory() as directory:
            arguments, raw = fixture(Path(directory), pairs)
            result = prepare(**arguments, raw=raw)
            rows = [json.loads(line) for line in (arguments['output'] / 'gec-train.jsonl').read_text(encoding='utf-8').splitlines()]
            self.assertEqual(result['status'], 'filtered')
            self.assertEqual(len(rows), 2)
            self.assertEqual({row['text'] for row in rows}, {'I goes home.', 'Already correct.'})
            self.assertEqual(result['train']['evaluation_overlap'], 3)
            self.assertEqual(result['train']['ambiguous_source_groups'], 1)
            self.assertEqual(result['train']['valid_rows_in_ambiguous_groups'], 2)
            self.assertEqual(result['train']['unchanged_kept'], 1)
            self.assertTrue(all(row['label_source'] == 'gt5_generated' and row['author_id_available'] is False for row in rows))
            self.assertTrue(all(row['split'] == 'train' for row in rows))
            self.assertIn('gec-train.jsonl', result['prepared_files_sha256'])

    def test_no_raw_means_audit_only_and_no_fabricated_training_file(self):
        with tempfile.TemporaryDirectory() as directory:
            arguments, _ = fixture(Path(directory), [('Learner input.', 'Correct target.')])
            result = prepare(**arguments)
            self.assertEqual(result['status'], 'awaiting_lang8_raw')
            self.assertFalse(result['train_file_created'])
            self.assertIsNone(result['train'])
            self.assertFalse((arguments['output'] / 'gec-train.jsonl').exists())
            validation = [json.loads(line) for line in (arguments['output'] / 'jfleg-validation.jsonl').read_text().splitlines()]
            self.assertEqual(validation[0]['text'], 'Frozen dev input .')
            self.assertEqual(len(validation[0]['corrections']), 4)
            self.assertEqual(result['holdouts']['jfleg_dev']['empty_aligned_rows_removed'], 1)

    def test_normalization_preserves_case_spelling_punctuation_and_contractions(self):
        self.assertEqual(normalize("  I don't\tgo,\nJack!  "), "I don't go, Jack!")
        self.assertEqual(normalize('Cafe\u0301'), 'Café')
        self.assertEqual(exclusion_key("I don’t go, Jack!"), exclusion_key("i do n't go , jack !"))
        self.assertNotEqual(exclusion_key("I go."), exclusion_key("I don't go."))

    def test_escaped_holdout_unicode_is_protected_without_changing_evaluation_data(self):
        with tempfile.TemporaryDirectory() as directory:
            arguments, raw = fixture(Path(directory), [("I don't go.", "I do not go."), ('Good input.', 'Good target.')])
            frozen = arguments['wi_root'] / 'user-prompt-first-versions/en-writeandimprove2024-first-versions-dev-sentences.orig'
            original = r'I don\u2019t go .'
            frozen.write_text(original + '\n')
            result = prepare(**arguments, raw=raw)
            self.assertEqual(result['train']['evaluation_overlap'], 1)
            self.assertEqual(result['train']['kept'], 1)
            self.assertEqual(frozen.read_text(), original + '\n')

    def test_byt5_byte_budget_skips_without_truncating_and_keeps_identity_pairs(self):
        with tempfile.TemporaryDirectory() as directory:
            pairs = [('Short.', 'Short.'), ('Café café café café.', 'Short.'), ('Tiny.', 'A very long corrected sentence.')]
            arguments, raw = fixture(Path(directory), pairs)
            result = prepare(**arguments, raw=raw, max_input=20, max_target=20)
            self.assertEqual(result['train']['input_over_budget'], 1)
            self.assertEqual(result['train']['target_over_budget'], 1)
            self.assertEqual(result['train']['kept'], 1)

    def test_invalid_unicode_and_control_examples_are_skipped_without_guessing_repairs(self):
        with tempfile.TemporaryDirectory() as directory:
            pairs = [('Short.', 'Short.'), ('A broken \ud800 character.', 'Some correction.'),
                     ('Another example.', 'A broken \ufffd character.'), ('A control \x00 character.', 'Some correction.')]
            arguments, raw = fixture(Path(directory), pairs)
            result = prepare(**arguments, raw=raw)
            self.assertEqual(result['train']['invalid_unicode_or_control'], 3)
            self.assertEqual(result['train']['kept'], 1)

    def test_missing_raw_document_fails_before_train_export(self):
        with tempfile.TemporaryDirectory() as directory:
            arguments, raw = fixture(Path(directory), [('Source.', 'Target.')])
            raw.write_text(json.dumps(['999', '999', 'English', 'Synthetic', ['Source.'], []]) + '\n')
            with self.assertRaisesRegex(ValueError, 'Incomplete alignment'):
                prepare(**arguments, raw=raw)
            self.assertFalse((arguments['output'] / 'gec-train.jsonl').exists())

    def test_wrong_raw_sentence_index_or_language_fails(self):
        for change in ('index', 'language'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                arguments, raw = fixture(Path(directory), [('Source.', 'Target.')])
                row = json.loads(raw.read_text())
                if change == 'index': row[4] = []
                else: row[2] = 'Another language'
                raw.write_text(json.dumps(row) + '\n')
                with self.assertRaises(ValueError):
                    prepare(**arguments, raw=raw)
                self.assertFalse((arguments['output'] / 'gec-train.jsonl').exists())

    def test_misaligned_holdouts_and_lfs_pointer_are_rejected(self):
        for change in ('holdout', 'lfs'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                arguments, _ = fixture(Path(directory), [('Source.', 'Target.')])
                if change == 'holdout':
                    (arguments['jfleg_root'] / 'dev/dev.ref0').write_text('One.\n')
                else:
                    arguments['targets'].write_text('version https://git-lfs.github.com/spec/v1\n')
                with self.assertRaises(ValueError): prepare(**arguments)

    def test_repeated_target_identity_and_existing_outputs_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            arguments, _ = fixture(Path(directory), [('Source.', 'Target.')])
            text = arguments['targets'].read_text()
            arguments['targets'].write_text(text + text)
            with self.assertRaises(sqlite3.IntegrityError): prepare(**arguments)
            with self.assertRaisesRegex(ValueError, 'never overwritten'): prepare(**arguments)


if __name__ == '__main__':
    unittest.main()
