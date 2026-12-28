import logging

from fastapi import APIRouter, File, Form, Response, UploadFile
from pydantic import BaseModel, Field

from app.core.log import log_event
from app.services.language import Language
from app.services.sarvam_service import SarvamService
from app.services.trial_service import TrialError

router = APIRouter(prefix="/voice")
MAX_AUDIO_BYTES = 2 * 1024 * 1024
# content type -> (extension, check on the first bytes)
AUDIO = {
    "audio/webm": ("webm", lambda b: b[:4] == b"\x1aE\xdf\xa3"),
    "audio/ogg": ("ogg", lambda b: b[:4] == b"OggS"),
    "audio/mp4": ("mp4", lambda b: b[4:8] == b"ftyp"),
    "audio/wav": ("wav", lambda b: b[:4] == b"RIFF"),
}


def fail(status: int, code: str, message: str, retryable: bool = False):
    return TrialError(status_code=status, code=code, message=message, retryable=retryable)


@router.post("/transcribe")
def transcribe(file: UploadFile = File(...), language: Language = Form("hinglish")):
    mime = (file.content_type or "").split(";")[0].strip().lower()
    if mime not in AUDIO:
        raise fail(415, "BAD_AUDIO", "This audio format is not supported.")
    data = file.file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise fail(413, "AUDIO_TOO_LARGE", "The recording is too large.")
    ext, looks_right = AUDIO[mime]
    if not data or not looks_right(data):
        raise fail(422, "BAD_AUDIO", "The recording is empty or malformed.")
    try:
        text = SarvamService().transcribe_audio(
            data, input_audio_codec=None, language=language, filename=f"answer.{ext}", content_type=mime
        )
    except Exception as exc:
        log_event("stt_failed", logging.WARNING, error_category=type(exc).__name__,
                  provider_status=getattr(exc, "status_code", None))
        raise fail(502, "STT_FAILED", "Transcription failed. Record again or type your answer.", True) from exc
    return {"transcript": text, "language": language}


class SynthesizeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    language: Language = "hinglish"


@router.post("/synthesize")
def synthesize(request: SynthesizeRequest):
    if not request.text.strip():
        raise fail(422, "BAD_TEXT", "There is nothing to speak.")
    try:
        audio = SarvamService().synthesize_speech(request.text, language=request.language)
    except Exception as exc:
        log_event("tts_failed", logging.WARNING, error_category=type(exc).__name__,
                  provider_status=getattr(exc, "status_code", None))
        raise fail(502, "TTS_FAILED", "Audio is unavailable right now.", True) from exc
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
