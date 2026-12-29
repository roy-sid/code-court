import uuid
from app.services.function_selector import assign_importance
from fastapi import Depends
from app.api.auth import current_user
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
from app.services.code_context import attach_context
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
async def create_trial(request: CreateTrialRequest, user: str | None = Depends(current_user)):
    repo = trial_manager.validate_repo_and_check_capacity(request.repo_url)
    store, job_id = trial_manager.store, uuid.uuid4().hex
    try:
        return await _build_trial(request, user, repo, store, job_id)
    except BaseException as exc:  # includes a cancelled request
        if store:
            store.set_job(job_id, stage="failed",
                          error=str(getattr(exc, "message", type(exc).__name__))[:300])
        raise


async def _build_trial(request, user, repo, store, job_id):
    try:
        if store:
            store.set_job(job_id, user_id=user, repo=request.repo_url[:300], stage="analysing")
        files = await fetch_github_repository(request.repo_url)
    except RepositoryError as exc:
        if store:
            store.set_job(job_id, stage="failed", error=str(exc)[:300])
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

    candidates = await run_in_threadpool(select_candidate_functions, analysis, 200)
    if not candidates:
        raise TrialError(
            status_code=422,
            code="NO_PYTHON",
            message="No eligible Python functions were found in the repository.",
            retryable=False,
        )

    candidates = await run_in_threadpool(attach_context, candidates, files)
    candidates = assign_importance(candidates, files)
    trial = trial_manager.create_trial(repo, candidates)
    trial.language = request.language
    trial.commit_sha = getattr(files, "commit_sha", None)
    trial_manager.configure(
        trial, count=request.question_count, difficulty=request.difficulty,
        question_type=request.question_type, mode=request.mode)
    if store:
        trial.job_id = job_id
        store.set_job(job_id, trial_id=trial.trial_id, stage="generating")
    trial_manager.set_owner(trial, user)
    if request.retrial_of:
        trial_manager.link_retrial(trial, request.retrial_of)
    return CreateTrialResponse(
        trial_id=trial.trial_id,
        repo=trial.repo,
        candidate_count=sum(not c.get("pass") for c in trial.candidates),
        commit_sha=trial.commit_sha,
    )


@router.post(
    "/trials/{trial_id}/question",
    response_model=TrialQuestionResponse,
)
def generate_trial_question(trial_id: str, user: str | None = Depends(current_user)):
    trial_manager.check_owner(trial_id, user)
    return trial_manager.generate_next_question(
        trial_id,
        generator=generate_question,
    )


@router.post(
    "/trials/{trial_id}/answer",
    response_model=SubmitAnswerResponse,
)
def submit_trial_answer(
    trial_id: str, request: SubmitAnswerRequest, user: str | None = Depends(current_user)
):
    trial_manager.check_owner(trial_id, user)
    return trial_manager.submit_answer(
        trial_id,
        question_id=request.question_id,
        answer=request.answer,
        evaluator=evaluate_answer,
    )


@router.post("/trials/{trial_id}/prepare")
def prepare_trial(trial_id: str, user: str | None = Depends(current_user)):
    trial_manager.check_owner(trial_id, user)
    return trial_manager.prepare(trial_id, generator=generate_question)


@router.get("/trials/{trial_id}")
def get_trial_state(trial_id: str, user: str | None = Depends(current_user)):
    trial_manager.check_owner(trial_id, user)
    return trial_manager.snapshot(trial_id)


@router.post("/trials/{trial_id}/cancel")
def cancel_trial(trial_id: str, user: str | None = Depends(current_user)):
    trial_manager.check_owner(trial_id, user)
    trial_manager.cancel(trial_id)
    return {"ok": True}
