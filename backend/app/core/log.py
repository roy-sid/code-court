"""Structured (JSON) logging. Only identifiers, categories and timings are logged.

Never pass answers, prompts, rubrics, model output, exception messages or keys.
"""

import json
import logging
from contextvars import ContextVar

logger = logging.getLogger("codecourt")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)

_CONTEXT: ContextVar[dict] = ContextVar("log_context", default={})


def bind(**fields) -> None:
    """Attach fields to every later log line of the current request."""
    _CONTEXT.set({**_CONTEXT.get(), **fields})


def reset_context(**fields) -> None:
    _CONTEXT.set(dict(fields))


def log_event(event: str, level: int = logging.INFO, **fields) -> None:
    logger.log(level, json.dumps({"event": event, **_CONTEXT.get(), **fields}, default=str))
