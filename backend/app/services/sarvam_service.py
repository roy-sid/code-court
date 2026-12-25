
import os

from sarvamai import SarvamAI


class SarvamService:
    def __init__(self) -> None:
        api_key = os.getenv("SARVAM_API_KEY")

        if not api_key:
            raise RuntimeError("SARVAM_API_KEY is not configured.")

        self.client = SarvamAI(api_subscription_key=api_key)
        self.model = os.getenv("SARVAM_MODEL", "sarvam-105b")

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
