import pytest

from app.services.report_service import build_report


@pytest.mark.parametrize("scores,total,passed,mastery", [
    ([0, 0, 0], 0, False, 1), ([59, 59, 60], 59, False, 6),
    ([60, 60, 60], 60, True, 6), ([100, 100, 100], 100, True, 10)])
def test_report(scores, total, passed, mastery):
    r = build_report([{"score": s, "improvements": ["x"]} for s in scores])
    assert (r["score"], r["passed"], r["mastery"]) == (total, passed, mastery)
    assert r["study_topics"] == ([] if total == 100 else ["x"])
