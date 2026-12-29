"""The real Code Court app with Sarvam and GitHub faked. For local testing only.

Run from backend/:  uv run python ../e2e/fake_server.py
"""

import io
import sys
import time
import wave
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "backend")]
sys.path.append(str(Path(__file__).resolve().parents[1] / "backend" / "tests"))

import uvicorn

from app.api import routes
from app.main import app
from app.services.answer_key_service import ANSWER_KEY_SYSTEM_PROMPT
from app.services.sarvam_service import SarvamService
from test_reliability import FakeModel, repo_files

transcriptions = 0


def generate(self, system_prompt, user_prompt):
    if system_prompt == ANSWER_KEY_SYSTEM_PROMPT:
        return FakeModel.review(user_prompt)
    if "examiner questioning" in system_prompt:
        time.sleep(1.5)
        reply = FakeModel.question(user_prompt)
        if "RETRIAL FOCUS" in user_prompt:  # a retrial must not reuse the wording
            reply = reply.replace("What happens when the value is below the limit?",
                                  "How does this code reject an input under its threshold?")
        return reply
    time.sleep(3)  # long enough to refresh during grading
    return FakeModel.evaluation(user_prompt)


def transcribe(self, audio_bytes, **_):
    global transcriptions
    transcriptions += 1
    if transcriptions == 2:  # one scripted failure
        raise RuntimeError("scripted STT failure")
    return "It raises ValueError for a low value."


def synthesize(self, text, language="english"):
    out = io.BytesIO()
    with wave.open(out, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(8000)
        audio.writeframes(b"\x00\x00" * 4000)
    return out.getvalue()


async def fetch(url):
    return repo_files(6)


SarvamService.__init__ = lambda self: None
SarvamService.generate_structured_response = generate
SarvamService.transcribe_audio = transcribe
SarvamService.synthesize_speech = synthesize
routes.fetch_github_repository = fetch
uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
