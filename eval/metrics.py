"""Scoring for one triage against the ground truth, and aggregation over the eval set."""

from statistics import mean, median

# Workflow/status labels say nothing about the issue's content, so they are not scored.
STATUS_LABELS = {
    "duplicate", "pending", "awaiting author response", "awaiting author revision",
    "deferred", "feedback wanted",
}


def content_labels(labels) -> set[str]:
    return {l for l in labels or [] if l.lower() not in STATUS_LABELS}


def score_item(gold: dict, result: dict | None, candidates: list[int] | None = None) -> dict:
    result = result or {}
    predicted = [d.get("number") for d in result.get("duplicates", []) if isinstance(d, dict)]
    target = gold["duplicate_of"]
    gold_labels = content_labels(gold.get("labels"))
    pred_labels = content_labels(result.get("labels"))
    hit = gold_labels & pred_labels
    return {
        "number": gold["number"],
        "duplicate_of": target,
        "predicted_duplicates": predicted,
        "hit@1": target in predicted[:1],
        "hit@3": target in predicted[:3],
        # Retrieval ceiling: did search even surface the true duplicate? (None if unknown)
        "retrieved": (target in candidates) if candidates is not None else None,
        "gold_labels": sorted(gold_labels),
        "predicted_labels": sorted(pred_labels),
        "label_precision": len(hit) / len(pred_labels) if pred_labels else None,
        "label_recall": len(hit) / len(gold_labels) if gold_labels else None,
        "files_suggested": len(result.get("files", []) or []),
        "valid_output": bool(result.get("reply")),
    }


def _avg(values):
    values = [v for v in values if v is not None]
    return round(mean(values), 3) if values else None


def summarize(items: list[dict]) -> dict:
    ok = [i for i in items if not i.get("error")]
    return {
        "n": len(items),
        "errors": len(items) - len(ok),
        "hit@1": _avg([float(i["hit@1"]) for i in items]),
        "hit@3": _avg([float(i["hit@3"]) for i in items]),
        "retrieval_recall": _avg([float(i["retrieved"]) for i in items if i.get("retrieved") is not None]),
        "label_precision": _avg([i.get("label_precision") for i in ok]),
        "label_recall": _avg([i.get("label_recall") for i in ok]),
        "valid_output_rate": _avg([float(i.get("valid_output", False)) for i in items]),
        "avg_tokens": _avg([i.get("tokens") for i in ok]),
        "median_seconds": round(median([i["seconds"] for i in ok]), 1) if ok else None,
    }
