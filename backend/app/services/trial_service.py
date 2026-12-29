import ast
import copy
import re
import textwrap
import json
import logging
import os
import random
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from app.core.log import bind, log_event
from app.schemas.question import ExpectedPoint
from app.schemas.trial import MAX_ANSWER_LENGTH, TrialQuestionResponse
from app.services.language import LANGUAGE
from app.services.report_service import build_report
from app.services.trial_store import LeaseLost, SqlTrialStore, report_cards
from app.services.llm import BudgetExhaustedError, ProviderConfigError
from app.services.answer_evaluation_service import (
    AnswerEvaluationError,
    evaluate_answer,
    to_public_evaluation,
)
from app.services.question_service import (
    MAX_CANDIDATE_FUNCTIONS,
    InconclusiveQuestionError,
    NoValidQuestionError,
    generate_question,
)
from app.services.repository_service import RepositoryError, validate_github_url

MAX_ACTIVE_TRIALS = 50
MAX_ROUNDS = 3
TRIAL_TTL = timedelta(hours=2)
# A candidate whose model output stays unusable in this many requests is dropped.
MAX_INCONCLUSIVE_STRIKES = 2


class TrialStage(str, Enum):
    READY = "ready"
    BUSY = "busy"
    AWAITING_ANSWER = "awaiting_answer"
    JUDGED = "judged"
    FINISHED = "finished"


class TrialError(Exception):
    """Structured API error mapped directly to the Code Court error envelope."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass
class TrialRound:
    question_id: str
    number: int
    public_question: dict[str, Any]
    private_question: dict[str, Any]
    function_source: str
    function_metadata: dict[str, Any]
    answer: str | None = None
    result: dict[str, Any] | None = None
    # Sanitised response, replayed if the client never received it.
    public_response: dict[str, Any] | None = None


@dataclass
class Trial:
    trial_id: str
    repo: str
    candidates: list[dict[str, Any]]
    next_candidate: int = 0
    rounds: list[TrialRound] = field(default_factory=list)
    # Validated questions prepared but not yet asked.
    bank: list[TrialRound] = field(default_factory=list)
    rejected: set[tuple[str, int, int]] = field(default_factory=set)
    strikes: dict[tuple[str, int, int], int] = field(default_factory=dict)
    stage: TrialStage = TrialStage.READY
    language: str = "english"
    commit_sha: str | None = None
    owner: str | None = None
    cancelled: bool = False
    job_id: str | None = None
    prep: str = "generating"
    count: int = MAX_ROUNDS
    difficulty: str | None = None
    question_type: str = "mixed"
    mode: str = "standard"
    retrial_of: str | None = None
    previous: list[str] = field(default_factory=list)
    created_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    touched_at: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    lock: threading.Lock = field(default_factory=threading.Lock)


def _candidate_key(file_path: str, start_line: int, end_line: int) -> tuple[str, int, int]:
    return (file_path, start_line, end_line)


def _key_of(candidate: dict[str, Any]) -> tuple[str, int, int]:
    key = _candidate_key(candidate["file_path"], candidate["line"], candidate["end_line"])
    # Later passes ask a further question about the same function.
    return (*key, candidate["pass"]) if candidate.get("pass") else key


def _consumed_keys(trial: Trial) -> set[tuple[str, int, int]]:
    used = {
        _key_of({**r.function_metadata, "line": r.function_metadata["start_line"]})
        for r in [*trial.rounds, *trial.bank]
    }
    return used | trial.rejected


def _record_outcomes(trial: Trial, rejected, inconclusive) -> None:
    trial.rejected.update(tuple(key) for key in rejected)
    for key in map(tuple, inconclusive):
        trial.strikes[key] = trial.strikes.get(key, 0) + 1
        if trial.strikes[key] >= MAX_INCONCLUSIVE_STRIKES:
            trial.rejected.add(key)


def _advance_cursor(trial: Trial) -> None:
    consumed = _consumed_keys(trial)
    while (trial.next_candidate < len(trial.candidates)
           and _key_of(trial.candidates[trial.next_candidate]) in consumed):
        trial.next_candidate += 1


def _has_unused_candidate(trial: Trial) -> bool:
    consumed = _consumed_keys(trial)
    return any(_key_of(c) not in consumed for c in trial.candidates)


def _failure(status: int, code: str, message: str, retryable: bool) -> TrialError:
    return TrialError(status_code=status, code=code, message=message, retryable=retryable)


def _misconfigured() -> TrialError:
    return _failure(502, "SARVAM_MISCONFIGURED",
                    "The judge is not set up correctly. The server owner must check the "
                    "Sarvam API key and credits.", False)


def _out_of_time() -> TrialError:
    return _failure(503, "COURT_TIMEOUT",
                    "The judge took too long. Nothing was lost; try again.", True)


def _question_call_limit_reached() -> TrialError:
    return _failure(
        503,
        "QUESTION_CALL_LIMIT",
        "The judge reached the model-call limit before completing a question. "
        "Nothing was lost; try again.",
        True,
    )


def _restore(data: dict[str, Any]) -> Trial:
    for key in ("rounds", "bank"):
        data[key] = [TrialRound(**r) for r in data[key]]
    data["rejected"] = {tuple(k) for k in data["rejected"]}
    data["strikes"] = {tuple(k): v for k, v in data["strikes"]}
    for key in ("created_at", "touched_at"):
        data[key] = datetime.fromisoformat(data[key])
    trial = Trial(**data)
    trial.stage = TrialStage(data["stage"])
    # A restart interrupted a request: return to the last stable stage.
    if trial.stage == TrialStage.BUSY:
        unanswered = trial.rounds and trial.rounds[-1].public_response is None
        trial.stage = (TrialStage.AWAITING_ANSWER if unanswered
                       else TrialStage.JUDGED if trial.rounds else TrialStage.READY)
    return trial


def _shape(source: str) -> str:
    try:
        tree = ast.parse(textwrap.dedent(source))
    except SyntaxError:
        return source
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.name = "_"
    return ast.dump(tree)


def _near_duplicate(trial: Trial, question: dict[str, Any]) -> bool:
    """Copy-pasted functions asked about in nearly the same words."""
    words = set(re.findall(r"\w+", question["question"].casefold()))
    for r in [*trial.rounds, *trial.bank]:
        other = set(re.findall(r"\w+", r.public_question["question"].casefold()))
        if (r.public_question["file"] == question["file"]
                and len(words & other) >= 0.8 * len(words | other)
                and _shape(r.function_source) == _shape(question["source"])):
            return True
    return False


class TrialManager:
    def __init__(
        self,
        *,
        max_trials: int = MAX_ACTIVE_TRIALS,
        ttl: timedelta = TRIAL_TTL,
        clock: Callable[[], datetime] | None = None,
        store: SqlTrialStore | None = None,
    ) -> None:
        self._store = store
        self._tokens: dict[str, str] = {}
        self._max_trials = max_trials
        self._ttl = ttl
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._trials: dict[str, Trial] = {}
        self._registry_lock = threading.Lock()

    def _purge_expired_locked(self, now: datetime) -> None:
        for trial_id, trial in list(self._trials.items()):
            if now - trial.touched_at < self._ttl:
                continue
            # Never remove a locked trial.
            if trial.lock.acquire(blocking=False):
                try:
                    if now - trial.touched_at >= self._ttl:
                        del self._trials[trial_id]
                finally:
                    trial.lock.release()

    def validate_repo_and_check_capacity(self, repo_url: str) -> str:
        try:
            owner, repo = validate_github_url(repo_url)
        except RepositoryError as exc:
            raise TrialError(
                status_code=400,
                code="BAD_REPO",
                message="Only public HTTPS GitHub repository URLs are supported.",
                retryable=False,
            ) from exc

        now = self._clock()
        with self._registry_lock:
            self._purge_expired_locked(now)
            if len(self._trials) >= self._max_trials:
                raise TrialError(
                    status_code=429,
                    code="LIMIT",
                    message="Maximum number of active trials has been reached.",
                    retryable=False,
                )

        return f"{owner}/{repo}"

    def create_trial(
        self,
        repo: str,
        candidates: list[dict[str, Any]],
    ) -> Trial:
        if not candidates:
            raise TrialError(
                status_code=422,
                code="NO_PYTHON",
                message="No eligible Python functions were found in the repository.",
                retryable=False,
            )
        if len({_key_of(c) for c in candidates}) < MAX_ROUNDS:
            raise TrialError(
                status_code=422,
                code="NOT_ENOUGH_FUNCTIONS",
                message=f"A trial needs at least {MAX_ROUNDS} suitable Python functions; "
                        "this repository has fewer.",
                retryable=False,
            )

        now = self._clock()
        trial = Trial(
            trial_id=uuid.uuid4().hex,
            repo=repo,
            candidates=list(candidates),
            next_candidate=0,
            rounds=[],
            stage=TrialStage.READY,
            created_at=now,
            touched_at=now,
        )

        with self._registry_lock:
            self._purge_expired_locked(now)
            if len(self._trials) >= self._max_trials:
                raise TrialError(
                    status_code=429,
                    code="LIMIT",
                    message="Maximum number of active trials has been reached.",
                    retryable=False,
                )
            self._trials[trial.trial_id] = trial

        self._save(trial)
        return trial

    def get_trial(self, trial_id: str) -> Trial:
        now = self._clock()
        with self._registry_lock:
            self._purge_expired_locked(now)
            trial = self._trials.get(trial_id)
            if trial is None and self._store:
                data = self._store.load(trial_id)
                if data:
                    restored = _restore(data)
                    if now - restored.touched_at < self._ttl:
                        trial = self._trials[trial_id] = restored

        # Another worker may be ahead of this cache: refresh from the database.
        if trial is not None and self._store and trial.lock.acquire(blocking=False):
            try:
                data = self._store.load(trial_id)
                if data:
                    fresh = _restore(data)
                    if self._store.leased(trial_id):
                        fresh.stage = TrialStage(data["stage"])
                    for item in fields(Trial):
                        if item.name != "lock":
                            setattr(trial, item.name, getattr(fresh, item.name))
            finally:
                trial.lock.release()

        if trial is None:
            raise TrialError(
                status_code=404,
                code="TRIAL_NOT_FOUND",
                message="Trial not found or has expired.",
                retryable=False,
            )
        return trial

    def _release(self, trial: Trial) -> None:
        try:
            token = self._tokens.pop(trial.trial_id, None)
            if token:
                self._store.release(trial.trial_id, token)
        finally:
            trial.lock.release()

    def cancel(self, trial_id: str) -> None:
        """Stops preparation. An examination already under way is not cancelled."""
        trial = self.get_trial(trial_id)
        if trial.rounds:
            raise _failure(409, "ALREADY_STARTED", "The examination has already started.", False)
        trial.cancelled = True
        self._stage(trial, "cancelled")
        if self._store:
            self._store.cancel(trial_id)

    def _stage(self, trial: Trial, name: str, error: str | None = None) -> None:
        trial.prep = name
        if self._store and trial.job_id:
            self._store.set_job(trial.job_id, stage=name, error=error and error[:300])

    def _rank(self, trial: Trial) -> None:
        self._stage(trial, "ranking")
        if trial.mode == "shuffle":
            random.shuffle(trial.bank)
        elif trial.mode == "standard":
            order = ["easy", "medium", "hard"]
            trial.bank.sort(key=lambda r: order.index(r.public_question["difficulty"]))
        self._stage(trial, "ready")

    def _check_cancelled(self, trial: Trial) -> None:
        if trial.cancelled or (self._store and self._store.cancelled(trial.trial_id)):
            raise _failure(409, "CANCELLED", "Preparation was cancelled.", False)

    def _acquire_trial(self, trial_id: str) -> Trial:
        trial = self.get_trial(trial_id)

        if not trial.lock.acquire(blocking=False):
            raise TrialError(
                status_code=409,
                code="BUSY",
                message="Trial is currently processing another request.",
                retryable=True,
            )

        if self._store:
            try:
                token = self._store.claim(trial_id)
                if not token:
                    raise _failure(409, "BUSY", "Trial is currently processing another request.", True)
                self._tokens[trial_id] = token
                # Another process may have changed it: the database is authoritative.
                fresh = _restore(self._store.load(trial_id))
            except BaseException:
                self._release(trial)  # never leave the local lock held
                raise
            for item in fields(Trial):
                if item.name != "lock":
                    setattr(trial, item.name, getattr(fresh, item.name))

        now = self._clock()
        if now - trial.touched_at >= self._ttl:
            try:
                with self._registry_lock:
                    self._trials.pop(trial.trial_id, None)
            finally:
                self._release(trial)
            raise TrialError(
                status_code=404,
                code="TRIAL_NOT_FOUND",
                message="Trial not found or has expired.",
                retryable=False,
            )

        return trial

    @property
    def store(self):
        return self._store

    def set_owner(self, trial: Trial, user: str | None) -> None:
        trial.owner = user
        self._save(trial)

    def check_owner(self, trial_id: str, user: str | None) -> None:
        if user and self.get_trial(trial_id).owner != user:
            raise _failure(404, "TRIAL_NOT_FOUND", "Trial not found or has expired.", False)

    def configure(self, trial: Trial, *, count, difficulty, question_type, mode) -> None:
        # Up to three questions per function, only after every function had one.
        base = [c for c in trial.candidates if not c.get("pass")]
        trial.candidates = base + [{**c, "pass": n} for n in (1, 2) for c in base]
        available = len({_key_of(c) for c in trial.candidates})
        if mode == "third_degree":
            count = min(available, 50)
        if count > available:
            self._trials.pop(trial.trial_id, None)
            raise _failure(422, "NOT_ENOUGH_FUNCTIONS",
                           f"Only {available} suitable functions were found. Choose fewer questions.",
                           False)
        trial.count, trial.mode = count, mode
        trial.difficulty, trial.question_type = difficulty, question_type

    def link_retrial(self, trial: Trial, previous_id: str) -> None:
        card = None
        if self._store and trial.owner:
            with self._store.engine.connect() as db:
                card = db.execute(report_cards.select().where(
                    report_cards.c.id == previous_id, report_cards.c.user_id == trial.owner)).first()
        data = json.loads(card.data) if card else None
        if not data or data["repo"] != trial.repo:
            raise _failure(404, "NOT_FOUND", "Previous report card not found.", False)
        trial.retrial_of = previous_id
        def signature(path, source):
            return path, next((l.strip() for l in source.splitlines() if "def " in l), source)
        asked = {signature(q["file"], q["source"]): q for q in data["questions"] if q.get("source")}
        for c in trial.candidates:
            q = asked.get(signature(c["file_path"], c["source"]))
            if q:
                c["focus"] = f'Do not repeat this earlier question: {q["question"]}'
                if q["evaluation"]["score"] < 100:
                    c["weak_score"] = q["evaluation"]["score"]
                    c["focus"] += " Missed concepts: " + "; ".join(
                        q.get("missed") or q["evaluation"]["improvements"])[:600]
        # Weakest earlier functions come first; the rest keep their order.
        trial.candidates.sort(key=lambda c: c.get("weak_score", 101))
        trial.previous = [" ".join(q["question"].casefold().split()) for q in data["questions"]]
        self._save(trial)

    def snapshot(self, trial_id: str) -> dict[str, Any]:
        """Read-only view for page refresh. Never changes the trial and hides rubrics."""
        trial = self.get_trial(trial_id)
        current = trial.rounds[-1] if trial.rounds else None
        return {
            "trial_id": trial.trial_id, "repo": trial.repo, "language": trial.language,
            "stage": trial.stage.value, "preparation": trial.prep,
            "question": current.public_question if current else None,
            "answer": current.answer if current else None,
            "response": current.public_response if current else None,
        }

    def _prepare_step(self, trial: Trial, generator) -> None:
        self._check_cancelled(trial)
        try:
            self._prepare_one(trial, generator)
        except TrialError as exc:
            ready = len(trial.bank)
            # Third Degree takes every question that validates.
            exhausted = not _has_unused_candidate(trial)
            if trial.mode == "third_degree" and exhausted and ready >= MAX_ROUNDS:
                trial.count = ready
            elif exhausted and exc.code == "NO_VALID_QUESTION":
                raise _failure(503, "NO_VALID_QUESTION",
                               f"Only {ready} of {trial.count} questions could be validated. "
                               "Start again with fewer.", False) from exc
            else:
                self._stage(trial, "insufficient" if exhausted else "failed", exc.message)
                self._save(trial)
                raise
        if len(trial.rounds) + len(trial.bank) >= trial.count and trial.prep != "ready":
            self._rank(trial)
        self._save(trial)

    def prepare(self, trial_id: str, *, generator=generate_question) -> dict[str, Any]:
        trial = self._acquire_trial(trial_id)
        try:
            if not trial.rounds and len(trial.bank) < trial.count:
                self._prepare_step(trial, generator)
            trial.touched_at = self._clock()
            prepared = len(trial.rounds) + len(trial.bank)
            return {"prepared": prepared, "total": trial.count, "ready": prepared >= trial.count,
                    "stage": trial.prep}
        finally:
            self._release(trial)

    def _save(self, trial: Trial, report: dict | None = None) -> None:
        if self._store:
            try:
                self._store.save(trial, self._tokens.get(trial.trial_id), report)
            except LeaseLost as exc:
                raise _failure(409, "BUSY", "Another request took over this trial. Retry.",
                               True) from exc

    def generate_next_question(
        self,
        trial_id: str,
        *,
        generator: Callable[..., dict[str, Any]] = generate_question,
    ) -> dict[str, Any]:
        bind(trial_id=trial_id, operation="question")
        trial = self._acquire_trial(trial_id)
        try:
            bind(round=len(trial.rounds) + 1, stage=trial.stage.value)

            # The question exists but the client may never have received it.
            if trial.stage == TrialStage.AWAITING_ANSWER:
                trial.touched_at = self._clock()
                log_event("question_replayed", round=trial.rounds[-1].number)
                return dict(trial.rounds[-1].public_question)

            if trial.stage == TrialStage.FINISHED or len(trial.rounds) >= trial.count:
                raise _failure(409, "WRONG_STAGE",
                               "This trial has already finished all rounds.", False)

            if trial.stage not in {TrialStage.READY, TrialStage.JUDGED}:
                raise _failure(409, "WRONG_STAGE",
                               "Cannot generate a question in the current trial stage.", False)

            if not trial.rounds:
                self._check_cancelled(trial)
            # The whole bank is prepared before the first question is shown.
            # Prepared items survive a failed request, so a retry resumes.
            while len(trial.rounds) + len(trial.bank) < trial.count:
                self._prepare_step(trial, generator)

            item = trial.bank.pop(0)
            item.number = item.public_question["number"] = len(trial.rounds) + 1
            item.public_question["total"] = trial.count
            trial.rounds.append(item)
            old, trial.stage = trial.stage, TrialStage.AWAITING_ANSWER
            trial.touched_at = self._clock()
            self._log_transition(old, trial.stage)
            return dict(item.public_question)
        finally:
            try:
                self._save(trial)
            finally:
                self._release(trial)

    def _prepare_one(self, trial: Trial, generator) -> None:
            consumed = _consumed_keys(trial)
            unused = [
                c for c in trial.candidates[trial.next_candidate:]
                if _key_of(c) not in consumed
            ]
            # Functions whose replies were unreadable go to the back, so that
            # "Try again" tries different code while any is left.
            unused.sort(key=lambda c: trial.strikes.get(_key_of(c), 0))
            attempt_slice = unused[:MAX_CANDIDATE_FUNCTIONS]

            if not attempt_slice:
                raise _failure(503, "NO_VALID_QUESTION",
                               "No unused candidate functions remain to generate a question. "
                               "Start a new trial.", False)

            previous_stage = trial.stage
            trial.stage = TrialStage.BUSY
            self._log_transition(previous_stage, trial.stage)
            started = time.monotonic()
            committed = False
            try:
                LANGUAGE.set(trial.language)
                for c in attempt_slice:
                    if c.get("pass"):
                        asked = [r.public_question["question"] for r in [*trial.rounds, *trial.bank]
                                 if r.function_metadata["start_line"] == c["line"]
                                 and r.function_metadata["file_path"] == c["file_path"]]
                        c["focus"] = ("Ask about a different behaviour, using different source "
                                      "lines, than: " + " | ".join(asked))[:900]
                self._stage(trial, "generating")
                constraints: dict[str, Any] = {}
                if trial.difficulty:
                    constraints["difficulty"] = trial.difficulty
                if trial.question_type != "mixed":
                    constraints["categories"] = (("tradeoff",) if trial.question_type == "decisions"
                                                 else ("edge_case", "failure"))
                generated = generator(
                    attempt_slice[0]["file_path"],
                    attempt_slice[0],
                    fallback_candidates=attempt_slice[1:] or None,
                    **constraints,
                )
                self._stage(trial, "validating")
                self._commit_question(trial, attempt_slice, generated)
                committed = True
                log_event("question_prepared", prepared=len(trial.bank),
                          latency_ms=round((time.monotonic() - started) * 1000))
            except NoValidQuestionError as exc:
                rejected = exc.rejected
                if rejected is None:
                    rejected = [_key_of(c) for c in attempt_slice]
                _record_outcomes(trial, rejected, [])
                if _has_unused_candidate(trial):
                    raise _failure(503, "NO_VALID_QUESTION",
                                   "Could not generate a valid question for this trial.",
                                   True) from exc
                raise _failure(503, "NO_VALID_QUESTION",
                               "No usable functions are left. Start a new trial.", False) from exc
            except InconclusiveQuestionError as exc:
                _record_outcomes(trial, exc.rejected, exc.inconclusive)
                # Do not offer a retry that has no function left to try.
                if not _has_unused_candidate(trial):
                    raise _failure(503, "NO_VALID_QUESTION",
                                   "No usable functions are left. Start a new trial.",
                                   False) from exc
                raise _failure(502, "MODEL_OUTPUT_INVALID",
                               "The judge's reply could not be read. Please try again.",
                               True) from exc
            except (ProviderConfigError, BudgetExhaustedError) as exc:
                _record_outcomes(trial, getattr(exc, "rejected", []),
                                 getattr(exc, "inconclusive", []))
                if isinstance(exc, ProviderConfigError):
                    raise _misconfigured() from exc
                if exc.category == "budget_deadline":
                    raise _out_of_time() from exc
                if exc.category == "budget_calls":
                    raise _question_call_limit_reached() from exc
                raise _failure(
                    503,
                    "QUESTION_BUDGET_EXHAUSTED",
                    "The judge could not complete the question within its request "
                    "budget. Nothing was lost; try again.",
                    True,
                ) from exc
            except Exception as exc:
                # Only candidates already rejected on merit are recorded.
                _record_outcomes(trial, getattr(exc, "rejected", None) or [], [])
                log_event("question_error", logging.ERROR, error_category=type(exc).__name__)
                raise _failure(502, "SARVAM_UNAVAILABLE",
                               "Question generation service is currently unavailable.",
                               True) from exc
            finally:
                trial.stage = previous_stage
                trial.touched_at = self._clock() if committed else trial.touched_at
                if not committed:
                    _advance_cursor(trial)
                    self._log_transition(TrialStage.BUSY, previous_stage)

    @staticmethod
    def _log_transition(old: TrialStage, new: TrialStage, **fields) -> None:
        log_event("state_transition", transition=f"{old.value}->{new.value}", **fields)

    def _commit_question(
        self,
        trial: Trial,
        attempt_slice: list[dict[str, Any]],
        generated: dict[str, Any],
    ) -> None:
        """Validates everything first and only then changes the trial."""
        matched_key = _candidate_key(
            generated["file_path"],
            generated["line_range"]["start"],
            generated["line_range"]["end"],
        )
        keys = [_key_of(c)[:3] for c in attempt_slice]
        if matched_key not in keys:
            raise ValueError("Generated question does not match an attempted candidate.")
        selected = attempt_slice[keys.index(matched_key)]
        matched_key = _key_of(selected)

        points = [ExpectedPoint.model_validate(p) for p in generated["expected_points"]]
        if not points:
            raise ValueError("Generated question has no expected points.")

        question_meta = generated["question"]
        round_number = len(trial.rounds) + len(trial.bank) + 1
        public_question = {
            "question_id": uuid.uuid4().hex,
            "number": round_number,
            "question": question_meta["question"],
            "category": question_meta["category"],
            "difficulty": question_meta["difficulty"],
            "file": selected["file_path"],
            "function": selected["name"],
            "start_line": selected["line"],
            "end_line": selected["end_line"],
            "source": selected["source"],
            # Significance: the selector's ranking of this function, not its difficulty.
            "importance": selected.get("importance", "important"),
            "total": trial.count,
        }
        TrialQuestionResponse.model_validate(public_question)
        trial_round = TrialRound(
            question_id=public_question["question_id"],
            number=round_number,
            public_question=public_question,
            private_question=generated,
            function_source=selected["source"],
            function_metadata={
                "file_path": selected["file_path"],
                "name": selected["name"],
                "start_line": selected["line"],
                "end_line": selected["end_line"],
                "pass": selected.get("pass", 0),
                "context": selected.get("context", ""),
            },
        )

        inconclusive = {tuple(k) for k in generated.get("inconclusive_candidates", [])}
        # Candidates tried before the selected one were rejected, unless unjudged.
        full = [_key_of(c) for c in attempt_slice]
        skipped = [k for k in full[:full.index(matched_key)] if k not in inconclusive]
        rejected = generated.get("rejected_candidates", [])
        _record_outcomes(trial, [*rejected, *skipped], inconclusive)

        # Enforce the configuration even if the provider ignored the schema.
        wanted = {"implementation": ("edge_case", "failure"), "decisions": ("tradeoff",)}
        if (trial.difficulty not in (None, public_question["difficulty"])
                or public_question["category"] not in wanted.get(
                    trial.question_type, (public_question["category"],))):
            trial.rejected.add(matched_key)
            return
        text = " ".join(public_question["question"].casefold().split())
        words = set(re.findall(r"\w+", text))
        lines = {n for point in points for n in point.lines}
        for r in [*trial.rounds, *trial.bank]:
            if (r.function_metadata["file_path"], r.function_metadata["start_line"]) != (
                    selected["file_path"], selected["line"]):
                continue
            used = {n for p in r.private_question["expected_points"]
                    for n in ExpectedPoint.model_validate(p).lines}
            other = set(re.findall(r"\w+", r.public_question["question"].casefold()))
            # Same evidence or same wording means the same concept.
            if (len(lines & used) >= 0.5 * len(lines | used)
                    or len(words & other) >= 0.6 * len(words | other)):
                trial.rejected.add(matched_key)
                return
        for old in trial.previous:  # retrial: reject reworded near-copies too
            other = set(re.findall(r"\w+", old))
            if len(words & other) >= 0.8 * len(words | other):
                trial.rejected.add(matched_key)
                return
        if text not in trial.previous and not _near_duplicate(trial, public_question) and all(" ".join(r.public_question["question"].casefold().split()) != text
               or (r.function_metadata["file_path"], r.function_source) != (selected["file_path"], selected["source"])
               for r in [*trial.rounds, *trial.bank]):
            trial.bank.append(trial_round)
        else:
            trial.rejected.add(matched_key)
        _advance_cursor(trial)

    def submit_answer(
        self,
        trial_id: str,
        question_id: str,
        answer: str,
        *,
        evaluator: Callable[..., dict[str, Any]] = evaluate_answer,
    ) -> dict[str, Any]:
        bind(trial_id=trial_id, operation="answer")
        trial = self._acquire_trial(trial_id)
        try:
            cleaned_answer = answer.strip() if isinstance(answer, str) else ""
            bind(round=len(trial.rounds), stage=trial.stage.value)

            # A committed result is checked before the stage, so a lost verdict
            # (including the final one) can always be fetched again.
            committed_round = next(
                (r for r in trial.rounds
                 if r.question_id == question_id and r.public_response is not None),
                None,
            )
            if committed_round is not None:
                if cleaned_answer != committed_round.answer:
                    raise _failure(409, "WRONG_STAGE",
                                   "This question has already been evaluated with a "
                                   "different answer.", False)
                trial.touched_at = self._clock()
                log_event("verdict_replayed", round=committed_round.number)
                return copy.deepcopy(committed_round.public_response)

            if trial.stage != TrialStage.AWAITING_ANSWER:
                raise _failure(409, "WRONG_STAGE", "Trial is not awaiting an answer.", False)

            if not trial.rounds or trial.rounds[-1].question_id != question_id:
                raise _failure(409, "WRONG_STAGE",
                               "Submitted question_id does not match the current active question.",
                               False)

            current_round = trial.rounds[-1]
            if not cleaned_answer:
                raise _failure(422, "INVALID_ANSWER", "Answer cannot be empty.", False)
            if len(cleaned_answer) > MAX_ANSWER_LENGTH:
                raise _failure(422, "ANSWER_TOO_LONG",
                               f"Keep the answer under {MAX_ANSWER_LENGTH} characters.", False)

            if current_round.answer is not None and cleaned_answer != current_round.answer:
                raise _failure(409, "WRONG_STAGE",
                               "An answer has already been submitted for this question.", False)

            previous_stage = trial.stage
            trial.stage = TrialStage.BUSY
            if current_round.answer is None:
                current_round.answer = cleaned_answer
            self._save(trial)

            self._log_transition(previous_stage, trial.stage)
            committed = False
            try:
                question_meta = current_round.private_question["question"]
                fn_meta = current_round.function_metadata
                expected_points = current_round.private_question["expected_points"]

                try:
                    LANGUAGE.set(trial.language)
                    evaluation_result = evaluator(
                        question=question_meta["question"],
                        category=question_meta.get("category"),
                        difficulty=question_meta.get("difficulty"),
                        file_path=fn_meta["file_path"],
                        function_name=fn_meta["name"],
                        start_line=fn_meta["start_line"],
                        end_line=fn_meta["end_line"],
                        function_source=current_round.function_source,
                        expected_points=expected_points,
                        candidate_answer=current_round.answer,
                        **({"context": fn_meta["context"]} if fn_meta.get("context") else {}),
                    )
                except ProviderConfigError as exc:
                    raise _misconfigured() from exc
                except BudgetExhaustedError as exc:
                    if exc.category == "budget_deadline":
                        raise _out_of_time() from exc
                    if exc.category == "budget_calls":
                        raise _failure(
                            503,
                            "EVALUATION_CALL_LIMIT",
                            "Answer evaluation reached its call limit. Please retry.",
                            True,
                        ) from exc
                    raise _failure(
                        503,
                        "EVALUATION_BUDGET_EXHAUSTED",
                        "Answer evaluation exhausted its execution budget. Please retry.",
                        True,
                    ) from exc
                except AnswerEvaluationError as exc:
                    raise _failure(502, "EVALUATION_FAILED",
                                   "Answer evaluation failed. Please retry.", True) from exc
                except Exception as exc:
                    log_event("evaluation_error", logging.ERROR,
                              error_category=type(exc).__name__)
                    raise _failure(502, "SARVAM_UNAVAILABLE",
                                   "Answer evaluation service is currently unavailable.",
                                   True) from exc

                try:
                    public_evaluation = to_public_evaluation(
                        evaluation_result,
                        expected_points=expected_points,
                    )
                except Exception as exc:
                    raise TrialError(
                        status_code=502,
                        code="EVALUATION_FAILED",
                        message="Answer evaluation failed. Please retry.",
                        retryable=True,
                    ) from exc

                trial_finished = len(trial.rounds) >= trial.count
                now = self._clock()
                response_payload = {
                    "question_id": current_round.question_id,
                    "answer_received": True,
                    "evaluation_status": "completed",
                    "round_number": current_round.number,
                    "trial_finished": trial_finished,
                    "evaluation": public_evaluation,
                }

                if trial_finished:
                    response_payload["report"] = build_report(
                        [r.public_response["evaluation"] for r in trial.rounds[:-1]]
                        + [public_evaluation],
                        [r.public_question.get("importance", "important") for r in trial.rounds],
                        [r.public_question["category"] for r in trial.rounds],
                        [f'{r.public_question["file"]}: {r.public_question["function"]}'
                         for r in trial.rounds])

                # Commit only after evaluation and public response construction succeed.
                current_round.result = evaluation_result
                current_round.public_response = copy.deepcopy(response_payload)
                trial.stage = (
                    TrialStage.FINISHED if trial_finished else TrialStage.JUDGED
                )
                if trial_finished and self._store and trial.owner:
                    try:
                        self._save(trial, response_payload["report"])
                    except Exception:
                        current_round.result = current_round.public_response = None
                        raise
                trial.touched_at = now
                committed = True
                self._log_transition(TrialStage.BUSY, trial.stage)
                return response_payload
            except TrialError:
                raise
            except Exception as exc:
                raise TrialError(
                    status_code=502,
                    code="EVALUATION_FAILED",
                    message="Answer evaluation failed. Please retry.",
                    retryable=True,
                ) from exc
            finally:
                if not committed:
                    trial.stage = previous_stage
                    self._log_transition(TrialStage.BUSY, previous_stage)
        finally:
            try:
                self._save(trial)
            finally:
                self._release(trial)


trial_manager = TrialManager(
    store=SqlTrialStore(os.environ["DATABASE_URL"]) if os.getenv("DATABASE_URL") else None
)
