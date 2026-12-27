from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.api import voice
from app.main import app
from app.services.language import LANGUAGE, STT, TTS, language_instruction

client = TestClient(app)
WEBM = b"\x1aE\xdf\xa3data"


def post(data=WEBM, mime="audio/webm;codecs=opus"):
    return client.post("/api/v1/voice/transcribe", files={"file": ("a", data, mime)}, data={"language": "hindi"})


@pytest.mark.parametrize("mime,data", [("audio/webm", WEBM), ("audio/ogg", b"OggS1"), ("audio/mp4", b"0000ftyp"), ("audio/wav", b"RIFF1")])
def test_supported_types(mime, data):
    with patch.object(voice, "SarvamService") as service:
        service.return_value.transcribe_audio.return_value = "ok"
        assert post(data, mime).json() == {"transcript": "ok", "language": "hindi"}


@pytest.mark.parametrize("data,mime,status", [(b"", "audio/webm", 422), (b"junk", "audio/webm", 422), (WEBM, "text/plain", 415), (WEBM + b"0" * voice.MAX_AUDIO_BYTES, "audio/webm", 413)])
def test_rejects(data, mime, status):
    assert post(data, mime).status_code == status


def test_failures_and_synthesis():
    with patch.object(voice, "SarvamService", MagicMock(side_effect=RuntimeError("secret"))):
        assert post().json()["code"] == "STT_FAILED"
        assert client.post("/api/v1/voice/synthesize", json={"text": "hi"}).status_code == 502
    with patch.object(voice, "SarvamService") as service:
        service.return_value.synthesize_speech.return_value = b"mp3"
        response = client.post("/api/v1/voice/synthesize", json={"text": "hi"})
        assert (response.content, response.headers["content-type"]) == (b"mp3", "audio/mpeg")
    assert client.post("/api/v1/voice/synthesize", json={"text": "x" * 2501}).status_code == 422


def test_language_config():
    assert set(STT) == set(TTS) == {"hinglish", "english", "hindi"}
    token = LANGUAGE.set("hinglish")
    assert "Hinglish" in language_instruction()
    LANGUAGE.reset(token)
    assert language_instruction() == ""
