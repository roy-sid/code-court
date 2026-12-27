
import os
import base64

from sarvamai import SarvamAI

from app.services.language import STT, TTS


class SarvamService:
    def __init__(self) -> None:
        api_key = os.getenv("SARVAM_API_KEY")

        if not api_key:
            raise RuntimeError("SARVAM_API_KEY is not configured.")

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
        response = self.client.chat.completions_v2(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.3,
            reasoning_effort="low",
            max_tokens=4000,
            response_format={"type": "json_object"},
        )

        if not response.choices:
            raise RuntimeError("Sarvam returned no completion choices.")

        choice = response.choices[0]
        finish_reason = choice.finish_reason

        if finish_reason == "length":
            raise RuntimeError(
                "Sarvam response was truncated because the token limit was reached."
            )

        content = choice.message.content

        if not content:
            raise RuntimeError(
                f"Sarvam returned empty content. Finish reason: {finish_reason}"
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
