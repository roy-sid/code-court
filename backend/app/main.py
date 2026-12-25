
from fastapi import FastAPI

from app.api.routes import router

from dotenv import load_dotenv

load_dotenv()

app = FastAPI(
    title="Code Court API",
    description="AI-powered technical examination platform.",
    version="0.1.0",
)

app.include_router(router, prefix="/api/v1")


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "code-court"}
