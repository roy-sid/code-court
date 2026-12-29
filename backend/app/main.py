
import logging
import uuid

from dotenv import load_dotenv

load_dotenv()

from fastapi import Depends, FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.auth import current_user, router as auth_router
from app.api.cases import router as cases_router
from app.api.routes import router
from app.api.voice import router as voice_router
from app.core.log import log_event, reset_context
from app.schemas.trial import MAX_ANSWER_LENGTH
from app.services.trial_service import TrialError



app = FastAPI(
    title="Code Court API",
    description="AI-powered technical examination platform.",
    version="0.1.0",
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = uuid.uuid4().hex[:12]
    reset_context(request_id=request_id)
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    if any(e["type"] == "string_too_long" and e["loc"][-1] == "answer" for e in exc.errors()):
        return JSONResponse(
            status_code=422,
            content={
                "code": "ANSWER_TOO_LONG",
                "message": f"Keep the answer under {MAX_ANSWER_LENGTH} characters.",
                "retryable": False,
            },
        )
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(TrialError)
def trial_error_handler(request: Request, exc: TrialError):
    log_event("request_failed", logging.WARNING, path=request.url.path,
              status=exc.status_code, error_category=exc.code)
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": exc.code,
            "message": exc.message,
            "retryable": exc.retryable,
        },
    )


app.include_router(router, prefix="/api/v1")
app.include_router(voice_router, prefix="/api/v1", dependencies=[Depends(current_user)])
app.include_router(auth_router, prefix="/api/v1")
app.include_router(cases_router, prefix="/api/v1")


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "code-court"}
