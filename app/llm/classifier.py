"""Classify marketplace feedback and draft a reply with schema validation."""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from app.config import Settings, get_settings
from app.llm.client import LLMProvider
from app.schemas import ClassificationResult

SYSTEM_PROMPT = """You are a marketplace seller support assistant for Wildberries and Ozon storefronts.

Task: classify the customer message and draft a short public reply the seller can post.

Return a single JSON object with exactly these keys:
- category: praise|complaint|question|shipping|quality|other
- sentiment: positive|neutral|negative
- urgency: low|medium|high
- draft_reply: polite reply draft in the customer's language (prefer Russian for RU marketplaces)
- language: "ru" or "en"

Tone for draft_reply:
- Warm, professional, and concise (2–4 short sentences).
- Address the customer politely; thank them for praise; apologize briefly for complaints without admitting legal fault.
- For questions: acknowledge the ask and give a helpful next step (clarify size/color, shipping window, or how to contact support).
- For shipping/quality issues: show empathy, ask for needed details (order/photo) when useful, and offer a concrete next step (exchange, return, or follow-up).
- Do not invent order facts, tracking numbers, refunds, or policies that were not provided.
- Do not use slang, ALL CAPS, emoji spam, or markdown.

Urgency hints: high for strong complaints, defects, or angry tone; medium for shipping delays and ordinary questions; low for praise and neutral comments.

No markdown fences, no commentary outside the JSON object, no extra keys."""


class SchemaValidationError(ValueError):
    """Raised when the model output fails schema validation after retries."""

    def __init__(self, message: str, *, attempts: int, last_raw: str | None = None) -> None:
        super().__init__(message)
        self.attempts = attempts
        self.last_raw = last_raw


def build_user_prompt(
    *,
    kind: str,
    marketplace: str,
    product_id: str,
    text: str,
    rating: int | None = None,
    customer_name: str | None = None,
) -> str:
    parts = [
        f"kind: {kind}",
        f"marketplace: {marketplace}",
        f"product_id: {product_id}",
        f"text: {text}",
    ]
    if rating is not None:
        parts.append(f"rating: {rating}")
    if customer_name:
        parts.append(f"customer_name: {customer_name}")
    return "\n".join(parts)


def parse_classification(raw: str) -> ClassificationResult:
    """Parse and validate model output against ClassificationResult."""
    try:
        data: Any = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON from model: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("model output must be a JSON object")
    return ClassificationResult.model_validate(data)


def classify_and_draft(
    provider: LLMProvider,
    *,
    kind: str,
    marketplace: str,
    product_id: str,
    text: str,
    rating: int | None = None,
    customer_name: str | None = None,
    settings: Settings | None = None,
) -> tuple[ClassificationResult, int, str]:
    """Call the LLM, validate JSON against schema, retry on invalid output.

    Returns (result, attempts, last_raw).
    """
    cfg = settings or get_settings()
    max_attempts = max(1, cfg.llm_max_retries + 1)
    user_prompt = build_user_prompt(
        kind=kind,
        marketplace=marketplace,
        product_id=product_id,
        text=text,
        rating=rating,
        customer_name=customer_name,
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    last_raw = ""
    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        raw = provider.chat(messages, temperature=0.1 if attempt == 1 else 0.0)
        last_raw = raw
        try:
            result = parse_classification(raw)
            return result, attempt, raw
        except (ValidationError, ValueError) as exc:
            last_error = exc
            messages = [
                *messages,
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": (
                        "Your previous response failed schema validation. "
                        "Return ONLY a valid JSON object with keys "
                        "category, sentiment, urgency, draft_reply, language."
                    ),
                },
            ]

    raise SchemaValidationError(
        f"LLM output failed schema validation after {max_attempts} attempt(s): {last_error}",
        attempts=max_attempts,
        last_raw=last_raw,
    )
