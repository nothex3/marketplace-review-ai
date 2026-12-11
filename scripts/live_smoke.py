#!/usr/bin/env python3
"""Live classify+draft smoke against an OpenAI-compatible endpoint (e.g. Groq).

Requires GROQ_API_KEY (or LLM_API_KEY). Never prints secrets.
Exit 0 on success, 2 if skipped (no key), 1 on failure.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
import time
from pathlib import Path

# Allow running from repo root without installing the package.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings
from app.llm.classifier import classify_and_draft
from app.llm.client import OpenAICompatibleProvider

CASES = [
    {
        "kind": "review",
        "marketplace": "wildberries",
        "product_id": "sku-live-1",
        "text": "Отличный товар, всё подошло по размеру, спасибо!",
        "rating": 5,
        "customer_name": "Анна",
        "expect_category": {"praise", "other"},
    },
    {
        "kind": "review",
        "marketplace": "ozon",
        "product_id": "sku-live-2",
        "text": "Пришёл с браком, шов разошёлся после одного дня.",
        "rating": 1,
        "customer_name": "Игорь",
        "expect_category": {"complaint", "quality"},
    },
    {
        "kind": "question",
        "marketplace": "wildberries",
        "product_id": "sku-live-3",
        "text": "Подскажите, когда примерно будет доставка в Москву?",
        "rating": None,
        "customer_name": "Мария",
        "expect_category": {"question", "shipping"},
    },
]


def _redact_env_summary() -> dict:
    key = os.environ.get("GROQ_API_KEY") or os.environ.get("LLM_API_KEY") or ""
    return {
        "GROQ_API_KEY_PRESENT": bool(os.environ.get("GROQ_API_KEY")),
        "LLM_API_KEY_PRESENT": bool(os.environ.get("LLM_API_KEY")),
        "api_key_length": len(key) if key else 0,
        # never include the key value
    }


def main() -> int:
    api_key = os.environ.get("GROQ_API_KEY") or os.environ.get("LLM_API_KEY")
    if not api_key:
        print("SKIP: GROQ_API_KEY (or LLM_API_KEY) not set — live smoke not run.")
        return 2

    base_url = os.environ.get("LLM_BASE_URL", "https://api.groq.com/openai/v1")
    model = os.environ.get("LLM_MODEL", "openai/gpt-oss-20b")
    settings = Settings(
        llm_provider="openai",
        llm_base_url=base_url,
        llm_api_key=api_key,
        llm_model=model,
        llm_max_retries=int(os.environ.get("LLM_MAX_RETRIES", "2")),
        llm_timeout_seconds=float(os.environ.get("LLM_TIMEOUT_SECONDS", "45")),
    )
    provider = OpenAICompatibleProvider(settings)

    print(
        json.dumps(
            {
                "event": "live_smoke_start",
                "base_url": base_url,
                "model": model,
                **_redact_env_summary(),
            },
            ensure_ascii=False,
        )
    )

    latencies_ms: list[float] = []
    results = []
    failures = 0

    for i, case in enumerate(CASES, start=1):
        t0 = time.perf_counter()
        try:
            result, attempts, _raw = classify_and_draft(
                provider,
                kind=case["kind"],
                marketplace=case["marketplace"],
                product_id=case["product_id"],
                text=case["text"],
                rating=case["rating"],
                customer_name=case["customer_name"],
                settings=settings,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000
            latencies_ms.append(elapsed_ms)
            cat_ok = result.category.value in case["expect_category"]
            reply_ok = bool(result.draft_reply and result.draft_reply.strip())
            ok = cat_ok and reply_ok
            if not ok:
                failures += 1
            row = {
                "case": i,
                "ok": ok,
                "latency_ms": round(elapsed_ms, 2),
                "attempts": attempts,
                "category": result.category.value,
                "sentiment": result.sentiment.value,
                "urgency": result.urgency.value,
                "language": result.language,
                "draft_reply_chars": len(result.draft_reply),
                "category_expected_any_of": sorted(case["expect_category"]),
            }
            results.append(row)
            print(json.dumps({"event": "case", **row}, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001 — smoke script reports failure cleanly
            failures += 1
            elapsed_ms = (time.perf_counter() - t0) * 1000
            latencies_ms.append(elapsed_ms)
            row = {
                "case": i,
                "ok": False,
                "latency_ms": round(elapsed_ms, 2),
                "error_type": type(exc).__name__,
                "error": str(exc)[:300],
            }
            results.append(row)
            print(json.dumps({"event": "case", **row}, ensure_ascii=False))
        # Gentle pacing for rate limits
        if i < len(CASES):
            time.sleep(1.0)

    summary = {
        "event": "live_smoke_summary",
        "model": model,
        "base_url": base_url,
        "cases": len(CASES),
        "passed": sum(1 for r in results if r.get("ok")),
        "failed": failures,
        "latency_ms_mean": round(statistics.mean(latencies_ms), 2) if latencies_ms else None,
        "latency_ms_p50": round(statistics.median(latencies_ms), 2) if latencies_ms else None,
        "latency_ms_max": round(max(latencies_ms), 2) if latencies_ms else None,
        **_redact_env_summary(),
    }
    print(json.dumps(summary, ensure_ascii=False))

    out_dir = Path(os.environ.get("LIVE_SMOKE_OUT", str(ROOT / "artifacts")))
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "live-smoke.json"
    out_path.write_text(
        json.dumps({"summary": summary, "results": results}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"event": "wrote", "path": str(out_path)}, ensure_ascii=False))

    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
