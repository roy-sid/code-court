from contextvars import ContextVar
from typing import Literal

Language = Literal["hinglish", "english", "hindi"]
LANGUAGE: ContextVar[str] = ContextVar("language", default="english")

_STYLE = {
    "hinglish": "natural spoken Hinglish: Hindi words in Devanagari, technical words in English",
    "hindi": "Hindi in Devanagari script",
}


def language_instruction() -> str:
    style = _STYLE.get(LANGUAGE.get())
    if not style:
        return ""
    return (
        f"\n\nLANGUAGE (overrides any request for English): write the question and all "
        f"user-facing feedback in {style}. Keep identifiers, filenames, API terms, "
        "JSON keys and enum values exactly in English. The candidate may answer in "
        "Hindi, English or a mix; judge technical meaning, not language."
    )

# STT and TTS settings per interaction language.
STT = {"hinglish": ("hi-IN", "codemix"), "english": ("en-IN", "transcribe"), "hindi": ("hi-IN", "transcribe")}
TTS = {
    "hinglish": ("hi-IN", "shubh_enhi_companion"),
    "english": ("en-IN", "girish_en_documentary"),
    "hindi": ("hi-IN", "aditya_hi_conversational"),
}
