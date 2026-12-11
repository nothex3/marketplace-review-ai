"""Prompt tone guidance for marketplace draft replies."""

from app.llm.classifier import SYSTEM_PROMPT


def test_system_prompt_covers_marketplace_tone():
    lower = SYSTEM_PROMPT.lower()
    assert "wildberries" in lower
    assert "ozon" in lower
    assert "draft_reply" in lower
    assert "urgency" in lower
    # Guardrails that keep public replies usable on marketplaces
    assert "do not invent" in lower
    assert "emoji" in lower or "markdown" in lower
    assert "2–4" in SYSTEM_PROMPT or "2-4" in SYSTEM_PROMPT or "short" in lower
