"""Shared pytest fixtures."""

from __future__ import annotations

import os
from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

# Force stub + isolated sqlite before app imports bind settings.
os.environ["LLM_PROVIDER"] = "stub"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["LLM_MAX_RETRIES"] = "2"

from app.config import get_settings
from app.db import Base, get_db, reset_engine
from app.llm.client import StubProvider
from app.main import create_app


@pytest.fixture()
def settings():
    get_settings.cache_clear()
    cfg = get_settings()
    yield cfg
    get_settings.cache_clear()


@pytest.fixture()
def stub_provider() -> StubProvider:
    return StubProvider()


@pytest.fixture()
def client(settings, stub_provider) -> Generator[TestClient, None, None]:
    reset_engine("sqlite:///:memory:")
    from app import db as db_module

    # Import models so metadata is populated, then create tables on the shared engine.
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=db_module.engine)
    TestingSession = sessionmaker(bind=db_module.engine, autocommit=False, autoflush=False)

    app = create_app()

    def override_get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    def override_provider():
        return stub_provider

    app.dependency_overrides[get_db] = override_get_db
    from app.api.routes import get_llm_provider

    app.dependency_overrides[get_llm_provider] = override_provider

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=db_module.engine)
