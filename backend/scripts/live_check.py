"""One real pass through every Sarvam feature. Uses a few paid calls.

Run from backend/:  uv run python -m scripts.live_check
"""

import sys

from dotenv import load_dotenv

from app.services.answer_evaluation_service import evaluate_answer
from app.services.llm import CALL_OPTIONS, CallOptions, schema_refused
from app.services.question_service import generate_question
from app.services.sarvam_service import SarvamService, structured_output_enabled

FUNCTION = {
    "name": "divide", "line": 1, "end_line": 4,
    "source": "def divide(a, b):\n    if b == 0:\n        raise ValueError('zero')\n    return a / b",
}


def step(name, action):
    try:
        result = action()
    except Exception as exc:
        # The category and status only: never the key or the response body.
        detail = getattr(exc, "category", type(exc).__name__)
        print(f"FAIL  {name}: {detail} (status {getattr(exc, 'status', getattr(exc, 'status_code', None))})")
        sys.exit(1)
    print(f"PASS  {name}")
    return result


def main():
    load_dotenv()
    for language in ("english", "hinglish", "hindi"):
        def speech(language=language):
            service = SarvamService()
            audio = service.synthesize_speech("It raises an error when b is zero.", language=language)
            return service.transcribe_audio(
                audio, input_audio_codec=None, language=language,
                filename="check.mp3", content_type="audio/mpeg",
            )
        step(f"text to speech and speech to text ({language})", speech)

    def no_reasoning():
        # Used by the retry that follows a reply which ran out of tokens.
        token = CALL_OPTIONS.set(CallOptions(reasoning_effort="none"))
        try:
            SarvamService().generate_structured_response(
                system_prompt="Reply with JSON only.", user_prompt='Return {"ok": true}.')
        finally:
            CALL_OPTIONS.reset(token)
    step("reasoning can be switched off", no_reasoning)

    question = step("question generation and answer-key review",
                    lambda: generate_question("math.py", FUNCTION))
    result = step("answer evaluation", lambda: evaluate_answer(
        question=question["question"]["question"], file_path="math.py", function_name="divide",
        start_line=1, end_line=4, function_source=FUNCTION["source"],
        expected_points=question["expected_points"],
        candidate_answer="If b is zero it raises ValueError, otherwise it returns a divided by b.",
    ))
    print(f"      score {result['score']}, verdict {result['verdict']}")
    if not structured_output_enabled():
        print("NOTE  response schemas are switched off (SARVAM_STRUCTURED_OUTPUT=off)")
    elif schema_refused():
        print("FAIL  Sarvam refused the response schema; plain JSON mode was used instead")
        sys.exit(1)
    else:
        print("PASS  response schemas accepted")


if __name__ == "__main__":
    main()
