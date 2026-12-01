from eval.metrics import score_item, summarize

GOLD = {"number": 10, "duplicate_of": 5, "labels": ["bug V2", "pending", "topic-validation"]}


def test_hit_and_labels():
    s = score_item(GOLD, {"duplicates": [{"number": 7}, {"number": 5}], "labels": ["bug V2", "pending", "rust"],
                          "reply": "hi", "files": []}, candidates=[7, 5, 9])
    assert s["hit@1"] is False and s["hit@3"] is True and s["retrieved"] is True
    # "pending" is a status label: ignored on both sides.
    assert s["gold_labels"] == ["bug V2", "topic-validation"]
    assert s["label_precision"] == 0.5 and s["label_recall"] == 0.5


def test_empty_result_scores_zero():
    s = score_item(GOLD, None)
    assert not s["hit@3"] and s["label_precision"] is None and s["valid_output"] is False


def test_summary():
    items = [
        {**score_item(GOLD, {"duplicates": [{"number": 5}], "labels": ["bug V2"], "reply": "x"}, [5]), "tokens": 100, "seconds": 2.0},
        {**score_item(GOLD, {}, [1]), "tokens": 50, "seconds": 4.0, "error": "boom"},
    ]
    s = summarize(items)
    assert s["n"] == 2 and s["errors"] == 1 and s["hit@1"] == 0.5 and s["retrieval_recall"] == 0.5
    assert s["avg_tokens"] == 100 and s["median_seconds"] == 2.0
