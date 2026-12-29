
import os
import base64

import httpx
from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError

from app.services.language import STT, TTS
from app.services.llm import (
    CALL_INFO,
    CALL_OPTIONS,
    CALL_TIMEOUT,
    ModelOutputError,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailableError,
    SchemaRejectedError,
)


def structured_output_enabled() -> bool:
    return os.getenv("SARVAM_STRUCTURED_OUTPUT", "on").strip().lower() != "off"


def classify_provider_error(exc: Exception) -> ProviderError | None:
    """Turns SDK and transport exceptions into our types. None if unrecognised."""
    if isinstance(exc, httpx.TimeoutException):
        return ProviderUnavailableError("timeout", transient=True)
    if isinstance(exc, httpx.TransportError):
        return ProviderUnavailableError("network", transient=True)
    if not isinstance(exc, ApiError):
        return None

    status = exc.status_code
    body = str(exc.body).lower()
    if status == 402 or "insufficient_quota" in body:
        return ProviderConfigError("credits", status=status)
    if status in (401, 403):
        return ProviderConfigError("auth", status=status)
    if status == 429:
        headers = {k.lower(): v for k, v in (exc.headers or {}).items()}
        try:
            retry_after = float(headers.get("retry-after", 2))
        except ValueError:
            retry_after = 2.0
        return ProviderUnavailableError("rate_limit", status=status, transient=True,
                                        retry_after=retry_after)
    if status in (408, 409) or (status is not None and status >= 500):
        return ProviderUnavailableError("server", status=status, transient=True)
    if status is not None and 400 <= status < 500:
        return ProviderConfigError("request_rejected", status=status)
    return ProviderUnavailableError("unknown", status=status)


class SarvamService:
    def __init__(self) -> None:
        api_key = os.getenv("SARVAM_API_KEY")

        if not api_key:
            raise ProviderConfigError("missing_api_key")

        self.client = SarvamAI(
            api_subscription_key=api_key,
            timeout=60.0,
        )

        self.model = os.getenv("SARVAM_MODEL", "sarvam-105b")

        # Speech-to-text configuration
        self.stt_model = "saaras:v4"
        self.stt_language = "en-IN"

        # Text-to-speech configuration
        self.tts_model = "bulbul:v4-flash"
        self.tts_speaker = "girish_en_documentary"
        self.tts_pitch = -0.35
        self.tts_pace = 0.90

    def generate_response(self, prompt: str) -> str:
        response = self.client.chat.completions_v2(
            model=self.model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are Code Court, an AI technical examiner. "
                        "Answer clearly and concisely."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=500,
        )

        return response.choices[0].message.content

    def generate_structured_response(
        self,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        options = CALL_OPTIONS.get()
        schema = options.response_schema if structured_output_enabled() else None
        response_format: dict = {"type": "json_object"}
        if schema is not None:
            response_format = {
                "type": "json_schema",
                "json_schema": {"name": schema.name, "strict": True, "schema": schema.schema},
            }
            system_prompt = f"{system_prompt}\n\n{schema.note}"

        try:
            response = self.client.chat.completions_v2(
                model=self.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.3,
                reasoning_effort=options.reasoning_effort,
                max_tokens=4000,
                response_format=response_format,
                # No hidden SDK retries: CallBudget is the only retry policy.
                request_options={
                    "max_retries": 0,
                    "timeout_in_seconds": max(1, int(CALL_TIMEOUT.get())),
                },
            )
        except Exception as exc:
            classified = classify_provider_error(exc)
            if classified is None:
                raise
            if schema is not None and classified.status in (400, 422) \
                    and classified.category == "request_rejected":
                raise SchemaRejectedError("schema_rejected", status=classified.status) from exc
            raise classified from exc

        if not response.choices:
            raise ModelOutputError("empty", "Sarvam returned no completion choices.")

        choice = response.choices[0]
        finish_reason = choice.finish_reason
        info = CALL_INFO.get()
        if info is not None:
            usage = getattr(response, "usage", None)
            info.update(
                model=self.model,
                finish_reason=finish_reason,
                completion_tokens=getattr(usage, "completion_tokens", None),
            )

        if finish_reason == "length":
            raise ModelOutputError(
                "truncated",
                "Sarvam response was truncated because the token limit was reached.",
            )

        content = choice.message.content

        if not content:
            raise ModelOutputError(
                "empty", f"Sarvam returned empty content. Finish reason: {finish_reason}"
            )

        return content

    def transcribe_audio(
        self,
        audio_bytes: bytes,
        input_audio_codec: str | None = "ogg",
        language: str = "english",
        filename: str | None = None,
        content_type: str | None = None,
    ) -> str:
        if not audio_bytes:
            raise ValueError("Audio input cannot be empty.")

        response = self.client.speech_to_text.transcribe(
            file=(filename, audio_bytes, content_type) if filename else audio_bytes,
            model=self.stt_model,
            mode=STT[language][1],
            language_code=STT[language][0],
            **({"input_audio_codec": input_audio_codec} if input_audio_codec else {}),
        )

        transcript = response.transcript.strip()

        if not transcript:
            raise RuntimeError("Saaras returned an empty transcript.")

        return transcript

    def synthesize_speech(self, text: str, language: str = "english") -> bytes:
        if not text or not text.strip():
            raise ValueError("Text input cannot be empty.")

        response = self.client.text_to_speech.convert(
            text=text,
            language_code=TTS[language][0],
            speaker=TTS[language][1],
            model=self.tts_model,
            pitch=self.tts_pitch if language == "english" else 0.0,
            pace=self.tts_pace,
            output_audio_codec="mp3",
        )

        if not response.audios:
            raise RuntimeError("Bulbul returned no audio.")

        return base64.b64decode(response.audios[0])
