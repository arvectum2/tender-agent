import json
import socket
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from xml.etree import ElementTree as ET

import pytest

from scripts import run_eis_nsi_descriptor_once as m
from src.modules.daily_tender_run.soap_discovery.nsi_descriptor import NSI_NS, SOAP_NS
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    js,
    put,
)
from src.modules.tender_operator_agent_demo.settings import ZakupkiSoapSettings

from .test_runner import gov
from .test_scheduled_shadow import staged  # noqa: F401

NOW = datetime(2026, 12, 27, 12, tzinfo=UTC)
TOKEN = "SYNTHETIC_NOT_A_REAL_TOKEN"


def deny(*a, **k):
    raise AssertionError("socket or transport forbidden")


@pytest.fixture
def fixture(staged, monkeypatch):  # noqa: F811
    q, h, shadow, pin = staged
    private = h.parent / "nsi"
    private.mkdir(mode=0o700)
    put(private / "pilot.lock", b"")
    governor = h.parent / "gov"
    governor.write_bytes(gov(checked_at_utc=NOW.isoformat()))
    p = private / "policy.json"
    data = js(
        {
            "schema": m.SCHEMA,
            "endpoint": m.ENDPOINT,
            "selection": {"nsiCode44": "nsiAllList", "nsiKind": "all"},
            "max_post": 1,
            "max_archive_get": 0,
            "retry_cap": 0,
            "max_response_bytes": m.MAX_RESPONSE_BYTES,
            "shadow_policy": str(shadow),
            "shadow_policy_sha256": pin,
            "shared_hold_on_unknown": True,
        }
    )
    put(p, data)
    monkeypatch.setattr(socket, "socket", deny)
    return q, h, p, sha256(data).hexdigest()


def settings():
    return ZakupkiSoapSettings(enabled=True, token=TOKEN)


def response(payload):
    assert TOKEN.encode() in payload
    root = ET.fromstring(payload)
    rid = root.find(".//id").text
    return (
        f'<s:Envelope xmlns:s="{SOAP_NS}" xmlns:n="{NSI_NS}"><s:Body>'
        f"<n:getNsiResponse><refId>{rid}</refId>"
        "<archiveUrl>https://int.zakupki.gov.ru/a.zip?token=PRIVATE_FIXTURE</archiveUrl>"
        "</n:getNsiResponse></s:Body></s:Envelope>"
    ).encode(), "text/xml; charset=utf-8"


def args():
    return {"clock": lambda: NOW, "settings_factory": settings}


def test_dry_no_transport_or_credential_read(fixture):
    _, h, p, pin = fixture
    result = m.run_once(p, pin, clock=lambda: NOW, request=deny, settings_factory=deny)
    assert result["status"] == "DRY_READY" and result["provider_calls"] == 0
    assert not list((h / "journal").iterdir())
    assert not any((p.parent / n).exists() for n in m.FILES)


def test_exact_fake_post_marker_first_one_call_no_repeat(fixture):
    q, h, p, pin = fixture
    calls = []

    def transport(endpoint, headers, payload, cap):
        assert endpoint == m.ENDPOINT and cap == m.MAX_RESPONSE_BYTES
        assert (p.parent / "intent.json").exists() and (
            p.parent / "dispatch.json"
        ).exists()
        assert TOKEN not in (p.parent / "intent.json").read_text()
        with pytest.raises((BlockingIOError, CollectionHold)), m.pilot_lock(h):
            pytest.fail("shadow lock not held")
        with pytest.raises((BlockingIOError, CollectionHold)), m.cycle_lock(q):
            pytest.fail("queue lock not held")
        calls.append(1)
        return response(payload)

    result = m.run_once(p, pin, execute=True, request=transport, **args())
    assert result["status"] == "DESCRIPTOR_LINKS_OBSERVED"
    assert result["post_dispatch_count"] == 1 and result["archive_get_count"] == 0
    assert "PRIVATE_FIXTURE" not in str(result) and TOKEN not in str(result)
    stored = json.loads((p.parent / "receipt.json").read_bytes())
    assert stored["interlock_release_pending"] and result["shadow_interlock_released"]
    assert stored["review"] == result["review"]
    assert (p.parent / "shadow-interlock-release-confirmed.json").exists()
    assert (p.parent / "shadow-interlock-release.json").exists() and not (
        h / "HOLD"
    ).exists()
    assert not result["catalog_verified"] and not result["automatic_get_allowed"]
    with pytest.raises(CollectionHold, match="prior_attempt"):
        m.run_once(p, pin, execute=True, request=transport, **args())
    assert calls == [1] and not list((h / "journal").iterdir())


def test_rate_limit_unknown_no_retry_or_shadow_write(fixture):
    _, h, p, pin = fixture
    calls = []

    def rate(*a):
        calls.append(1)
        raise CollectionHold("http_rate_limit")

    r = m.run_once(p, pin, execute=True, request=rate, **args())
    assert r["status"] == "HOLD" and r["reason"] == "http_rate_limit"
    assert r["needs_operator_review_before_next_source_tick"]
    assert (h / "HOLD").read_bytes() == (
        p.parent / "shadow-interlock.json"
    ).read_bytes()
    assert not r["shadow_interlock_released"]
    with pytest.raises(CollectionHold, match="prior_attempt"):
        m.run_once(p, pin, execute=True, request=rate, **args())
    assert calls == [1]


def test_shadow_busy_or_pending_or_due_or_prior_unknown(fixture):
    q, h, p, pin = fixture
    with m.pilot_lock(h), pytest.raises((CollectionHold, BlockingIOError)):
        m.run_once(p, pin, execute=True, request=deny, **args())
    with m.cycle_lock(q), pytest.raises((CollectionHold, BlockingIOError)):
        m.run_once(p, pin, execute=True, request=deny, **args())
    (h / "journal/tick-interrupted").mkdir(mode=0o700)
    with pytest.raises(CollectionHold, match="journal_pending"):
        m.run_once(p, pin, execute=True, request=deny, **args())
    assert not (p.parent / "intent.json").exists()


def test_due_shadow_never_dispatches(fixture):
    _, _, p, pin = fixture
    with pytest.raises(CollectionHold, match="shadow_queue_not_idle"):
        m.run_once(
            p,
            pin,
            execute=True,
            request=deny,
            settings_factory=deny,
            clock=lambda: NOW + timedelta(days=1),
        )
    assert not (p.parent / "intent.json").exists()


def test_stale_governor_and_tampered_policy_never_dispatch(fixture):
    _, _, p, pin = fixture
    with pytest.raises(CollectionHold, match="resource_governor"):
        m.run_once(
            p,
            pin,
            execute=True,
            request=deny,
            settings_factory=deny,
            clock=lambda: NOW + timedelta(seconds=101),
        )
    with pytest.raises(CollectionHold, match="policy_pin"):
        m.run_once(p, "0" * 64, execute=True, request=deny, **args())
    assert not (p.parent / "intent.json").exists()


def test_interrupt_and_response_clock_keep_shared_hold(fixture):
    _, h, p, pin = fixture

    def interrupted(*a):
        raise KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        m.run_once(p, pin, execute=True, request=interrupted, **args())
    assert (h / "HOLD").read_bytes() == (
        p.parent / "shadow-interlock.json"
    ).read_bytes()
    assert (p.parent / "dispatch.json").exists() and not (
        p.parent / "receipt.json"
    ).exists()


def test_response_observed_not_before_dispatch(fixture):
    _, h, p, pin = fixture
    clocks = iter(
        [
            NOW,
            NOW,
            NOW + timedelta(seconds=1),
            NOW + timedelta(seconds=3),
            NOW + timedelta(seconds=2),
        ]
    )

    def transport(endpoint, headers, payload, cap):
        return response(payload)

    r = m.run_once(
        p,
        pin,
        execute=True,
        request=transport,
        settings_factory=settings,
        clock=lambda: next(clocks),
    )
    assert r["status"] == "HOLD" and r["reason"] == "capture_clock_regressed"
    assert (h / "HOLD").exists()


def test_does_not_remove_foreign_replaced_hold(fixture):
    _, h, p, pin = fixture

    def transport(endpoint, headers, payload, cap):
        (h / "HOLD").unlink()
        put(h / "HOLD", b"FOREIGN_HOLD")
        return response(payload)

    r = m.run_once(p, pin, execute=True, request=transport, **args())
    assert r["status"] == "HOLD_INTERLOCK_UNRESOLVED"
    assert (h / "HOLD").read_bytes() == b"FOREIGN_HOLD"
    assert not r["shadow_interlock_released"]


def test_release_clock_regressed_never_clears_interlock(fixture):
    _, h, p, pin = fixture
    clocks = iter(
        [
            NOW,
            NOW,
            NOW + timedelta(seconds=1),
            NOW + timedelta(seconds=2),
            NOW + timedelta(seconds=3),
            NOW + timedelta(seconds=2),
        ]
    )

    def transport(endpoint, headers, payload, cap):
        return response(payload)

    r = m.run_once(
        p,
        pin,
        execute=True,
        request=transport,
        settings_factory=settings,
        clock=lambda: next(clocks),
    )
    assert r["status"] == "HOLD_INTERLOCK_UNRESOLVED"
    assert (h / "HOLD").exists()
    assert not (p.parent / "shadow-interlock-release-confirmed.json").exists()
