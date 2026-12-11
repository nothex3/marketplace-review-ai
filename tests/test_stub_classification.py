"""Stub provider classification behaviour via API and unit helpers."""

from app.llm.client import StubProvider


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["provider"] == "stub"


def test_stub_classifies_praise_review(client):
    response = client.post(
        "/v1/reviews",
        json={
            "marketplace": "wildberries",
            "product_id": "sku-p",
            "text": "Супер качество, рекомендую!",
            "rating": 5,
        },
        headers={"Idempotency-Key": "stub-praise"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "completed"
    assert data["category"] == "praise"
    assert data["sentiment"] == "positive"
    assert data["draft_reply"]
    assert data["llm_attempts"] == 1


def test_stub_classifies_complaint_review(client):
    response = client.post(
        "/v1/reviews",
        json={
            "marketplace": "ozon",
            "product_id": "sku-c",
            "text": "Ужасный товар, брак!",
            "rating": 1,
        },
        headers={"Idempotency-Key": "stub-complaint"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "completed"
    assert data["category"] == "complaint"
    assert data["sentiment"] == "negative"
    assert data["urgency"] == "high"


def test_stub_classifies_question(client):
    response = client.post(
        "/v1/questions",
        json={
            "marketplace": "wildberries",
            "product_id": "sku-q",
            "text": "Подскажите размерную сетку?",
        },
        headers={"Idempotency-Key": "stub-question"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["status"] == "completed"
    assert data["kind"] == "question"
    assert data["category"] == "question"
    assert data["draft_reply"]


def test_get_job_after_intake(client):
    created = client.post(
        "/v1/reviews",
        json={
            "marketplace": "other",
            "product_id": "sku-g",
            "text": "Ок",
            "rating": 4,
        },
        headers={"Idempotency-Key": "stub-get"},
    )
    job_id = created.json()["id"]
    fetched = client.get(f"/v1/jobs/{job_id}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == job_id


def test_get_job_not_found(client):
    response = client.get("/v1/jobs/999999")
    assert response.status_code == 404


def test_stub_provider_shipping_heuristic():
    provider = StubProvider()
    raw = provider.chat(
        [
            {"role": "system", "content": "x"},
            {"role": "user", "content": "kind: review\nrating: 3\ntext: доставка опоздала на неделю"},
        ]
    )
    assert "shipping" in raw
