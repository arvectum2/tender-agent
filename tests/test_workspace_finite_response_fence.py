"""Ordinary finite output checks using constant, invented response fixtures."""

import asyncio
import json

from src.modules.procurement_portfolio.workspace_reference_endpoint import (
    _FiniteReferenceJSONResponse,
    ReferenceDenied,
    successor,
)


def _require(condition, label):
    if not condition:
        raise AssertionError(label)


def _emit(verify_current, observed):
    payload = {"status": "approved-fixture"}
    response = _FiniteReferenceJSONResponse(
        payload, headers={"Cache-Control": "no-store", successor.HEADER: "fixture-only"},
        verify_current=verify_current,
    )

    async def receive():
        raise AssertionError("a JSON response does not need a request body")

    async def send(message):
        observed.append(message)

    asyncio.run(response({"type": "http"}, receive, send))
    _require(len(observed) == 3 and observed[0] == "verify", "verify once before any output")
    start, body = observed[1:]
    _require(start["type"] == "http.response.start" and body["type"] == "http.response.body",
             "one complete ASGI response")
    return start["status"], dict(start["headers"]), json.loads(body["body"])


def test_finite_response_sends_ordinary_approved_fixture():
    observed = []
    status, headers, body = _emit(lambda: observed.append("verify"), observed)
    _require(status == 200 and body == {"status": "approved-fixture"}, "ordinary approved result")
    _require(headers[successor.HEADER.encode()] == b"fixture-only", "approved framing preserved")
    _require(headers[b"cache-control"] == b"no-store", "success remains no-store")


def test_finite_response_with_disabled_selection_sends_only_refusal():
    observed = []

    def disabled():
        observed.append("verify")
        raise ReferenceDenied("fixture disabled from the start")

    status, headers, body = _emit(disabled, observed)
    _require(status == 403 and body == {"detail": "SOURCE_ACCESS_DENIED"}, "generic refusal only")
    _require(successor.HEADER.encode() not in headers, "no success header")
    _require(headers[b"cache-control"] == b"no-store", "refusal remains no-store")
