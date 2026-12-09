from datetime import UTC, datetime, timedelta

import pytest

from src.modules.daily_tender_run.soap_discovery.official_transport import (
    OfficialTransport,
)
from src.modules.daily_tender_run.soap_discovery.preview import preview_profiles
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold
from src.modules.daily_tender_run.soap_discovery.soap_catalog import build_snapshot
from src.modules.tender_operator_agent_demo.settings import ZakupkiSoapSettings

from .test_soap_catalog import K2, K, evidence

NOW = datetime(2026, 12, 7, 18, tzinfo=UTC)


def test_exact_profiles():
    snapshot = build_snapshot(
        (K, K2), {K: evidence(), K2: evidence(K2)}, now=NOW, max_age=timedelta(days=2)
    )
    a, b = preview_profiles(snapshot, ("arvectum-it", "arvectum-it-223"), now=NOW)
    assert a.law == "44fz" and b.law == "223fz"
    assert (
        len(a.rows) == len(b.rows) == 1
        and not a.current_market_complete
        and not b.current_market_complete
    )
    assert a.rows[0].eligibility == b.rows[0].eligibility == "UNVERIFIED"
    assert b.rows[0].deadline_utc is None


def test_empty_incomplete():
    snapshot = build_snapshot((K, K2), {}, now=NOW, max_age=timedelta(days=2))
    a, b = preview_profiles(snapshot, ("arvectum-it", "arvectum-it-223"), now=NOW)
    assert (
        not a.rows
        and not b.rows
        and not a.source_scope_verified
        and not b.source_scope_verified
    )


def test_official_relist_is_disabled(tmp_path):
    p = tmp_path.resolve() / "private"
    p.mkdir(mode=0o700)
    settings = ZakupkiSoapSettings(
        enabled=True,
        token="synthetic-only-token",
        disable_proxy_for_eis=True,
        trust_env_proxy=False,
    )

    def fail(*args):
        pytest.fail("network forbidden")

    t = OfficialTransport(settings, p, request=fail)
    with pytest.raises(CollectionHold, match="provider_generation_unverified"):
        t.resume_list(K, ("a" * 64,))
