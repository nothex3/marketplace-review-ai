"""HTTP endpoints for review/question intake."""

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.llm.client import LLMProvider, get_provider
from app.schemas import HealthResponse, JobResult, QuestionIntake, ReviewIntake
from app import services

router = APIRouter()


def get_llm_provider(settings: Settings = Depends(get_settings)) -> LLMProvider:
    return get_provider(settings)


@router.get("/health", response_model=HealthResponse)
def health(settings: Settings = Depends(get_settings)) -> HealthResponse:
    return HealthResponse(status="ok", provider=settings.llm_provider)


@router.post("/v1/reviews", response_model=JobResult, status_code=201)
def intake_review(
    payload: ReviewIntake,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=128),
    db: Session = Depends(get_db),
    provider: LLMProvider = Depends(get_llm_provider),
    settings: Settings = Depends(get_settings),
) -> JobResult:
    result, created = services.create_review_job(
        db, payload, idempotency_key, provider=provider, settings=settings
    )
    response.status_code = 201 if created else 200
    response.headers["Idempotency-Replayed"] = "false" if created else "true"
    return result


@router.post("/v1/questions", response_model=JobResult, status_code=201)
def intake_question(
    payload: QuestionIntake,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1, max_length=128),
    db: Session = Depends(get_db),
    provider: LLMProvider = Depends(get_llm_provider),
    settings: Settings = Depends(get_settings),
) -> JobResult:
    result, created = services.create_question_job(
        db, payload, idempotency_key, provider=provider, settings=settings
    )
    response.status_code = 201 if created else 200
    response.headers["Idempotency-Replayed"] = "false" if created else "true"
    return result


@router.get("/v1/jobs/{job_id}", response_model=JobResult)
def read_job(job_id: int, db: Session = Depends(get_db)) -> JobResult:
    result = services.get_job(db, job_id)
    if result is None:
        raise HTTPException(status_code=404, detail="job not found")
    return result
