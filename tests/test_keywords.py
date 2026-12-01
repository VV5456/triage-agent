from agent.keywords import fallback_queries, identifiers, shorter, significant_words


def test_significant_words_drop_stopwords_and_dupes():
    assert significant_words("Using PrivateAttr with defaults is slower than a regular Field") == [
        "PrivateAttr", "defaults", "slower", "regular"
    ]


def test_identifiers_from_backticks_and_code_shapes():
    ids = identifiers("`ByteSize` ignores suffixes; model_validate() and TypeAdapter too")
    assert ids[:3] == ["ByteSize", "model_validate", "TypeAdapter"]


def test_fallback_queries_are_short():
    queries, code = fallback_queries("[BUG] `ByteSize` silently ignores invalid trailing characters", "")
    assert all(len(q.split()) <= 3 for q in queries)
    assert "ByteSize" in queries[0] and code == ["ByteSize"]


def test_shorter_keeps_identifiers():
    assert shorter("revalidate_instances never reruns model_validator") == "revalidate_instances model_validator"
    assert shorter("two words") is None
