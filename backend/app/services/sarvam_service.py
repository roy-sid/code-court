
import os

from sarvamai import SarvamAI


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