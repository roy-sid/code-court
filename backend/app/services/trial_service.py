import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any

from app.services.language import LANGUAGE
from app.services.answer_evaluation_service import (
    AnswerEvaluationError,
    EvaluationServiceUnavailableError,
    evaluate_answer,
    to_public_evaluation,
)
from app.services.question_service import (
    MAX_CANDIDATE_FUNCTIONS,
    NoValidQuestionError,
    generate_question,
)
from app.services.repository_service import RepositoryError, validate_github_url

MAX_ACTIVE_TRIALS = 50
MAX_ROUNDS = 3
TRIAL_TTL = timedelta(hours=2)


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


@dataclass
class Trial:
    trial_id: str
    repo: str
    candidates: list[dict[str, Any]]
    next_candidate: int = 0
    rounds: list[TrialRound] = field(default_factory=list)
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
        trial = self._acquire_trial(trial_id)
        try:
            if trial.stage == TrialStage.FINISHED or len(trial.rounds) >= MAX_ROUNDS:
                raise TrialError(
                    status_code=409,
                    code="WRONG_STAGE",
                    message="This trial has already finished all rounds.",
                    retryable=False,
                )

            if trial.stage not in {TrialStage.READY, TrialStage.JUDGED}:
                raise TrialError(
                    status_code=409,
                    code="WRONG_STAGE",
                    message="Cannot generate a question in the current trial stage.",
                    retryable=False,
                )

            used_keys = {
                _candidate_key(
                    r.function_metadata["file_path"],
                    r.function_metadata["start_line"],
                    r.function_metadata["end_line"],
                )
                for r in trial.rounds
            }

            attempt_slice: list[dict[str, Any]] = []
            scan_index = trial.next_candidate
            while (
                scan_index < len(trial.candidates)
                and len(attempt_slice) < MAX_CANDIDATE_FUNCTIONS
            ):
                candidate = trial.candidates[scan_index]
                scan_index += 1
                key = _candidate_key(
                    candidate["file_path"],
                    candidate["line"],
                    candidate["end_line"],
                )
                if key not in used_keys:
                    attempt_slice.append(candidate)

            if not attempt_slice:
                raise TrialError(
                    status_code=503,
                    code="NO_VALID_QUESTION",
                    message="No unused candidate functions remain to generate a question.",
                    retryable=False,
                )

            previous_stage = trial.stage
            trial.stage = TrialStage.BUSY

            primary = attempt_slice[0]
            fallbacks = attempt_slice[1:] or None

            try:
                LANGUAGE.set(trial.language)
                generated = generator(
                    primary["file_path"],
                    primary,
                    fallback_candidates=fallbacks,
                )
            except NoValidQuestionError as exc:
                print("[QUESTION DEBUG]", repr(exc), "CAUSE:", repr(exc.__cause__), flush=True)
                trial.next_candidate = scan_index
                trial.stage = previous_stage
                raise TrialError(
                    status_code=503,
                    code="NO_VALID_QUESTION",
                    message="Could not generate a valid question for this trial.",
                    retryable=True,
                ) from exc
            
            except Exception as exc:
                trial.stage = previous_stage
                raise TrialError(
                    status_code=502,
                    code="SARVAM_UNAVAILABLE",
                    message="Question generation service is currently unavailable.",
                    retryable=True,
                ) from exc

            matched_key = _candidate_key(
                generated["file_path"],
                generated["line_range"]["start"],
                generated["line_range"]["end"],
            )
            selected_candidate = next(
                (
                    candidate
                    for candidate in attempt_slice
                    if _candidate_key(
                        candidate["file_path"],
                        candidate["line"],
                        candidate["end_line"],
                    )
                    == matched_key
                ),
                primary,
            )

            # Advance past every candidate consumed up to and including the selected one.
            selected_index_in_candidates = trial.next_candidate
            for idx in range(trial.next_candidate, scan_index):
                candidate = trial.candidates[idx]
                if (
                    _candidate_key(
                        candidate["file_path"],
                        candidate["line"],
                        candidate["end_line"],
                    )
                    == matched_key
                ):
                    selected_index_in_candidates = idx + 1
                    break
            trial.next_candidate = max(selected_index_in_candidates, trial.next_candidate + 1)

            question_id = uuid.uuid4().hex
            round_number = len(trial.rounds) + 1
            question_meta = generated["question"]

            public_question = {
                "question_id": question_id,
                "number": round_number,
                "question": question_meta["question"],
                "category": question_meta["category"],
                "difficulty": question_meta["difficulty"],
                "file": selected_candidate["file_path"],
                "function": selected_candidate["name"],
                "start_line": selected_candidate["line"],
                "end_line": selected_candidate["end_line"],
                "source": selected_candidate["source"],
            }

            trial_round = TrialRound(
                question_id=question_id,
                number=round_number,
                public_question=public_question,
                private_question=generated,
                function_source=selected_candidate["source"],
                function_metadata={
                    "file_path": selected_candidate["file_path"],
                    "name": selected_candidate["name"],
                    "start_line": selected_candidate["line"],
                    "end_line": selected_candidate["end_line"],
                },
            )

            trial.rounds.append(trial_round)
            trial.stage = TrialStage.AWAITING_ANSWER
            trial.touched_at = self._clock()
            return dict(public_question)
        finally:
            trial.lock.release()

    def submit_answer(
        self,
        trial_id: str,
        question_id: str,
        answer: str,
        *,
        evaluator: Callable[..., dict[str, Any]] = evaluate_answer,
    ) -> dict[str, Any]:
        trial = self._acquire_trial(trial_id)
        try:
            if trial.stage != TrialStage.AWAITING_ANSWER:
                raise TrialError(
                    status_code=409,
                    code="WRONG_STAGE",
                    message="Trial is not awaiting an answer.",
                    retryable=False,
                )

            if not trial.rounds or trial.rounds[-1].question_id != question_id:
                raise TrialError(
                    status_code=409,
                    code="WRONG_STAGE",
                    message="Submitted question_id does not match the current active question.",
                    retryable=False,
                )

            current_round = trial.rounds[-1]
            if current_round.result is not None:
                raise TrialError(
                    status_code=409,
                    code="WRONG_STAGE",
                    message="This question has already been evaluated.",
                    retryable=False,
                )

            cleaned_answer = answer.strip() if isinstance(answer, str) else ""
            if not cleaned_answer:
                raise TrialError(
                    status_code=422,
                    code="INVALID_ANSWER",
                    message="Answer cannot be empty.",
                    retryable=False,
                )

            if current_round.answer is not None and cleaned_answer != current_round.answer:
                raise TrialError(
                    status_code=409,
                    code="WRONG_STAGE",
                    message="An answer has already been submitted for this question.",
                    retryable=False,
                )

            previous_stage = trial.stage
            trial.stage = TrialStage.BUSY
            if current_round.answer is None:
                current_round.answer = cleaned_answer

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
                except AnswerEvaluationError as exc:
                    print("[EVAL DEBUG] AnswerEvaluationError:", repr(exc), flush=True)
                    raise TrialError(
                        status_code=502,
                        code="EVALUATION_FAILED",
                        message="Answer evaluation failed. Please retry.",
                        retryable=True,
                    ) from exc
                except EvaluationServiceUnavailableError as exc:
                    print("[EVAL DEBUG] EvaluationServiceUnavailableError:", repr(exc), "CAUSE:", repr(exc.__cause__), flush=True)
                    raise TrialError(
                        status_code=502,
                        code="SARVAM_UNAVAILABLE",
                        message="Answer evaluation service is currently unavailable.",
                        retryable=True,
                    ) from exc
                except Exception as exc:
                    raise TrialError(
                        status_code=502,
                        code="SARVAM_UNAVAILABLE",
                        message="Answer evaluation service is currently unavailable.",
                        retryable=True,
                    ) from exc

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
                trial.stage = (
                    TrialStage.FINISHED if trial_finished else TrialStage.JUDGED
                )
                trial.touched_at = now
                committed = True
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
        finally:
            trial.lock.release()


trial_manager = TrialManager()
