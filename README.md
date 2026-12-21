# marketplace-review-ai

[![CI](https://github.com/nothex3/marketplace-review-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/nothex3/marketplace-review-ai/actions/workflows/ci.yml)

HTTP service for marketplace seller support. It accepts customer reviews and questions, classifies each message with an LLM, and stores a draft reply for the operator to review. Intake is idempotent. Model output is validated against a Pydantic schema; invalid responses are retried, then the job is marked failed.

The service does not call Wildberries or Ozon APIs. Callers submit text over HTTP.

## Purpose

Seller-support teams receive a stream of reviews and questions. This service turns each message into a structured classification (`category`, `sentiment`, `urgency`, `language`) and a short draft reply. Operators (or a downstream system) read the stored job and decide whether to post the draft.

Supported marketplace labels: `wildberries`, `ozon`, `other`.

## Architecture

```
Caller
  │  POST /v1/reviews | POST /v1/questions
  │  Header: Idempotency-Key
  ▼
FastAPI (app.api.routes)
  │  lookup job by Idempotency-Key
  │  persist new job (status=pending)
  ▼
services.process_job
  │  classify_and_draft → LLM provider
  │  validate ClassificationResult
  │  retry on invalid JSON/schema
  ▼
SQLAlchemy Job row
  │  status=completed + draft fields
  │  or status=failed + error
  ▼
Caller receives JobResult (same payload on replay)
```

| Layer | Module | Role |
|-------|--------|------|
| HTTP | `app/main.py`, `app/api/routes.py` | FastAPI app, `/health`, intake, job fetch |
| Intake | `app/services.py` | Idempotent create-or-replay; runs classification in the request |
| LLM | `app/llm/classifier.py`, `app/llm/client.py` | Prompt, JSON parse, schema retry, stub or OpenAI-compatible HTTP |
| Persistence | `app/db.py`, `app/models.py` | SQLAlchemy `jobs` table, unique `idempotency_key` |
| Schema | `app/schemas.py` | Request bodies, `ClassificationResult`, `JobResult` |

Processing is synchronous: `POST` returns after the LLM call (or after retries are exhausted). A replay of the same `Idempotency-Key` returns the existing job without calling the model again. Concurrent inserts of the same key are handled with a unique constraint and a lookup after `IntegrityError`.

LLM backends:

- `LLM_PROVIDER=openai` — any OpenAI-compatible `/chat/completions` endpoint (OpenAI, Groq, vLLM, or a gateway)
- `LLM_PROVIDER=stub` — deterministic in-process provider used by CI and offline runs; no network and no API key

## Setup

Requires Python 3.12.

```bash
python3 -m pip install -r requirements.txt
cp .env.example .env
export LLM_PROVIDER=stub
export DATABASE_URL=sqlite:///./data/reviews.db
mkdir -p data
uvicorn app.main:app --reload --port 8000
```

Copy [`.env.example`](.env.example) and set variables. Do not commit real API keys; use environment variables or a secret store.

| Mode | `LLM_PROVIDER` | API key | Typical use |
|------|----------------|---------|-------------|
| Stub | `stub` | Not required | CI, pytest, offline |
| OpenAI-compatible | `openai` | `LLM_API_KEY` | OpenAI, Groq, vLLM, gateway |

### Groq (OpenAI-compatible)

```bash
export LLM_PROVIDER=openai
export LLM_BASE_URL=https://api.groq.com/openai/v1
export LLM_API_KEY="$GROQ_API_KEY"
export LLM_MODEL=openai/gpt-oss-20b
uvicorn app.main:app --reload --port 8000
```

Optional live classify+draft check (prints latency JSON only; never logs the key):

```bash
python3 scripts/live_smoke.py
```

Exits `2` when `GROQ_API_KEY` / `LLM_API_KEY` is unset.

### Via [model-access-gateway](https://github.com/nothex3/model-access-gateway)

Start the gateway, then point this service at its `/v1` base:

```bash
export LLM_PROVIDER=openai
export LLM_BASE_URL=http://127.0.0.1:8000/v1
export LLM_API_KEY=test-key
export LLM_MODEL=groq-llama
uvicorn app.main:app --reload --port 8001
```

Use host port `8001` so the gateway can keep `:8000`.

## API

OpenAPI UI: `http://localhost:8000/docs`.

| Method | Path | Notes |
|--------|------|-------|
| `GET` | `/health` | `{"status":"ok","provider":"..."}` |
| `POST` | `/v1/reviews` | Requires `Idempotency-Key`. First success: `201`. Replay: `200` and `Idempotency-Replayed: true` |
| `POST` | `/v1/questions` | Same idempotency rules as reviews |
| `GET` | `/v1/jobs/{id}` | Fetch a stored job; `404` if missing |

Missing `Idempotency-Key` → HTTP `422`.

### Health

```bash
curl -s http://localhost:8000/health
```

### Intake a review

```bash
curl -s -X POST http://localhost:8000/v1/reviews \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: review-1001' \
  -d '{
    "marketplace": "wildberries",
    "product_id": "sku-100",
    "text": "Отличный товар, всё подошло!",
    "rating": 5,
    "customer_name": "Анна"
  }'
```

Replay the same key → HTTP `200` with header `Idempotency-Replayed: true` and the same `id`.

### Intake a question

```bash
curl -s -X POST http://localhost:8000/v1/questions \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: question-2001' \
  -d '{
    "marketplace": "ozon",
    "product_id": "sku-200",
    "text": "Подскажите, когда будет доставка?",
    "customer_name": "Игорь"
  }'
```

### Fetch a job

```bash
curl -s http://localhost:8000/v1/jobs/1
```

### LLM output schema

```json
{
  "category": "praise|complaint|question|shipping|quality|other",
  "sentiment": "positive|neutral|negative",
  "urgency": "low|medium|high",
  "draft_reply": "string",
  "language": "ru|en"
}
```

On invalid JSON or schema the service retries up to `LLM_MAX_RETRIES` extra attempts (default `2`, so 3 total). If the output is still invalid, the job status is `failed` and `error` is stored.

With `LLM_PROVIDER=stub`, include `FORCE_INVALID_SCHEMA` in the intake text to force persistent invalid model output. Tests use this path for the retry/fail behaviour.

## Tests

```bash
python3 -m pytest -v
```

CI runs the same suite on push and pull requests to `main` (Python 3.12, stub provider, in-memory SQLite).

### Measured results — stub (offline)

Command: `python3 -m pytest -q` with the stub provider and in-memory SQLite.

| Metric | Value |
|--------|-------|
| Tests collected | 18 |
| Passed | **18** |
| Failed | 0 |
| Duration | **0.17s** |
| Python | 3.12.3 |

Coverage: idempotency replay, missing key → 422, schema parse/reject, retry-then-success, exhausted retries → failed job, stub praise/complaint/question classification, prompt tone guards, job GET.

### Measured results — live Groq classify+draft

Command: `python3 scripts/live_smoke.py` against Groq `openai/gpt-oss-20b` via `https://api.groq.com/openai/v1`. Schema validation and retry path unchanged.

| Metric | Value |
|--------|-------|
| Cases | 3 (praise review, quality complaint, delivery question) |
| Passed | **3** / 3 |
| Failed | 0 |
| Latency mean / p50 / max | **524.86 / 501.61 / 622.3 ms** |
| LLM model | `openai/gpt-oss-20b` |
| Attempts per case | 1 |

Do not commit API keys. Live latency figures above are from that measured run.

## Deploy

Docker Compose runs the API with Postgres 16.

Default stack (stub LLM): API on `:8000`, Postgres on `:5432`.

```bash
docker compose up --build -d
curl -s http://localhost:8000/health
```

Live provider via host environment (Groq, OpenAI, or any OpenAI-compatible base):

```bash
export LLM_PROVIDER=openai
export LLM_BASE_URL=https://api.groq.com/openai/v1
export LLM_API_KEY="$GROQ_API_KEY"
export LLM_MODEL=openai/gpt-oss-20b
docker compose up --build -d
```

### Compose profile: LLM via gateway

The `gateway` profile points the API at a host-side OpenAI-compatible gateway (for example [model-access-gateway](https://github.com/nothex3/model-access-gateway) on port `8000`) and publishes this service on host port `8001`.

```bash
# Gateway must already be listening on the host (:8000).
export LLM_API_KEY=test-key
export LLM_MODEL=groq-llama
docker compose --profile gateway up --build -d api-gateway db
curl -s http://localhost:8001/health
```

The image is `Dockerfile` (Python 3.12, uvicorn on `0.0.0.0:8000`). SQLite files, when used, live under `./data` (mounted into the container).

## Project layout

```
app/
  main.py           # FastAPI app
  config.py         # env settings
  db.py / models.py # SQLAlchemy
  schemas.py        # request/response + ClassificationResult
  services.py       # idempotent intake + processing
  api/routes.py     # HTTP endpoints
  llm/
    client.py       # stub + OpenAI-compatible providers
    classifier.py   # prompt, validate, retry
scripts/
  live_smoke.py     # optional Groq/OpenAI-compatible live check
tests/
.github/workflows/ci.yml
docker-compose.yml
Dockerfile
.env.example
```

## Configuration

| Variable | Default | Meaning |
|----------|---------|---------|
| `DATABASE_URL` | `sqlite:///./data/reviews.db` | SQLAlchemy URL |
| `LLM_PROVIDER` | `stub` | `stub` or `openai` |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible base |
| `LLM_API_KEY` | empty | Bearer token for the live provider |
| `LLM_MODEL` | `gpt-4o-mini` | Model id |
| `LLM_MAX_RETRIES` | `2` | Extra attempts after the first invalid schema |
| `LLM_TIMEOUT_SECONDS` | `30` | HTTP timeout for the live provider |

## License

MIT
