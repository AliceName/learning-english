"""Keep similarly sized GECToR inputs together while preserving original sentence order."""

def make_parent_batch(gector, bundle):
    from gector import load_verb_dict, predict

    model, tokenizer = gector.model, gector.tokenizer
    config = model.config
    encode, decode = load_verb_dict(str(bundle/"verb-form-vocab.txt"))

    def tokenize_batch(*args, **kwargs):
        if kwargs.get("padding") == "max_length":
            kwargs["padding"] = "longest"
        return tokenizer(*args, **kwargs)

    def correct(texts):
        sources = [" ".join(t.text for t in gector.ann.nlp.make_doc(text) if not t.is_space)
                   for text in texts]
        lengths = [len(tokenizer(["$START", *value.split()], is_split_into_words=True,
                                 add_special_tokens=not config.is_official_model).input_ids) for value in sources]
        valid = [i for i, size in enumerate(lengths) if size <= config.max_length]
        if len(valid) > 8:
            valid.sort(key=lengths.__getitem__)
        edited = predict(model, tokenize_batch, [sources[i] for i in valid], encode, decode,
                         keep_confidence=0.0, min_error_prob=0.6, batch_size=8) if valid else []
        result = [(text, "over_budget") for text in texts]
        for i, value in zip(valid, edited, strict=True):
            text = texts[i] if value == sources[i] else gector.detok(value.split())
            result[i] = (text or texts[i], "ok" if text else "incomplete")
        return result

    return correct
