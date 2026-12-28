"""Provider error types and the shared call budget for one logical operation."""

import logging
import time
from contextvars import ContextVar

from app.core.log import log_event

QUESTION_MAX_CALLS = 6
QUESTION_DEADLINE_SECONDS = 90.0
ANSWER_MAX_CALLS = 3
ANSWER_DEADLINE_SECONDS = 60.0
# Below the answer deadline, so that one timed-out call still leaves room to retry.
PER_CALL_TIMEOUT_SECONDS = 45.0

# Read by SarvamService; a context variable keeps the service interface unchanged.
CALL_TIMEOUT: ContextVar[float] = ContextVar("call_timeout", default=60.0)


class ProviderError(RuntimeError):
    """The provider did not give us model output. Never the candidate's fault."""

    def __init__(self, category: str, *, status: int | None = None,
                 transient: bool = False, retry_after: float | None = None) -> None:
        super().__init__(f"Sarvam request failed ({category}, status={status})")
        self.category = category
        self.status = status
        self.transient = transient
        self.retry_after = retry_after


class ProviderUnavailableError(ProviderError):
    """Timeout, network, rate limit, server error or unknown failure."""


class ProviderConfigError(ProviderError):
    """Missing or rejected key, no credits, or a request the API refuses."""


class ModelOutputError(RuntimeError):
    """The provider answered, but the output is unusable (truncated or empty)."""

    def __init__(self, category: str, message: str) -> None:
        super().__init__(message)
        self.category = category


class BudgetExhaustedError(RuntimeError):
    """The call cap or the overall deadline of an operation was reached."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"Operation budget exhausted ({reason}).")
        self.category = f"budget_{reason}"


class CallBudget:
    """Counts every model call of one request. SDK retries are disabled, so one
    counted call is one HTTP request."""

    def __init__(self, *, max_calls: int, deadline_seconds: float) -> None:
        self.max_calls = max_calls
        self.used = 0
        self._deadline = time.monotonic() + deadline_seconds
        self._transient_retry_used = False

    def call(self, service, *, system_prompt: str, user_prompt: str, stage: str) -> str:
        while True:
            if self.used >= self.max_calls:
                raise BudgetExhaustedError("calls")
            remaining = self._deadline - time.monotonic()
            if remaining < 1:
                raise BudgetExhaustedError("deadline")

            self.used += 1
            timeout_token = CALL_TIMEOUT.set(
                min(PER_CALL_TIMEOUT_SECONDS, remaining)
            )
            started = time.monotonic()
            error: Exception
            try:
                try:
                    response = service.generate_structured_response(
                        system_prompt=system_prompt, user_prompt=user_prompt
                    )
                    self._log(stage, started)
                    return response
                except (ModelOutputError, ProviderError) as exc:
                    error = exc
                except Exception as exc:
                    if "truncated" in str(exc).lower():
                        error = ModelOutputError("truncated", str(exc))
                    else:
                        error = ProviderUnavailableError("unknown")
                    error.__cause__ = exc
            finally:
                CALL_TIMEOUT.reset(timeout_token)

            self._log(stage, started, error)
            if not self._may_retry(error):
                raise error
            self._transient_retry_used = True
            time.sleep(min(error.retry_after or 1.0, 10.0))

    def _may_retry(self, error: Exception) -> bool:
        if not (isinstance(error, ProviderUnavailableError) and error.transient):
            return False
        delay = min(error.retry_after or 1.0, 10.0)
        return (
            not self._transient_retry_used
            and self.used < self.max_calls
            and self._deadline - time.monotonic() - delay >= 1
        )

    def _log(self, stage: str, started: float, error: Exception | None = None) -> None:
        log_event(
            "model_call",
            logging.WARNING if error else logging.INFO,
            model_stage=stage,
            attempt=self.used,
            latency_ms=round((time.monotonic() - started) * 1000),
            error_category=getattr(error, "category", None),
            provider_status=getattr(error, "status", None),
        )
