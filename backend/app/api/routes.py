
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.sarvam_service import SarvamService

router = APIRouter()


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class QuestionResponse(BaseModel):
    answer: str


@router.post("/ask", response_model=QuestionResponse)
def ask_sarvam(request: QuestionRequest):
    try:
        service = SarvamService()
        answer = service.generate_response(request.question)
        return QuestionResponse(answer=answer)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    except Exception:
        raise HTTPException(
            status_code=502,
            detail="Sarvam API request failed."
        )
