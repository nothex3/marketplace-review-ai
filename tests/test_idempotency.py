"""Idempotency key behaviour for intake endpoints."""

REVIEW_BODY = {
    "marketplace": "wildberries",
    "product_id": "sku-100",
    "text": "Отличный товар, всё подошло!",
    "rating": 5,
    "customer_name": "Анна",
}

QUESTION_BODY = {
    "marketplace": "ozon",
    "product_id": "sku-200",
    "text": "Подскажите, когда будет доставка?",
    "customer_name": "Игорь",
}


def test_review_idempotency_returns_same_job(client):
    headers = {"Idempotency-Key": "rev-key-1"}
    first = client.post("/v1/reviews", json=REVIEW_BODY, headers=headers)
    second = client.post("/v1/reviews", json=REVIEW_BODY, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["draft_reply"] == second.json()["draft_reply"]
    assert first.headers.get("Idempotency-Replayed") == "false"
    assert second.headers.get("Idempotency-Replayed") == "true"


def test_question_idempotency_returns_same_job(client):
    headers = {"Idempotency-Key": "q-key-1"}
    first = client.post("/v1/questions", json=QUESTION_BODY, headers=headers)
    second = client.post("/v1/questions", json=QUESTION_BODY, headers=headers)

    assert first.status_code == 201
    assert second.status_code == 200
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["kind"] == "question"


def test_different_keys_create_different_jobs(client):
    a = client.post(
        "/v1/reviews",
        json=REVIEW_BODY,
        headers={"Idempotency-Key": "rev-a"},
    )
    b = client.post(
        "/v1/reviews",
        json=REVIEW_BODY,
        headers={"Idempotency-Key": "rev-b"},
    )
    assert a.status_code == 201
    assert b.status_code == 201
    assert a.json()["id"] != b.json()["id"]


def test_missing_idempotency_key_rejected(client):
    response = client.post("/v1/reviews", json=REVIEW_BODY)
    assert response.status_code == 422
