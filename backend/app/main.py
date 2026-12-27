
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api.routes import router
from app.api.voice import router as voice_router
from app.services.trial_service import TrialError

from dotenv import load_dotenv

load_dotenv()

app = FastAPI(
    title="Code Court API",
    description="AI-powered technical examination platform.",
    version="0.1.0",
)


@app.exception_handler(TrialError)
def trial_error_handler(_request, exc: TrialError):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "code": exc.code,
            "message": exc.message,
            "retryable": exc.retryable,
        },
    )


app.include_router(router, prefix="/api/v1")
app.include_router(voice_router, prefix="/api/v1")


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "code-court"}
