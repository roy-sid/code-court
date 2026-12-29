"""Trial snapshots in PostgreSQL. Used when DATABASE_URL is set."""
import json
import uuid
from dataclasses import fields
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa

class LeaseLost(Exception):
    """This worker no longer holds the trial."""


metadata = sa.MetaData()
LEASE = timedelta(minutes=3)
trials = sa.Table(
    "trials", metadata,
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("state", sa.Text, nullable=False),
    # Held by the worker that is changing the trial; expires if that worker dies.
    sa.Column("lease_until", sa.DateTime(timezone=True)),
    sa.Column("lease_owner", sa.String(32)),
    sa.Column("cancelled", sa.Boolean, nullable=False, server_default=sa.false()),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, index=True),
)


users = sa.Table(
    "users", metadata,
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("email", sa.String(254), nullable=False, unique=True),
    sa.Column("password_hash", sa.String(200), nullable=False),
    sa.Column("verified", sa.Boolean, nullable=False, server_default=sa.true()),
    sa.Column("verify_hash", sa.String(64), index=False),
    sa.Column("verify_expires", sa.DateTime(timezone=True)),
)
sessions = sa.Table(
    "sessions", metadata,
    sa.Column("token_hash", sa.String(64), primary_key=True),
    sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"),
              nullable=False, index=True),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
)


password_resets = sa.Table(
    "password_resets", metadata,
    sa.Column("token_hash", sa.String(64), primary_key=True),
    sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"),
              nullable=False),
    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
)
preparation_jobs = sa.Table(
    "preparation_jobs", metadata,
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("user_id", sa.String(32)),
    sa.Column("repo", sa.String(300), nullable=False),
    sa.Column("stage", sa.String(20), nullable=False),
    sa.Column("error", sa.String(300)),
    sa.Column("trial_id", sa.String(32), index=True),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)
report_cards = sa.Table(
    "report_cards", metadata,
    sa.Column("id", sa.String(32), primary_key=True),
    sa.Column("user_id", sa.String(32), sa.ForeignKey("users.id", ondelete="CASCADE"),
              nullable=False, index=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("data", sa.Text, nullable=False),
    # Mutable study plan, kept apart from the immutable report.
    sa.Column("due_at", sa.DateTime(timezone=True)),
    sa.Column("done", sa.Text, nullable=False, default="[]"),
    sa.Column("state", sa.String(20), nullable=False, server_default="Pending"),
)


def _missed(r) -> list[str]:
    """Expected concepts the judge did not mark as covered."""
    reviews = (r.result or {}).get("point_reviews", [])
    weak = {x["point_id"] for x in reviews if x["status"] != "covered"}
    points = [p if isinstance(p, dict) else p.model_dump() for p in r.private_question["expected_points"]]
    return [p["text"] for p in points if p["id"] in weak]


def _concepts(r) -> list[dict]:
    """Each expected concept with the code it rests on, so retrials can be matched by evidence."""
    status = {x["point_id"]: x["status"] for x in (r.result or {}).get("point_reviews", [])}
    lines, start = r.function_source.splitlines(), r.public_question["start_line"]
    result = []
    for p in r.private_question["expected_points"]:
        p = p if isinstance(p, dict) else p.model_dump()
        code = [lines[n - start].strip() for n in p["lines"] if 0 <= n - start < len(lines)]
        result.append({"text": p["text"], "code": code, "status": status.get(p["id"], "unknown")})
    return result


def _insert_card(db, trial, report: dict) -> None:
    data = {
        **report, "repo": trial.repo, "commit_sha": trial.commit_sha, "retrial_of": trial.retrial_of,
        "config": {"count": trial.count, "difficulty": trial.difficulty,
                   "type": trial.question_type, "mode": trial.mode},
        "questions": [{"question": r.public_question["question"],
                       "category": r.public_question["category"],
                       "importance": r.public_question.get("importance"),
                       "answer": r.answer, "evaluation": r.public_response["evaluation"],
                       "file": r.public_question["file"], "source": r.function_source,
                       "start_line": r.public_question["start_line"],
                       "reference_points": r.private_question["expected_points"],
                       "missed": _missed(r), "points": _concepts(r)}
                      for r in trial.rounds],
    }
    # Report cards are immutable: an existing one is never rewritten.
    if not db.scalar(sa.select(report_cards.c.id).where(report_cards.c.id == trial.trial_id)):
        db.execute(report_cards.insert().values(
            id=trial.trial_id, user_id=trial.owner, data=json.dumps(data, default=_plain),
            done="[]", created_at=datetime.now(timezone.utc)))


def save_card(engine, trial, report: dict) -> None:
    with engine.begin() as db:
        _insert_card(db, trial, report)


def _plain(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, set):
        return sorted(value)
    return value.model_dump(mode="json")


def dump(trial) -> str:
    data = {f.name: getattr(trial, f.name) for f in fields(trial) if f.name != "lock"}
    data["strikes"] = list(data["strikes"].items())
    for key in ("rounds", "bank"):
        data[key] = [vars(r) for r in data[key]]
    return json.dumps(data, default=_plain)


class SqlTrialStore:
    def __init__(self, url: str) -> None:
        for prefix in ("postgres://", "postgresql://"):
            if url.startswith(prefix):
                url = "postgresql+psycopg://" + url[len(prefix):]
        self.engine = sa.create_engine(url, pool_pre_ping=True)

    def save(self, trial, token: str | None = None, report: dict | None = None) -> None:
        """Fenced write: only the current lease holder may change a leased trial.

        With a report, the card and the final state commit together or not at all.
        """
        now = datetime.now(timezone.utc)
        values = {"state": dump(trial), "updated_at": now}
        if token:
            values["lease_until"] = now + LEASE
            allowed = trials.c.lease_owner == token
        else:
            allowed = sa.or_(trials.c.lease_until.is_(None), trials.c.lease_until < now)
        with self.engine.begin() as db:
            if not db.execute(trials.update().where(
                    trials.c.id == trial.trial_id, allowed).values(**values)).rowcount:
                if token or db.scalar(sa.select(trials.c.id).where(trials.c.id == trial.trial_id)):
                    raise LeaseLost(trial.trial_id)
                db.execute(trials.insert().values(id=trial.trial_id, **values))
            if report is not None:
                _insert_card(db, trial, report)

    def claim(self, trial_id: str) -> str | None:
        """Atomic across processes. Returns the fencing token, or None if held."""
        now, token = datetime.now(timezone.utc), uuid.uuid4().hex
        with self.engine.begin() as db:
            won = db.execute(trials.update().where(
                trials.c.id == trial_id,
                sa.or_(trials.c.lease_until.is_(None), trials.c.lease_until < now),
            ).values(lease_until=now + LEASE, lease_owner=token)).rowcount == 1
        return token if won else None

    def release(self, trial_id: str, token: str) -> None:
        with self.engine.begin() as db:
            db.execute(trials.update().where(
                trials.c.id == trial_id, trials.c.lease_owner == token,
            ).values(lease_until=None, lease_owner=None))

    def leased(self, trial_id: str) -> bool:
        with self.engine.connect() as db:
            return bool(db.scalar(sa.select(trials.c.id).where(
                trials.c.id == trial_id, trials.c.lease_until > datetime.now(timezone.utc))))

    def cancel(self, trial_id: str) -> None:
        with self.engine.begin() as db:
            db.execute(trials.update().where(trials.c.id == trial_id).values(cancelled=True))

    def cancelled(self, trial_id: str) -> bool:
        with self.engine.connect() as db:
            return bool(db.scalar(sa.select(trials.c.cancelled).where(trials.c.id == trial_id)))

    def set_job(self, job_id: str, **values) -> None:
        jobs = preparation_jobs
        values["updated_at"] = datetime.now(timezone.utc)
        with self.engine.begin() as db:
            if not db.execute(jobs.update().where(jobs.c.id == job_id).values(**values)).rowcount:
                db.execute(jobs.insert().values(id=job_id, **values))

    def load(self, trial_id: str) -> dict | None:
        with self.engine.connect() as db:
            state = db.scalar(sa.select(trials.c.state).where(trials.c.id == trial_id))
        return json.loads(state) if state else None
