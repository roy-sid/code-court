import httpx
from fastapi import APIRouter, status
from fastapi.concurrency import run_in_threadpool

from app.core.log import log_event
from app.schemas.trial import (
    CreateTrialRequest,
    CreateTrialResponse,
    SubmitAnswerRequest,
    SubmitAnswerResponse,
    TrialQuestionResponse,
)
from app.services.analysis_service import AnalysisError, analyse_repository
from app.services.answer_evaluation_service import evaluate_answer
from app.services.function_selector import select_candidate_functions
from app.services.question_service import generate_question
from app.services.repository_service import (
    GitHubError,
    RepositoryError,
    fetch_github_repository,
)
from app.services.trial_service import TrialError, trial_manager

router = APIRouter()


@router.post(
    "/trials",
    response_model=CreateTrialResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_trial(request: CreateTrialRequest):
    repo = trial_manager.validate_repo_and_check_capacity(request.repo_url)

    try:
        files = await fetch_github_repository(request.repo_url)
    except RepositoryError as exc:
        if "no eligible python" in str(exc).lower():
            raise TrialError(
                status_code=422,
                code="NO_PYTHON",
                message="No eligible Python source files were found in the repository.",
                retryable=False,
            ) from exc
        raise TrialError(
            status_code=400,
            code="BAD_REPO",
            message="Repository could not be loaded. Ensure it is a valid public GitHub repository.",
            retryable=False,
        ) from exc
    except GitHubError as exc:
        log_event("github_error", error_category=exc.code, provider_status=exc.status_code)
        raise TrialError(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            retryable=exc.retryable,
        ) from exc
    except httpx.HTTPError as exc:
        log_event("github_error", error_category=type(exc).__name__)
        raise TrialError(
            status_code=502,
            code="GITHUB_UNAVAILABLE",
            message="Could not reach GitHub. Check the connection and try again.",
            retryable=True,
        ) from exc

    try:
        analysis = await run_in_threadpool(analyse_repository, files)
    except AnalysisError as exc:
        raise TrialError(
            status_code=422,
            code="NO_PYTHON",
            message="No eligible Python source files could be analysed.",
            retryable=False,
        ) from exc

    if analysis.get("files_analysed", 0) == 0:
        raise TrialError(
            status_code=422,
            code="NO_PYTHON",
            message="No eligible Python source files could be analysed.",
            retryable=False,
        )

    candidates = await run_in_threadpool(select_candidate_functions, analysis, 10)
    if not candidates:
        raise TrialError(
            status_code=422,
            code="NO_PYTHON",
            message="No eligible Python functions were found in the repository.",
            retryable=False,
        )

    trial = trial_manager.create_trial(repo, candidates)
    trial.language = request.language
    return CreateTrialResponse(
        trial_id=trial.trial_id,
        repo=trial.repo,
        candidate_count=len(trial.candidates),
    )


@router.post(
    "/trials/{trial_id}/question",
    response_model=TrialQuestionResponse,
)
def generate_trial_question(trial_id: str):
    return trial_manager.generate_next_question(
        trial_id,
        generator=generate_question,
    )


@router.post(
    "/trials/{trial_id}/answer",
    response_model=SubmitAnswerResponse,
)
def submit_trial_answer(trial_id: str, request: SubmitAnswerRequest):
    return trial_manager.submit_answer(
        trial_id,
        question_id=request.question_id,
        answer=request.answer,
        evaluator=evaluate_answer,
    )
