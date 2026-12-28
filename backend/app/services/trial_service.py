import copy
import logging
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from app.core.log import bind, log_event
from app.schemas.question import ExpectedPoint
from app.schemas.trial import MAX_ANSWER_LENGTH, TrialQuestionResponse
from app.services.language import LANGUAGE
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
    rejected: set[tuple[str, int, int]] = field(default_factory=set)
    strikes: dict[tuple[str, int, int], int] = field(default_factory=dict)
    stage: TrialStage = TrialStage.READY
    language: str = "english"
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
    return _candidate_key(candidate["file_path"], candidate["line"], candidate["end_line"])


def _consumed_keys(trial: Trial) -> set[tuple[str, int, int]]:
    used = {
        _candidate_key(
            r.function_metadata["file_path"],
            r.function_metadata["start_line"],
            r.function_metadata["end_line"],
        )
        for r in trial.rounds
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


class TrialManager:
    def __init__(
        self,
        *,
        max_trials: int = MAX_ACTIVE_TRIALS,
        ttl: timedelta = TRIAL_TTL,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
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

        return trial

    def get_trial(self, trial_id: str) -> Trial:
        now = self._clock()
        with self._registry_lock:
            self._purge_expired_locked(now)
            trial = self._trials.get(trial_id)

        if trial is None:
            raise TrialError(
                status_code=404,
                code="TRIAL_NOT_FOUND",
                message="Trial not found or has expired.",
                retryable=False,
            )
        return trial

    def _acquire_trial(self, trial_id: str) -> Trial:
        trial = self.get_trial(trial_id)

        if not trial.lock.acquire(blocking=False):
            raise TrialError(
                status_code=409,
                code="BUSY",
                message="Trial is currently processing another request.",
                retryable=True,
            )

        now = self._clock()
        if now - trial.touched_at >= self._ttl:
            try:
                with self._registry_lock:
                    self._trials.pop(trial.trial_id, None)
            finally:
                trial.lock.release()
            raise TrialError(
                status_code=404,
                code="TRIAL_NOT_FOUND",
                message="Trial not found or has expired.",
                retryable=False,
            )

        return trial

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

            if trial.stage == TrialStage.FINISHED or len(trial.rounds) >= MAX_ROUNDS:
                raise _failure(409, "WRONG_STAGE",
                               "This trial has already finished all rounds.", False)

            if trial.stage not in {TrialStage.READY, TrialStage.JUDGED}:
                raise _failure(409, "WRONG_STAGE",
                               "Cannot generate a question in the current trial stage.", False)

            consumed = _consumed_keys(trial)
            attempt_slice = [
                c for c in trial.candidates[trial.next_candidate:]
                if _key_of(c) not in consumed
            ][:MAX_CANDIDATE_FUNCTIONS]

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
                generated = generator(
                    attempt_slice[0]["file_path"],
                    attempt_slice[0],
                    fallback_candidates=attempt_slice[1:] or None,
                )
                public_question = self._commit_question(trial, attempt_slice, generated)
                committed = True
                self._log_transition(TrialStage.BUSY, trial.stage,
                                     latency_ms=round((time.monotonic() - started) * 1000))
                return dict(public_question)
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
                if not committed:
                    trial.stage = previous_stage
                    _advance_cursor(trial)
                    self._log_transition(TrialStage.BUSY, previous_stage)
        finally:
            trial.lock.release()

    @staticmethod
    def _log_transition(old: TrialStage, new: TrialStage, **fields) -> None:
        log_event("state_transition", transition=f"{old.value}->{new.value}", **fields)

    def _commit_question(
        self,
        trial: Trial,
        attempt_slice: list[dict[str, Any]],
        generated: dict[str, Any],
    ) -> dict[str, Any]:
        """Validates everything first and only then changes the trial."""
        matched_key = _candidate_key(
            generated["file_path"],
            generated["line_range"]["start"],
            generated["line_range"]["end"],
        )
        keys = [_key_of(c) for c in attempt_slice]
        if matched_key not in keys:
            raise ValueError("Generated question does not match an attempted candidate.")
        selected = attempt_slice[keys.index(matched_key)]

        points = [ExpectedPoint.model_validate(p) for p in generated["expected_points"]]
        if not points:
            raise ValueError("Generated question has no expected points.")

        question_meta = generated["question"]
        round_number = len(trial.rounds) + 1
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
            },
        )

        inconclusive = {tuple(k) for k in generated.get("inconclusive_candidates", [])}
        # Candidates tried before the selected one were rejected, unless unjudged.
        skipped = [k for k in keys[:keys.index(matched_key)] if k not in inconclusive]
        rejected = generated.get("rejected_candidates", [])
        _record_outcomes(trial, [*rejected, *skipped], inconclusive)

        trial.rounds.append(trial_round)
        _advance_cursor(trial)
        trial.stage = TrialStage.AWAITING_ANSWER
        trial.touched_at = self._clock()
        return public_question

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

                trial_finished = len(trial.rounds) >= MAX_ROUNDS
                now = self._clock()
                response_payload = {
                    "question_id": current_round.question_id,
                    "answer_received": True,
                    "evaluation_status": "completed",
                    "round_number": current_round.number,
                    "trial_finished": trial_finished,
                    "evaluation": public_evaluation,
                }

                # Commit only after evaluation and public response construction succeed.
                current_round.result = evaluation_result
                current_round.public_response = copy.deepcopy(response_payload)
                trial.stage = (
                    TrialStage.FINISHED if trial_finished else TrialStage.JUDGED
                )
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
            trial.lock.release()


trial_manager = TrialManager()
