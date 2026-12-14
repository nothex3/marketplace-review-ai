# marketplace-review-ai

[![CI](https://github.com/nothex3/marketplace-review-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/nothex3/marketplace-review-ai/actions/workflows/ci.yml)

FastAPI service that accepts marketplace customer reviews and questions, classifies them with an LLM, and drafts reply text. Processing is idempotent; model output is validated against a Pydantic schema with reject/retry.

Portfolio project for marketplace seller support: review/question intake, classification, and reply drafting.

## Features

- `POST /v1/reviews` and `POST /v1/questions` with required `Idempotency-Key` header
- Classification + draft reply via OpenAI-compatible client (`LLM_PROVIDER=openai`) or deterministic stub (`LLM_PROVIDER=stub`)
- Strict `ClassificationResult` schema (`category`, `sentiment`, `urgency`, `draft_reply`, `language`); invalid output is retried, then the job is marked `failed`
- Persistence of jobs/results in SQLite (local) or Postgres (Docker Compose)
- pytest coverage for idempotency, schema validation, and stub classification
- GitHub Actions CI on push/PR to `main`

## Quick start (local, stub)

```bash
python3 -m pip install -r requirements.txt
cp .env.example .env
export LLM_PROVIDER=stub
export DATABASE_URL=sqlite:///./data/reviews.db
mkdir -p data
uvicorn app.main:app --reload --port 8000
```

## LLM providers: stub vs live

Copy [`.env.example`](.env.example) and set variables. Never commit real API keys — use environment variables or your secret store.

| Mode | `LLM_PROVIDER` | Needs key? | Use when |
|------|----------------|------------|----------|
| Stub | `stub` | No | Local demos, pytest, offline |
| OpenAI-compatible | `openai` | Yes (`LLM_API_KEY`) | OpenAI, Groq, vLLM, gateway |

### Direct Groq (OpenAI-compatible)

```bash
export LLM_PROVIDER=openai
export LLM_BASE_URL=https://api.groq.com/openai/v1
export LLM_API_KEY="$GROQ_API_KEY"
export LLM_MODEL=openai/gpt-oss-20b
uvicorn app.main:app --reload --port 8000
```

Optional classify+draft smoke (prints latency JSON only — never logs the key):

```bash
python3 scripts/live_smoke.py
```

Skips with exit code `2` when `GROQ_API_KEY` / `LLM_API_KEY` is unset.

### Via [model-access-gateway](https://github.com/nothex3/model-access-gateway)

Start the gateway locally, then point this service at its `/v1` base:

```bash
export LLM_PROVIDER=openai
export LLM_BASE_URL=http://127.0.0.1:8000/v1
export LLM_API_KEY=test-key
export LLM_MODEL=groq-llama
uvicorn app.main:app --reload --port 8001
```

Use a different host port (e.g. `8001`) so the gateway can keep `:8000`.

## Docker Compose (Postgres)

Default stack (stub LLM): API on `:8000`, Postgres 16 on `:5432`.

```bash
docker compose up --build -d
curl -s http://localhost:8000/health
```

Live provider via host env (Groq / OpenAI / any OpenAI-compatible base):

```bash
export LLM_PROVIDER=openai
export LLM_BASE_URL=https://api.groq.com/openai/v1
export LLM_API_KEY="$GROQ_API_KEY"
export LLM_MODEL=openai/gpt-oss-20b
docker compose up --build -d
```

### Compose profile: LLM via gateway

Wire the API to a host-side OpenAI-compatible gateway (for example [model-access-gateway](https://github.com/nothex3/model-access-gateway) on port `8000`). The `gateway` profile publishes this service on host port `8001` so the gateway can keep `:8000`.

```bash
# Gateway must already be listening on the host (:8000).
export LLM_API_KEY=test-key
export LLM_MODEL=groq-llama
docker compose --profile gateway up --build -d api-gateway db
curl -s http://localhost:8001/health
```

## API examples

### Health

```bash
curl -s http://localhost:8000/health
```

### Intake a review

```bash
curl -s -X POST http://localhost:8000/v1/reviews \
  -H 'Content-Type: application/json' \
  -H 'Idempotency-Key: demo-review-1' \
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
  -H 'Idempotency-Key: demo-question-1' \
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

## LLM output schema

```json
{
  "category": "praise|complaint|question|shipping|quality|other",
  "sentiment": "positive|neutral|negative",
  "urgency": "low|medium|high",
  "draft_reply": "string",
  "language": "ru|en"
}
```

On invalid JSON/schema the service retries up to `LLM_MAX_RETRIES` (default `2` extra attempts, so 3 total). If still invalid, the job status becomes `failed` and `error` is stored.

Stub control: include `FORCE_INVALID_SCHEMA` in the intake text to force persistent invalid model output (useful for tests).

## Tests

```bash
python3 -m pytest -v
```

### Measured results — stub (offline)

Command: `python3 -m pytest -q` with **stub** provider + in-memory SQLite.

| Metric | Value |
|--------|-------|
| Tests collected | 18 |
| Passed | **18** |
| Failed | 0 |
| Duration | **0.17s** |
| Python | 3.12.3 |

Coverage areas: idempotency replay, missing key → 422, schema parse/reject, retry-then-success, exhausted retries → failed job, stub praise/complaint/question classification, prompt tone guards, job GET.

### Measured results — live (Groq classify+draft smoke)

Command: `python3 scripts/live_smoke.py` with Groq `openai/gpt-oss-20b` via `https://api.groq.com/openai/v1`. Schema validation + retry path unchanged.

| Metric | Value |
|--------|-------|
| Cases | 3 (praise review, quality complaint, delivery question) |
| Passed | **3** / 3 |
| Failed | 0 |
| Latency mean / p50 / max | **524.86 / 501.61 / 622.3 ms** |
| LLM model | `openai/gpt-oss-20b` |
| Attempts per case | 1 |

Only publish live metrics after a successful measured run. Never invent latency or success rates; never commit API keys.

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
  live_smoke.py     # optional Groq/OpenAI-compatible smoke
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
| `LLM_API_KEY` | empty | Bearer token for real provider |
| `LLM_MODEL` | `gpt-4o-mini` | Model id |
| `LLM_MAX_RETRIES` | `2` | Extra attempts after first invalid schema |
| `LLM_TIMEOUT_SECONDS` | `30` | HTTP timeout for live provider |

## License

MIT
