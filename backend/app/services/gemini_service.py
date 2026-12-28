
"""Gemini adapter for Code Court's structured answer evaluation."""

import os

import httpx
from google import genai
from google.genai import errors, types

from app.services.llm import (
    CALL_TIMEOUT,
    ModelOutputError,
    ProviderConfigError,
    ProviderUnavailableError,
)


def classify_gemini_error(exc: Exception):
    """Translate Gemini SDK and transport errors into shared provider errors."""

    if isinstance(exc, httpx.TimeoutException):
        return ProviderUnavailableError("timeout", transient=True)

    if isinstance(exc, httpx.TransportError):
        return ProviderUnavailableError("network", transient=True)

    if not isinstance(exc, errors.APIError):
        return None

    status = exc.code

    if status in (401, 403):
        return ProviderConfigError("auth", status=status)

    if status == 429:
        return ProviderUnavailableError(
            "rate_limit",
            status=status,
            transient=True,
        )

    if status in (408, 409) or (status is not None and status >= 500):
        return ProviderUnavailableError(
            "server",
            status=status,
            transient=True,
        )

    if status is not None and 400 <= status < 500:
        return ProviderConfigError("request_rejected", status=status)

    return ProviderUnavailableError("unknown", status=status)


class GeminiService:
    """Implements the structured-generation interface used by CallBudget."""

    def __init__(self) -> None:
        api_key = os.getenv("GEMINI_API_KEY")

        if not api_key:
            raise ProviderConfigError("missing_api_key")

        self.model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

        self.client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def generate_structured_response(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        try:
            response = self.client.models.generate_content(
                model=self.model,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.3,
                    max_output_tokens=4000,
                    response_mime_type="application/json",
                    automatic_continuation=False,
                    http_options=types.HttpOptions(
                        timeout=max(1000, int(CALL_TIMEOUT.get() * 1000)),
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                ),
            )

        except (errors.APIError, httpx.TimeoutException, httpx.TransportError) as exc:
            classified = classify_gemini_error(exc)

            if classified is None:
                raise

            raise classified from exc

        if not response.candidates:
            raise ModelOutputError(
                "empty",
                "Gemini returned no completion candidates.",
            )

        candidate = response.candidates[0]
        finish_reason = candidate.finish_reason

        if finish_reason is not None:
            reason = str(finish_reason).upper()

            if "MAX_TOKENS" in reason or "LENGTH" in reason:
                raise ModelOutputError(
                    "truncated",
                    "Gemini response was truncated because the token limit was reached.",
                )

        content = response.text

        if not content or not content.strip():
            raise ModelOutputError(
                "empty",
                "Gemini returned empty structured content.",
            )

        return content
