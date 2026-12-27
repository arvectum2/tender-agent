"""Same-run DTR hold uses existing rows; never a new source authorization."""

import json
from unittest.mock import Mock

import pytest
from sqlalchemy import select
from test_daily_tender_run import _search_card

from src.modules.daily_tender_run import error_codes, service
from src.modules.daily_tender_run.models import DailyTenderRun, DailyTenderRunItem
from src.modules.daily_tender_run.profiles import load_daily_tender_profile
from src.tender_research.eis_access import AccessReason, observe



def test_public_access_reason_allowlist_matches_reviewed_discovery_contract():
    assert error_codes._DISCOVERY_ACCESS_REASONS == {reason.value for reason in AccessReason}


@pytest.mark.parametrize("law", ["44fz", "223fz"])
@pytest.mark.parametrize(
    "kind", ["429_partial", "403_block", "browser_challenge", "malformed"]
)
def test_real_dtr_persists_partial_and_stops_same_run(
    client, session, monkeypatch, law, kind
):
    profile = load_daily_tender_profile("arvectum-it").model_copy(
        update={"queries": ["first", "interrupted", "never"], "law": law}
    )
    monkeypatch.setattr(service, "load_daily_tender_profile", lambda _: profile)
    first, second = (
        ("0123456789012345678", "0123456789012345679")
        if law == "44fz"
        else ("32600000001", "32600000002")
    )

    def card(number):
        c = _search_card(number)
        c["source"] = "public_eis_html_" + law
        return c

    secret = "synthetic-forbidden-raw-evidence"
    if kind == "429_partial":
        obs = observe(
            AccessReason.HTTP_429,
            channel="public_http",
            stage="search",
            status=429,
            retry_after="180",
        )
    elif kind == "browser_challenge":
        obs = observe(
            AccessReason.CAPTCHA, channel="browser", stage="search", status=200
        )
    else:
        obs = observe(
            AccessReason.HTTP_403, channel="public_http", stage="search", status=403
        )
    if kind == "malformed":
        obs["url"] = secret
    has_partial = kind in ("429_partial", "malformed")
    search = Mock(
        side_effect=[
            {"outcome": "success_with_results", "cards": [card(first)]},
            {
                "outcome": "success_with_results"
                if has_partial
                else "source_unavailable",
                "cards": [card(second)] if has_partial else [],
                "access_failure": obs,
                "error": secret,
            },
        ]
    )
    monkeypatch.setattr(service, "search_public_44fz", search)
    for name in ("_screen", "_process_item", "advance_post_decision_items"):
        monkeypatch.setattr(
            service, name, Mock(side_effect=AssertionError("downstream forbidden"))
        )
    response = client.post("/api/daily-tender-runs", json={"run_now": True})
    assert response.status_code < 300, response.text
    created = response.json()
    rid = created["run_id"]
    assert (
        created["status"] == "COMPLETED_WITH_ERRORS"
        and created["current_stage"] == "DISCOVER"
    )
    expected = [first, second] if kind == "429_partial" else [first]
    assert sorted(x["registry_number"] for x in created["items"]) == sorted(expected)
    assert (
        created["counts"]["discovered"] == len(expected)
        and created["counts"]["discovery_incomplete"] == 1
    )
    assert (
        created["digest"]["discovery_incomplete"]
        and not created["digest"]["actionable"]
    )
    reason = {
        "429_partial": "public_http:http_429",
        "403_block": "public_http:http_403",
        "browser_challenge": "browser:captcha_challenge",
    }.get(kind)
    assert created["error_summary"] == (
        f"discovery_incomplete:access_hold:v1:{reason}"
        if reason else "discovery_incomplete:details_redacted"
    )
    assert secret not in created["error_summary"]
    session.expire_all()
    run = session.scalar(select(DailyTenderRun).where(DailyTenderRun.run_id == rid))
    assert (
        run.error_summary.startswith(service._DISCOVERY_ACCESS_HOLD)
        and secret not in run.error_summary
    )
    evidence = json.loads(
        run.error_summary.removeprefix(service._DISCOVERY_ACCESS_HOLD)
    )
    assert evidence == {
        "observation": None if kind == "malformed" else obs,
        "requires_review": True,
    }
    rows = list(
        session.scalars(
            select(DailyTenderRunItem).where(DailyTenderRunItem.run_id == rid)
        )
    )
    assert all(x.status == "DISCOVERED" and x.stage == "SCREEN" for x in rows)
    for retry in ("false", "true"):
        resumed = client.post(
            f"/api/daily-tender-runs/{rid}/resume?retry_failed={retry}"
        ).json()
        assert (
            resumed["status"] == "COMPLETED_WITH_ERRORS"
            and resumed["counts"] == created["counts"]
        )
    session.expire_all()
    resumed = service.resume_pending_daily_tender_runs(
        session, profile_id=profile.profile_id, retry_failed=True
    )
    assert any(
        x.run_id == rid and x.error_summary == run.error_summary for x in resumed
    )
    assert search.call_count == 2
    for name in ("_screen", "_process_item", "advance_post_decision_items"):
        getattr(service, name).assert_not_called()


def test_first_interruption_zero_is_not_absence(client, monkeypatch):
    obs = observe(AccessReason.TIMEOUT, channel="public_http", stage="search")
    search = Mock(
        return_value={
            "outcome": "source_unavailable",
            "cards": [],
            "access_failure": obs,
        }
    )
    monkeypatch.setattr(service, "search_public_44fz", search)
    result = client.post("/api/daily-tender-runs", json={"run_now": True}).json()
    assert (
        result["status"] == "COMPLETED_WITH_ERRORS"
        and result["counts"]["discovery_incomplete"] == 1
    )
    assert (
        result["counts"]["discovered"] == 0 and result["digest"]["discovery_incomplete"]
    )
    assert result["error_summary"] == (
        "discovery_incomplete:access_hold:v1:public_http:timeout"
    )
    search.assert_called_once()
