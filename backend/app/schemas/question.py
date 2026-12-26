from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=10, max_length=500)
    category: Literal["edge_case", "failure", "tradeoff"]
    difficulty: Literal["easy", "medium", "hard"]
    evidence_line: int = Field(ge=1)
    expected_points: list[str] = Field(min_length=2, max_length=3)