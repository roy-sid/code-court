"""Live GitHub, Bulbul and Saaras checks. Usage: uv run python scripts/verify_live.py [repo_url]

Voice checks call Sarvam (costs credits) and are skipped without SARVAM_API_KEY.
"""
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.repository_service import fetch_github_repository  # noqa: E402
from app.services.sarvam_service import SarvamService  # noqa: E402


def check(name, action):
    try:
        print(f"PASS {name}: {action()}")
        return True
    except Exception as exc:  # report the type only: messages may carry secrets
        print(f"FAIL {name}: {type(exc).__name__}")
        return False


def github(url):
    files = asyncio.run(fetch_github_repository(url))
    return f"{len(files)} files, commit {getattr(files, 'commit_sha', None)}"


def main() -> int:
    url = sys.argv[1] if len(sys.argv) > 1 else "https://github.com/roy-sid/code-court"
    results = [check("GitHub", lambda: github(url))]
    if not os.getenv("SARVAM_API_KEY"):
        print("SKIP Bulbul and Saaras: SARVAM_API_KEY is not set")
    else:
        audio = {}

        def speak():
            audio["data"] = SarvamService().synthesize_speech("The function raises an error.", "english")
            return f"{len(audio['data'])} bytes"

        results.append(check("Bulbul", speak))
        if audio:
            results.append(check("Saaras", lambda: SarvamService().transcribe_audio(
                audio["data"], input_audio_codec=None, language="english",
                filename="verify.wav", content_type="audio/wav")))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
