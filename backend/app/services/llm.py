"""Provider error types and the shared call budget for one logical operation."""

import logging
import time
from contextvars import ContextVar
from dataclasses import dataclass

from app.core.log import log_event

QUESTION_MAX_CALLS = 6
QUESTION_DEADLINE_SECONDS = 90.0
ANSWER_MAX_CALLS = 3
ANSWER_DEADLINE_SECONDS = 60.0
# Below the answer deadline, so that one timed-out call still leaves room to retry.
PER_CALL_TIMEOUT_SECONDS = 45.0

# Read by SarvamService; a context variable keeps the service interface unchanged.
CALL_TIMEOUT: ContextVar[float] = ContextVar("call_timeout", default=60.0)


@dataclass(frozen=True)
class ResponseSchema:
    """A strict output shape for one stage, plus the instruction that explains it."""

    name: str
    schema: dict
    note: str


@dataclass(frozen=True)
class CallOptions:
    response_schema: ResponseSchema | None = None
    reasoning_effort: str = "low"


CALL_OPTIONS: ContextVar[CallOptions] = ContextVar("call_options", default=CallOptions())
# The service writes safe response metadata (model, finish reason, token counts).
CALL_INFO: ContextVar[dict | None] = ContextVar("call_info", default=None)

# One refusal can be a bad request of ours or a passing fault, so a schema is only
# given up after it has been refused this many times in a row.
SCHEMA_REFUSAL_LIMIT = 2

# Schema name -> consecutive refusals that plain JSON mode then recovered from.
_schema_refusals: dict[str, int] = {}
_refusals_seen = 0


def schema_refused() -> bool:
    """True if any schema has been refused since the process started."""
    return _refusals_seen > 0


def reset_schema_support() -> None:
    global _refusals_seen
    _refusals_seen = 0
    _schema_refusals.clear()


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


class SchemaRejectedError(ProviderConfigError):
    """The provider refused a request that carried a response schema."""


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
        # Stages whose last reply ran out of tokens. Reasoning shares max_tokens,
        # so their next attempt runs without it instead of repeating the failure.
        self._no_reasoning: set[str] = set()
        # Set when the provider refuses reasoning_effort "none".
        self._none_refused = False
        # Set when a schema is refused: the rest of this operation stays plain,
        # so that a later repair call is not spent on the same refusal.
        self._plain = False

    def call(
        self,
        service,
        *,
        system_prompt: str,
        user_prompt: str,
        stage: str,
        response_schema: ResponseSchema | None = None,
    ) -> str:
        global _refusals_seen
        if response_schema and (
            self._plain
            or _schema_refusals.get(response_schema.name, 0) >= SCHEMA_REFUSAL_LIMIT
        ):
            response_schema = None
        refused_name: str | None = None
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
            options = CallOptions(
                response_schema=response_schema,
                reasoning_effort="none"
                if stage in self._no_reasoning and not self._none_refused
                else "low",
            )
            options_token = CALL_OPTIONS.set(options)
            info: dict = {}
            info_token = CALL_INFO.set(info)
            started = time.monotonic()
            error: Exception
            try:
                try:
                    response = service.generate_structured_response(
                        system_prompt=system_prompt, user_prompt=user_prompt
                    )
                    self._log(stage, started, options, info)
                    if refused_name:
                        _refusals_seen += 1
                        count = _schema_refusals.get(refused_name, 0) + 1
                        _schema_refusals[refused_name] = count
                        log_event(
                            "schema_output_disabled"
                            if count >= SCHEMA_REFUSAL_LIMIT
                            else "schema_output_refused",
                            logging.ERROR, model_stage=stage,
                        )
                    elif options.response_schema:
                        _schema_refusals.pop(options.response_schema.name, None)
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
                CALL_OPTIONS.reset(options_token)
                CALL_INFO.reset(info_token)

            self._log(stage, started, options, info, error)
            if isinstance(error, ModelOutputError) and error.category in ("truncated", "empty"):
                self._no_reasoning.add(stage)
            if (options.reasoning_effort == "none"
                    and isinstance(error, ProviderConfigError)
                    and error.status in (400, 422)):
                # One more counted call, with the normal reasoning setting.
                self._none_refused = True
                continue
            if isinstance(error, SchemaRejectedError):
                # One more counted call, in plain JSON mode.
                refused_name, response_schema = response_schema.name, None
                self._plain = True
                continue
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

    def _log(
        self,
        stage: str,
        started: float,
        options: CallOptions,
        info: dict,
        error: Exception | None = None,
    ) -> None:
        log_event(
            "model_call",
            logging.WARNING if error else logging.INFO,
            model_stage=stage,
            attempt=self.used,
            latency_ms=round((time.monotonic() - started) * 1000),
            error_category=getattr(error, "category", None),
            provider_status=getattr(error, "status", None),
            output_mode="schema" if options.response_schema else "json",
            reasoning_effort=options.reasoning_effort,
            **info,
        )
