"""Report cards, study plans and history, always filtered by the signed-in user."""
import json
from datetime import datetime, timedelta, timezone
from typing import Literal

import sqlalchemy as sa
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.auth import current_user
from app.services.trial_service import TrialError, trial_manager
from app.services.trial_store import report_cards as cards

router = APIRouter(prefix="/report-cards")


class PlanUpdate(BaseModel):
    hours: Literal[24, 48] | None = None
    done: list[str] | None = None


def _user(user: str | None = Depends(current_user)) -> str:
    if not user:
        raise TrialError(status_code=404, code="AUTH_DISABLED", message="Accounts are not enabled.")
    return user


def _utc(value):
    return value.replace(tzinfo=timezone.utc) if value and not value.tzinfo else value


def _rows(user: str, *where):
    query = sa.select(cards).where(cards.c.user_id == user, *where).order_by(cards.c.created_at)
    with trial_manager.store.engine.connect() as db:
        return db.execute(query).all()


def _status(row, retried: dict) -> str:
    retrial = retried.get(row.id)
    if retrial:
        return "Improvement demonstrated" if retrial["improved"] else "Retest completed"
    return advance(row)


GRACE = timedelta(hours=24)
# A card may first be read long after its deadline, so Pending can jump ahead.
NEXT = {"Pending": {"Active", "Retest due", "Deadline missed"}, "Active": {"Retest due", "Deadline missed"},
        "Retest due": {"Deadline missed"}, "Deadline missed": set()}


def advance(row) -> str:
    """Server clock decides; the stored state only ever moves forward."""
    now = datetime.now(timezone.utc)
    if not row.due_at:
        target = "Pending"
    elif now < _utc(row.due_at):
        target = "Active"
    else:
        target = "Retest due" if now < _utc(row.due_at) + GRACE else "Deadline missed"
    if target not in NEXT.get(row.state, set()):
        return row.state
    with trial_manager.store.engine.begin() as db:
        db.execute(cards.update().where(cards.c.id == row.id, cards.c.state == row.state)
                   .values(state=target))
    return target


def concept_progress(old: dict, new: dict) -> list[dict]:
    """A concept counts as retested only if a new expected point rests on the same code."""
    later = [(q["file"], p) for q in new["questions"] for p in q.get("points", [])]
    result = []
    for q in old["questions"]:
        for point in q.get("points", []):
            if point["status"] == "covered":
                continue
            matches = [p["status"] for f, p in later
                       if f == q["file"] and set(p["code"]) & set(point["code"])]
            state = ("not retested" if not matches else
                     "improved" if all(m == "covered" for m in matches) else "still weak")
            result.append({"concept": point["text"], "status": state})
    return result


def _view(rows) -> list[dict]:
    parsed = [(r, json.loads(r.data)) for r in rows]
    by_id = {r.id: d for r, d in parsed}
    retried: dict = {}
    for row, data in parsed:
        old = by_id.get(data["retrial_of"])
        if old:
            comparable = old["config"] == data["config"] and old["repo"] == data["repo"]
            data["comparison"] = {"comparable": comparable, "previous_score": old["score"],
                                  "concepts": concept_progress(old, data)}
            improved = comparable and data["score"] > old["score"]
            previous = retried.get(data["retrial_of"], {}).get("improved", False)
            retried[data["retrial_of"]] = {"improved": improved or previous}
    return [{**data, "id": row.id, "date": _utc(row.created_at).isoformat(),
             "due_at": row.due_at and _utc(row.due_at).isoformat(),
             "done": json.loads(row.done), "status": _status(row, retried)}
            for row, data in parsed]


@router.get("")
def history(page: int = Query(1, ge=1), user: str = Depends(_user)):
    views = _view(_rows(user))
    scores = [v["score"] for v in views]
    newest = views[::-1]
    return {
        "stats": {"total": len(views), "passed": sum(v["passed"] for v in views),
                  "failed": sum(not v["passed"] for v in views),
                  "average": round(sum(scores) / len(scores)) if scores else None,
                  "latest": scores[-1] if scores else None,
                  "mastery": views[-1]["mastery"] if views else None},
        "pages": max(1, -(-len(views) // 10)),
        "items": newest[(page - 1) * 10:page * 10],
    }


@router.patch("/{card_id}/plan")
def update_plan(card_id: str, body: PlanUpdate, user: str = Depends(_user)):
    row = next(iter(_rows(user, cards.c.id == card_id)), None)
    if not row:
        raise TrialError(status_code=404, code="NOT_FOUND", message="Report card not found.")
    values: dict = {}
    if body.hours and not row.due_at:  # A deadline cannot be pushed back.
        values["due_at"] = datetime.now(timezone.utc) + timedelta(hours=body.hours)
    if body.done is not None:
        topics = json.loads(row.data)["study_topics"]
        values["done"] = json.dumps([t for t in topics if t in body.done])
    if values:
        with trial_manager.store.engine.begin() as db:
            db.execute(cards.update().where(
                cards.c.id == card_id,
                cards.c.due_at.is_(None) if "due_at" in values else sa.true(),
            ).values(**values))
    return {"ok": True}
