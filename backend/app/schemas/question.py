from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExpectedPoint(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, pattern=r"^p\d+$")
    text: str = Field(min_length=1)
    # Other wordings that also earn credit, and why the point matters.
    accept: str = ""
    why: str = ""
    lines: list[Annotated[int, Field(ge=1)]] = Field(min_length=1)

    @field_validator("lines")
    @classmethod
    def reject_duplicate_lines(
        cls,
        lines: list[int],
    ) -> list[int]:
        if len(lines) != len(set(lines)):
            raise ValueError(
                "Duplicate supporting line numbers are not allowed."
            )
        return lines


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=10, max_length=500)
    category: Literal["edge_case", "failure", "tradeoff"]
    difficulty: Literal["easy", "medium", "hard"]
    evidence_line: int = Field(ge=1)
    expected_points: list[ExpectedPoint] = Field(min_length=2, max_length=3)

    @field_validator("expected_points")
    @classmethod
    def reject_duplicate_point_ids(
        cls,
        points: list[ExpectedPoint],
    ) -> list[ExpectedPoint]:
        seen_ids: set[str] = set()
        seen_texts: set[str] = set()
        for point in points:
            text = " ".join(point.text.split()).casefold().rstrip(" .!;,")
            if text in seen_texts:
                raise ValueError("Duplicate expected point text.")
            seen_texts.add(text)
        for point in points:
            if point.id in seen_ids:
                raise ValueError(
                    f"Duplicate expected point id: {point.id}"
                )
            seen_ids.add(point.id)
        return points
