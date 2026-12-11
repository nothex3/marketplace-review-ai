"""Business logic: idempotent intake and job processing."""

from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.llm.classifier import SchemaValidationError, classify_and_draft
from app.llm.client import LLMProvider, get_provider
from app.models import Job
from app.schemas import JobResult, QuestionIntake, ReviewIntake


def _to_result(job: Job) -> JobResult:
    return JobResult.model_validate(job)


def find_by_idempotency_key(db: Session, key: str) -> Job | None:
    return db.query(Job).filter(Job.idempotency_key == key).one_or_none()


def process_job(db: Session, job: Job, provider: LLMProvider, settings: Settings) -> Job:
    try:
        result, attempts, _raw = classify_and_draft(
            provider,
            kind=job.kind,
            marketplace=job.marketplace,
            product_id=job.product_id,
            text=job.text,
            rating=job.rating,
            customer_name=job.customer_name,
            settings=settings,
        )
    except SchemaValidationError as exc:
        job.status = "failed"
        job.llm_attempts = exc.attempts
        job.error = str(exc)
        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    job.status = "completed"
    job.llm_attempts = attempts
    job.category = result.category.value
    job.sentiment = result.sentiment.value
    job.urgency = result.urgency.value
    job.draft_reply = result.draft_reply
    job.language = result.language
    job.error = None
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def create_review_job(
    db: Session,
    payload: ReviewIntake,
    idempotency_key: str,
    *,
    provider: LLMProvider | None = None,
    settings: Settings | None = None,
) -> tuple[JobResult, bool]:
    """Create or reuse a review job. Returns (result, created)."""
    existing = find_by_idempotency_key(db, idempotency_key)
    if existing is not None:
        return _to_result(existing), False

    cfg = settings or get_settings()
    llm = provider or get_provider(cfg)
    job = Job(
        idempotency_key=idempotency_key,
        kind="review",
        marketplace=payload.marketplace.value,
        product_id=payload.product_id,
        text=payload.text,
        rating=payload.rating,
        customer_name=payload.customer_name,
        status="pending",
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = find_by_idempotency_key(db, idempotency_key)
        if existing is None:
            raise
        return _to_result(existing), False
    db.refresh(job)
    job = process_job(db, job, llm, cfg)
    return _to_result(job), True


def create_question_job(
    db: Session,
    payload: QuestionIntake,
    idempotency_key: str,
    *,
    provider: LLMProvider | None = None,
    settings: Settings | None = None,
) -> tuple[JobResult, bool]:
    """Create or reuse a question job. Returns (result, created)."""
    existing = find_by_idempotency_key(db, idempotency_key)
    if existing is not None:
        return _to_result(existing), False

    cfg = settings or get_settings()
    llm = provider or get_provider(cfg)
    job = Job(
        idempotency_key=idempotency_key,
        kind="question",
        marketplace=payload.marketplace.value,
        product_id=payload.product_id,
        text=payload.text,
        rating=None,
        customer_name=payload.customer_name,
        status="pending",
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = find_by_idempotency_key(db, idempotency_key)
        if existing is None:
            raise
        return _to_result(existing), False
    db.refresh(job)
    job = process_job(db, job, llm, cfg)
    return _to_result(job), True


def get_job(db: Session, job_id: int) -> JobResult | None:
    job = db.get(Job, job_id)
    if job is None:
        return None
    return _to_result(job)
