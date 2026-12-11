"""OpenAI-compatible chat client and provider factory."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.config import Settings, get_settings


class LLMProvider(ABC):
    """Minimal chat-completions interface."""

    @abstractmethod
    def chat(self, messages: list[dict[str, str]], *, temperature: float = 0.2) -> str:
        """Return assistant message content as a string."""


class StubProvider(LLMProvider):
    """Deterministic provider for local runs and tests.

    Supports a special control message ``FORCE_INVALID_SCHEMA`` that returns
    intentionally invalid JSON so schema validation / retry can be exercised.
    """

    def __init__(self, fail_times: int = 0) -> None:
        self.fail_times = fail_times
        self.calls = 0

    def chat(self, messages: list[dict[str, str]], *, temperature: float = 0.2) -> str:
        del temperature
        self.calls += 1
        user_text = _last_user_content(messages)
        conversation = "\n".join(m.get("content") or "" for m in messages)

        # Sticky across retries: look at the whole conversation, not only the last turn.
        if "FORCE_INVALID_SCHEMA" in conversation:
            return json.dumps({"category": "not-a-real-category", "draft_reply": ""})

        if self.fail_times > 0 and self.calls <= self.fail_times:
            return json.dumps({"oops": True})

        rating_hint = _extract_rating(user_text)
        lower = user_text.lower()


        if any(w in lower for w in ("вопрос", "подсказ", "когда", "сколько", "?")):
            category, sentiment, urgency = "question", "neutral", "medium"
            reply = (
                "Здравствуйте! Спасибо за ваш вопрос. "
                "Уточните, пожалуйста, размер или артикул при необходимости — "
                "мы подскажем по наличию и срокам в ближайшее время."
            )
        elif rating_hint is not None and rating_hint <= 2:
            category, sentiment, urgency = "complaint", "negative", "high"
            reply = (
                "Здравствуйте! Нам жаль, что покупка не оправдала ожиданий. "
                "Мы уже разбираем ситуацию и свяжемся с вами, чтобы предложить решение."
            )
        elif rating_hint is not None and rating_hint >= 4:
            category, sentiment, urgency = "praise", "positive", "low"
            reply = (
                "Здравствуйте! Спасибо за тёплый отзыв — нам очень приятно. "
                "Будем рады видеть вас снова в нашем магазине!"
            )
        elif any(w in lower for w in ("доставк", "курьер", "опоздал", "shipping")):
            category, sentiment, urgency = "shipping", "negative", "medium"
            reply = (
                "Здравствуйте! Извините за задержку доставки. "
                "Мы передали информацию логистике и вернёмся с обновлением по срокам."
            )
        elif any(w in lower for w in ("брак", "качеств", "сломан", "defect")):
            category, sentiment, urgency = "quality", "negative", "high"
            reply = (
                "Здравствуйте! Спасибо, что сообщили о проблеме с качеством. "
                "Приложите, пожалуйста, фото товара — поможем с обменом или возвратом."
            )
        else:
            category, sentiment, urgency = "other", "neutral", "low"
            reply = (
                "Здравствуйте! Спасибо за обращение. "
                "Мы внимательно изучим ваш комментарий и ответим в ближайшее время."
            )

        payload = {
            "category": category,
            "sentiment": sentiment,
            "urgency": urgency,
            "draft_reply": reply,
            "language": "ru",
        }
        return json.dumps(payload, ensure_ascii=False)


class OpenAICompatibleProvider(LLMProvider):
    """HTTP client for any OpenAI-compatible /chat/completions endpoint."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def chat(self, messages: list[dict[str, str]], *, temperature: float = 0.2) -> str:
        headers = {
            "Authorization": f"Bearer {self.settings.llm_api_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": self.settings.llm_model,
            "messages": messages,
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        url = self.settings.llm_base_url.rstrip("/") + "/chat/completions"
        with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
            response = client.post(url, headers=headers, json=body)
            response.raise_for_status()
            data = response.json()
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"Unexpected LLM response shape: {data!r}") from exc


def get_provider(settings: Settings | None = None, *, stub: StubProvider | None = None) -> LLMProvider:
    cfg = settings or get_settings()
    if stub is not None:
        return stub
    if cfg.llm_provider == "stub":
        return StubProvider()
    if cfg.llm_provider == "openai":
        return OpenAICompatibleProvider(cfg)
    raise ValueError(f"Unknown llm_provider: {cfg.llm_provider}")


def _last_user_content(messages: list[dict[str, str]]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            return message.get("content") or ""
    return ""


def _extract_rating(text: str) -> int | None:
    marker = "rating:"
    lower = text.lower()
    idx = lower.find(marker)
    if idx < 0:
        return None
    rest = lower[idx + len(marker) :].strip().split()[0]
    try:
        return int(rest)
    except ValueError:
        return None
