"""Final verdict. Python alone computes it; no model call."""
SCORING_VERSION = 2
PASS_SCORE = 60


CRITICAL_MINIMUM = 50


def _average(labels: list[str] | None, scores: list[int]) -> dict[str, int]:
    groups: dict[str, list[int]] = {}
    for label, score in zip(labels or [], scores):
        groups.setdefault(label, []).append(score)
    return {k: (2 * sum(v) + len(v)) // (2 * len(v)) for k, v in groups.items()}


def build_report(evaluations: list[dict], importance: list[str] | None = None,
                 categories: list[str] | None = None, topics: list[str] | None = None) -> dict:
    scores = [e["score"] for e in evaluations]
    total = (2 * sum(scores) + len(scores)) // (2 * len(scores))  # round half up
    critical = [s for s, i in zip(scores, importance or []) if i == "critical"]
    study = [t for e in evaluations if e["score"] < 100 for t in e["improvements"]]
    return {
        "scoring_version": SCORING_VERSION,
        "score": total,
        "passed": total >= PASS_SCORE and (not critical or sum(critical) >= CRITICAL_MINIMUM * len(critical)),
        "mastery": max(1, min(10, (total + 5) // 10)),
        "round_scores": scores,
        "study_topics": list(dict.fromkeys(study)),
        "by_category": _average(categories, scores),
        "by_importance": _average(importance, scores),
        "topics": [{"topic": t, "score": s} for t, s in zip(topics or [], scores)],
        "strengths": list(dict.fromkeys(
            t for e in evaluations if e["score"] >= 50 for t in e.get("strengths", []))),
        "weaknesses": list(dict.fromkeys(study)),
    }
