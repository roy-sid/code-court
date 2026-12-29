from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.services.language import Language

# A 29 s spoken answer is a few hundred characters; this leaves ample room to type.
MAX_ANSWER_LENGTH = 4000


class CreateTrialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    repo_url: str = Field(min_length=1, max_length=500)
    language: Language = "hinglish"
    question_count: int = Field(default=3, ge=3, le=50)
    difficulty: Literal["easy", "medium", "hard"] | None = None
    question_type: Literal["implementation", "decisions", "mixed"] = "mixed"
    mode: Literal["standard", "shuffle", "third_degree"] = "standard"
    retrial_of: str | None = Field(default=None, max_length=32)


class CreateTrialResponse(BaseModel):
    trial_id: str
    repo: str
    candidate_count: int
    commit_sha: str | None = None


class TrialQuestionResponse(BaseModel):
    question_id: str
    number: int
    question: str
    category: Literal["edge_case", "failure", "tradeoff"]
    difficulty: Literal["easy", "medium", "hard"]
    file: str
    function: str
    start_line: int
    end_line: int
    source: str
    importance: Literal["critical", "important", "advanced"] = "important"
    total: int = 3


class SubmitAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: str = Field(min_length=1)
    answer: str = Field(max_length=MAX_ANSWER_LENGTH)


class PublicFalseClaim(BaseModel):
    claim: str
    explanation: str
    source_lines: list[int]


class PublicEvaluation(BaseModel):
    score: int = Field(ge=0, le=100)
    verdict: Literal["correct", "partially_correct", "incorrect"]
    strengths: list[str]
    improvements: list[str]
    false_claims: list[PublicFalseClaim]
    overall_feedback: str


class TrialReport(BaseModel):
    scoring_version: int
    score: int
    passed: bool
    mastery: int
    round_scores: list[int]
    study_topics: list[str]
    by_category: dict[str, int] = {}
    by_importance: dict[str, int] = {}
    topics: list[dict[str, str | int]] = []
    strengths: list[str] = []
    weaknesses: list[str] = []


class SubmitAnswerResponse(BaseModel):
    question_id: str
    answer_received: bool
    evaluation_status: Literal["completed"]
    round_number: int
    trial_finished: bool
    evaluation: PublicEvaluation
    report: TrialReport | None = None


class ErrorResponse(BaseModel):
    code: str
    message: str
    retryable: bool
