"""Pydantic request/response and LLM output schemas."""

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class Marketplace(str, Enum):
    wildberries = "wildberries"
    ozon = "ozon"
    other = "other"


class Category(str, Enum):
    praise = "praise"
    complaint = "complaint"
    question = "question"
    shipping = "shipping"
    quality = "quality"
    other = "other"


class Sentiment(str, Enum):
    positive = "positive"
    neutral = "neutral"
    negative = "negative"


class Urgency(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"


class ReviewIntake(BaseModel):
    marketplace: Marketplace = Marketplace.other
    product_id: str = Field(..., min_length=1, max_length=128)
    text: str = Field(..., min_length=1, max_length=8000)
    rating: int = Field(..., ge=1, le=5)
    customer_name: str | None = Field(default=None, max_length=256)


class QuestionIntake(BaseModel):
    marketplace: Marketplace = Marketplace.other
    product_id: str = Field(..., min_length=1, max_length=128)
    text: str = Field(..., min_length=1, max_length=8000)
    customer_name: str | None = Field(default=None, max_length=256)


class ClassificationResult(BaseModel):
    """Strict schema that LLM output must match."""

    category: Category
    sentiment: Sentiment
    urgency: Urgency
    draft_reply: str = Field(..., min_length=1, max_length=4000)
    language: Literal["ru", "en"] = "ru"

    @field_validator("draft_reply")
    @classmethod
    def strip_reply(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("draft_reply must not be empty")
        return cleaned


class JobResult(BaseModel):
    id: int
    kind: Literal["review", "question"]
    status: Literal["pending", "completed", "failed"]
    marketplace: str
    product_id: str
    text: str
    rating: int | None = None
    customer_name: str | None = None
    category: str | None = None
    sentiment: str | None = None
    urgency: str | None = None
    draft_reply: str | None = None
    language: str | None = None
    llm_attempts: int = 0
    error: str | None = None
    idempotency_key: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class HealthResponse(BaseModel):
    status: str
    provider: str
