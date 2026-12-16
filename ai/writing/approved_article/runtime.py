"""Run the production GECToR model with the approved residual pipeline."""
from unittest.mock import patch

from sacremoses import MosesDetokenizer
from writing_candidate_models import GectorAdapter, load_gector
from . import proposals as raw, specialists as human, refinement




class ApprovedGector(GectorAdapter):
    run_name = GectorAdapter.run_name + "+surgical-refined+article-classifier-v1"

    def __init__(self, ann, bundle, assets, pronunciation):
        self.ann = ann
        self.detok = MosesDetokenizer(lang="en").detokenize
        self.parse = refinement.syntax(ann)
        self.config = assets["config"]
        self.ipa = refinement.phonetics(pronunciation)
        self.model, self.tokenizer = load_gector(bundle, "cpu")
        with patch("writing_candidate_models.load_gector", return_value=(self.model,self.tokenizer)):
            parent = GectorAdapter(ann, bundle=bundle)
        self.parent_batch, self.count_tokens, self.manifest = parent.correct_batch, parent.count_tokens, parent.manifest
        self.count, self.context, self.known, dictionary_sha = assets["lexical"]
        self.lexicon = raw.make_lexicon(self.count,self.known,dictionary_sha)
        self.models = {}
        for kind, params in assets["legacy_fit"].items():
            model = raw.LogisticSnapshot(params)
            self.models[kind] = (model,model)
        self.cuts = assets["cuts"]
        self.fce_lex, self.fce_bi, self.fce_tri = assets["fce_context"]
        self.spell_counts, self.spell_pairs = assets["spell_frequency"]
        self.spell_rule = assets["spell_rule"]
        counts, bigrams, trigrams, pairs, known, checksum = assets["language"]
        lexicon = raw.make_lexicon(counts,known,checksum)
        self.language = (counts,bigrams,trigrams,pairs,known,lexicon,checksum)
        self.spell_models = assets["spell_models"]
        self.spell_config = assets["spell_config"]
        self.spell_floor = assets["spell_floor"]
        self.article_models = assets["article_models"]
        self.actions = assets["actions"]
        self.noun_config = assets["noun_config"]
        weights = assets["noun_prior"]
        self.noun_prior = human.scorer(ann,weights["vectorizer"],weights["estimator"])
    def base_rows(self, texts, predictions):
        rows = []
        for text, (suggestion, status) in zip(texts, predictions, strict=True):
            before = raw.guarded(text, suggestion) if status == "ok" else text
            block = raw.m2_block(self.ann, text, before).strip()
            rows.append(dict(text=text, before=before, status=status, words=block.splitlines()[0][2:].split(),
                             base=raw.parse(block), refs=[]))
        return rows

    def layers(self, rows):
        checked = raw.checked_additions
        broad = [{"det": [], "spell": []} for _ in rows]
        active = [i for i, row in enumerate(rows) if row["status"] == "ok" and row["words"]]
        valid = [rows[i] for i in active]
        with patch.object(raw, "MIN_TAG_PROB", .035), patch.object(raw, "MIN_DETECT", .12):
            proposals = list(raw.proposals(self.model, self.tokenizer, valid, self.count, self.context, self.known, self.lexicon))
        for i, options in zip(active, raw.rank(valid, proposals, self.models), strict=True):
            row = rows[i]
            for group in broad[i]:
                picked = raw.select(options, group, self.cuts[group])
                if not any(raw.intersects(a, b) for j, a in enumerate(picked) for b in picked[j+1:]):
                    broad[i][group] = checked(self.ann, self.detok, row, [], picked)

        spell_later = [[] for _ in rows]
        if active:
            observed = human.observe(self.ann, self.model, self.tokenizer, valid, self.language, "application-preview")
            for i, options in zip(active, human.rank(observed, self.spell_models), strict=True):
                spell_later[i] = options["spell"]
        observed = human.from_archive(self.ann, rows, broad, self.language)
        article_later = human.rank(observed, self.article_models)
        composed_spell = [[] for _ in rows]
        composed_both = [[] for _ in rows]
        for i in active:
            row, wide = rows[i], broad[i]
            doc = self.parse(tuple(row["words"]))
            spell = [e for e in wide["spell"] if raw.spell_allowed(
                *raw.frequency(row, e, self.spell_counts, self.spell_pairs), self.spell_rule)]
            det = [e for e in wide["det"] if raw.plural_policy(doc, e)]
            spell = checked(self.ann, self.detok, row, [], spell)
            det = checked(self.ann, self.detok, row, [], det)
            both = [*spell, *det]
            if any(raw.intersects(a, b) for j, a in enumerate(both) for b in both[j+1:]):
                both = det
            both = checked(self.ann, self.detok, row, [], both)

            extra_spell = checked(self.ann, self.detok, row, spell,
                                  human.pick(spell_later[i], self.spell_config, row, spell))
            extra_spell = [e for e in extra_spell if raw.lexical_limit(row, e, self.language, self.spell_floor)]
            composed_spell[i] = [*spell, *checked(self.ann, self.detok, row, spell, extra_spell)]

            new_det = human.accepted(row, article_later[i]["det"], det, self.actions)
            old_det = []
            if row["base"] and self.noun_config:
                scored = []
                for edit in wide["det"]:
                    if any(raw.intersects(edit, fixed) for fixed in [*det, *row["base"]]):
                        continue
                    score = self.noun_prior(row, edit)
                    if score is not None:
                        delta, *_ = raw.local_evidence(self.fce_lex, self.fce_bi, self.fce_tri, row["words"], edit)
                        scored.append((score + .25 * delta, edit, True))
                old_det = raw.choose(row, sorted(scored, key=lambda item: (-item[0], item[1])), "det",
                                        self.noun_config["cut"], self.noun_config["mode"], det)
            new_det = checked(self.ann, self.detok, row, det, new_det)
            old_det = checked(self.ann, self.detok, row, det, old_det)
            union = checked(self.ann, self.detok, row, det, human.merge(new_det, old_det))
            extra = refinement.add_available([*both, *row["base"]], [*union, *extra_spell])
            composed_both[i] = [*both, *checked(self.ann, self.detok, row, both, extra)]
        return broad, composed_spell, composed_both

    def correct_batch(self, texts):
        predictions = self.parent_batch(texts)
        rows = self.base_rows(texts, predictions)
        wide, spells, composed = self.layers(rows)
        repairs = refinement.resolve(self.parse, rows, [0] * len(rows), spells)
        results = []
        for i, row in enumerate(rows):
            if row["status"] != "ok" or not row["words"]:
                results.append(predictions[i])
                continue
            seed, _ = refinement.validate_repair(self.ann, self.detok, row, composed[i], repairs.get(i, {}))
            doc = self.parse(tuple(row["words"]))
            proposals = [e for e in wide[i]["det"] if not refinement.veto(doc, e, self.config["profile"])]
            for method in self.config["extra"]:
                proposals.extend(refinement.certain_articles(doc, self.ipa, method))
            extra = refinement.add_available([*row["base"], *seed], proposals)
            added = raw.checked_additions(self.ann, self.detok, row, seed, extra)
            _, _, target = raw.apply(self.ann, self.detok, row, [*seed, *added])
            results.append((target, "ok"))
        return results
