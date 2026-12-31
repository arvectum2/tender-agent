"""Synthetic channel only; no real catalog authority or network."""

from dataclasses import replace
from unittest.mock import patch

from catalog_service_fixture import (
    ALPHA,
    ALPHA_ONLY,
    ALPHA_TOKEN,
    BETA_ONLY,
    BETA_TOKEN,
    PUBLIC,
    CatalogServiceFixture,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.tender_research.catalog_channel import (
    CatalogOwnerBinding,
    build_catalog_channel_router,
)
from src.tender_research.catalog_query import CatalogQuery


class Owners:
    def __init__(self):
        self.calls = 0
        self.drift = False

    def resolve_owner(self, session, principal):
        self.calls += 1
        if principal.tenant_id != ALPHA:
            return None
        result = CatalogOwnerBinding("arvectum", "synthetic-actor", "a" * 64, "Fixture")
        return (
            replace(result, actor_id="changed")
            if self.drift and self.calls == 2
            else result
        )


def test_channel_route():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with patch("catalog_service_fixture.create_engine", return_value=engine):
        fixture = CatalogServiceFixture()
    try:

        def session_dependency():
            with Session(fixture.engine) as session:
                yield session

        owners = Owners()
        app = FastAPI()
        app.include_router(
            build_catalog_channel_router(
                session_dependency=session_dependency,
                enabled=lambda: True,
                scope_resolver=fixture.resolver,
                owner_resolver=owners,
            )
        )
        client = TestClient(app)
        data = {"request_id": "a" * 32, "query": CatalogQuery().model_dump(mode="json")}

        def call(token=ALPHA_TOKEN, body=data):
            return client.post(
                "/catalog/admitted-read",
                headers={"Authorization": "Bearer " + token},
                json=body,
            )

        result = call()
        assert result.status_code == 200, result.text
        assert result.headers["Cache-Control"] == "no-store"
        out = result.json()
        assert out["request_id"] == data["request_id"]
        assert out["query"] == data["query"]
        assert out["channel"]["owner"]["actor_id"] == "synthetic-actor"
        assert {row["id"] for row in out["page"]["rows"]} == {PUBLIC, ALPHA_ONLY}
        assert BETA_ONLY not in result.text
        assert ALPHA_TOKEN not in result.text
        assert call(BETA_TOKEN).status_code == 403
        assert call("saas_invalid").status_code == 401
        assert call(body={**data, "tenant_id": ALPHA}).status_code == 422
        assert (
            call(
                body={**data, "query": {**data["query"], "admitted_ids": [PUBLIC]}}
            ).status_code
            == 422
        )
        owners.calls = 0
        owners.drift = True
        drift = call()
        assert drift.status_code == 403
        assert PUBLIC not in drift.text

        disabled = FastAPI()
        disabled.include_router(
            build_catalog_channel_router(
                session_dependency=session_dependency, enabled=lambda: False
            )
        )
        assert (
            TestClient(disabled).post("/catalog/admitted-read", json=data).status_code
            == 404
        )
        unconfigured = FastAPI()
        unconfigured.include_router(
            build_catalog_channel_router(
                session_dependency=session_dependency, enabled=lambda: True
            )
        )
        assert (
            TestClient(unconfigured)
            .post(
                "/catalog/admitted-read",
                headers={"Authorization": "Bearer " + ALPHA_TOKEN},
                json=data,
            )
            .status_code
            == 503
        )
    finally:
        fixture.close()
