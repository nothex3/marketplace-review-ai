"""Schema validation and reject/retry path for LLM output."""

from app.config import Settings
from app.llm.classifier import SchemaValidationError, classify_and_draft, parse_classification
from app.llm.client import StubProvider
from app.schemas import ClassificationResult


def test_parse_valid_classification():
    raw = (
        '{"category":"praise","sentiment":"positive","urgency":"low",'
        '"draft_reply":"Спасибо за отзыв!","language":"ru"}'
    )
    result = parse_classification(raw)
    assert isinstance(result, ClassificationResult)
    assert result.category.value == "praise"


def test_parse_invalid_category_raises():
    raw = (
        '{"category":"unknown","sentiment":"positive","urgency":"low",'
        '"draft_reply":"ok","language":"ru"}'
    )
    try:
        parse_classification(raw)
        assert False, "expected ValidationError"
    except Exception as exc:
        assert "category" in str(exc).lower() or "validation" in type(exc).__name__.lower()


def test_parse_empty_draft_raises():
    raw = (
        '{"category":"other","sentiment":"neutral","urgency":"low",'
        '"draft_reply":"   ","language":"ru"}'
    )
    try:
        parse_classification(raw)
        assert False, "expected validation failure"
    except Exception:
        pass


def test_retry_then_success_with_stub_fail_times():
    provider = StubProvider(fail_times=1)
    settings = Settings(llm_provider="stub", llm_max_retries=2)
    result, attempts, _ = classify_and_draft(
        provider,
        kind="review",
        marketplace="ozon",
        product_id="1",
        text="Нормальный товар",
        rating=3,
        settings=settings,
    )
    assert attempts == 2
    assert result.draft_reply
    assert provider.calls == 2


def test_schema_validation_exhausted_raises():
    provider = StubProvider()
    settings = Settings(llm_provider="stub", llm_max_retries=1)
    try:
        classify_and_draft(
            provider,
            kind="review",
            marketplace="wildberries",
            product_id="1",
            text="FORCE_INVALID_SCHEMA permanently broken",
            rating=1,
            settings=settings,
        )
        assert False, "expected SchemaValidationError"
    except SchemaValidationError as exc:
        assert exc.attempts == 2
        assert exc.last_raw is not None


def test_api_marks_job_failed_on_invalid_schema(client):
    body = {
        "marketplace": "other",
        "product_id": "bad-1",
        "text": "FORCE_INVALID_SCHEMA",
        "rating": 1,
    }
    response = client.post(
        "/v1/reviews",
        json=body,
        headers={"Idempotency-Key": "fail-schema-1"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "failed"
    assert data["error"]
    assert data["llm_attempts"] >= 2
    assert data["draft_reply"] is None
