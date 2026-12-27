"""Pinned plan DTR view: verified narrow scope is never market completeness."""
from datetime import UTC, datetime
from hashlib import sha256

import pytest

from scripts import run_soap_discovery_preview as cli
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold, js, put

NOW = datetime(2026, 12, 27, 9, tzinfo=UTC)
DAY = "2026-12-26"


def plan(root, *, types, regions=("77",), day=DAY):
    p = root.resolve()
    p.chmod(0o700)
    data = js({"schema": 1, "first_day": day, "last_day": day, "regions": list(regions), "document_types": types})
    put(p / "plan.json", data)
    return p, sha256(data).hexdigest()


def screened(root, keys, profiles, *, now, revision_holds=0):
    assert profiles in (("arvectum-it",), ("arvectum-it-223",))
    return {
        "status": "OBSERVED_SCOPE_VERIFIED", "revision_holds": revision_holds,
        "cells": [{"status":"VERIFIED_SLICE","slice":cli.ident(key),"receipt_sha256":"a"*64} for key in keys],
        "profiles": [{"id":profiles[0],"screened":16,"in":0,"review_queue":0,
            "cancellation_review":0,"cancellation_scope_verified":False,"deferred":0}],
    }


def test_verified_zero_in_scope_not_a_zero_for_missing_law(tmp_path, monkeypatch):
    root, pin = plan(tmp_path, types=["epNotificationEF2020"])
    monkeypatch.setattr(cli, "report", screened)
    data = cli.screen_pinned_plan(root, pin, now=NOW)
    a, b = data["profiles"]
    assert data["status"] == "OBSERVED_PROFILE_SCOPE"
    assert data["current_market_complete"] is False
    assert (a["state"], a["counts"]["screened"], a["counts"]["matched"]) == ("OBSERVED_SCOPE_ONLY", 16, 0)
    assert a["counts"]["cancellation_scope_verified"] is False
    assert b["state"] == "UNOBSERVED" and b["counts"] is None


def test_other_law_failure_does_not_erase_verified_profile(tmp_path, monkeypatch):
    root, pin = plan(tmp_path, types=["epNotificationEF2020", "purchaseNotice"])
    def outcome(root, keys, profiles, *, now):
        if profiles == ("arvectum-it-223",):
            return {"status":"HOLD", "cells": [{"slice":cli.ident(keys[0]),"status":"REVIEW","receipt_sha256":None}]}
        return screened(root, keys, profiles, now=now)
    monkeypatch.setattr(cli, "report", outcome)
    a, b = cli.screen_pinned_plan(root, pin, now=NOW)["profiles"]
    assert a["state"] == "OBSERVED_SCOPE_ONLY"
    assert b["state"] == "INCOMPLETE_SCOPE" and b["counts"] is None
    assert len(b["planned_cells"]) == 1 and not b["verified_cells"]


def test_conflicting_revision_does_not_report_an_empty_qualified_list(tmp_path, monkeypatch):
    root, pin = plan(tmp_path, types=["epNotificationEF2020"])
    monkeypatch.setattr(cli, "report", lambda *a, **kw: screened(*a, **kw, revision_holds=1))
    data = cli.screen_pinned_plan(root, pin, now=NOW)
    assert data["status"] == "HOLD"
    assert data["profiles"][0]["state"] == "INCOMPLETE_SCOPE"
    assert data["profiles"][0]["counts"] is None


def test_open_day_and_wrong_pin_do_not_read_the_store(tmp_path, monkeypatch):
    root, pin = plan(tmp_path, types=["purchaseNotice"], day="2026-12-27")
    def reject(*args, **kw):
        raise AssertionError("Store must stay unread")
    monkeypatch.setattr(cli, "report", reject)
    data = cli.screen_pinned_plan(root, pin, now=NOW)
    assert data["profiles"][1]["state"] == "WAITING_CLOSED_SCOPE"
    assert data["profiles"][1]["counts"] is None
    with pytest.raises(CollectionHold, match="plan_identity"):
        cli.screen_pinned_plan(root, "b"*64, now=NOW)


@pytest.mark.parametrize("option", ["--collect", "--full-queue", "--include-events"])
def test_screen_command_cannot_activate_collection(tmp_path, monkeypatch, option):
    def reject(*args, **kw):
        raise AssertionError("Reader must stay unloaded")
    monkeypatch.setattr(cli, "screen_pinned_plan", reject)
    with pytest.raises(SystemExit) as exc:
        cli.main(["--store-root", str(tmp_path), "--plan-sha256", "a"*64, "--screen-plan", option])
    assert exc.value.code == 2
