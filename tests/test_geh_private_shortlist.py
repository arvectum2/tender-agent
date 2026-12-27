"""Synthetic GEH public cards, never live source requests or DB access."""

import hashlib
import json
from datetime import UTC, datetime

import pytest

from scripts.ops import read_geh_capture_coverage as coverage
from scripts.ops import read_geh_private_shortlist as m

NOW = datetime(2026, 12, 27, 10, tzinfo=UTC)


@pytest.fixture
def verified(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    root.chmod(0o700)
    snap = root / "geh-active-refresh-20261227T050000Z"
    snap.mkdir(mode=0o700)
    (snap / "guarded-ingest").mkdir(mode=0o700)

    def raw(rel, value):
        f = snap / rel
        f.write_bytes(value)
        f.chmod(0o600)
        return hashlib.sha256(value).hexdigest()

    def write(rel, obj):
        return raw(rel, json.dumps(obj).encode())

    h = raw("geh_active_p1.html", b"synthetic list evidence")
    obs_at = "2026-12-27T05:00:07+00:00"
    plan = []
    for kind, native, title in (
        ("etp", "1", "Поставка КИПиА"),
        ("price_request", "2", "Поставка электродвигателя"),
        ("etp", "3", "Топливные карты"),
    ):
        plan.append(
            {
                "observation": {
                    "source": "etp_gpb",
                    "external_id": f"{kind}:{native}",
                    "verification": "PUBLIC_LIST_OBSERVATION_ONLY",
                    "source_sha256": h,
                    "detail_url": f"https://etpgpb.ru/procedures/{kind}/{native}-syn/",
                    "deadline_raw": "29 декабря 2026, 10:00 Z",
                    "title": title,
                    "customers_raw": "Покупатель (синтетический)",
                    "organizer_raw": "Организатор",
                    "price_raw": "100000 RUB",
                },
                "observed_at": obs_at,
            }
        )
    plan_sha = write("verified-active-plan.json", plan)
    write("review.json", [])
    write(
        "gpb-geh-section-receipts.json",
        [
            {
                "name": "geh_active_p1",
                "rows": 3,
                "current_page": 1,
                "advertised_last_page": 1,
                "observed_at": obs_at,
                "sha256": h,
            }
        ],
    )
    write(
        "capture-status.json",
        {
            "complete": True,
            "failed": [],
            "expected_pages": 1,
            "verified_pages": 1,
            "observed_utc": "2026-12-27T05:00:08+00:00",
        },
    )
    state = {
        "status": "completed",
        "stage": "verified",
        "inflight": False,
        "old_rows_unchanged": True,
        "replay_inserted": 0,
        "new": 2,
        "inserted": 2,
        "before": 10,
        "after": 12,
        "valid": 3,
        "review": 0,
        "plan_sha256": plan_sha,
        "source_input_sha256": write(
            "guarded-ingest/new-only.json", {"accepted": plan[:2]}
        ),
    }
    write("guarded-ingest/state.json", state)
    cycle = {
        "status": "completed",
        "stage": "verified",
        "source": "etp_gpb",
        "scope": "geh_group",
        "created_at": "2026-12-27T05:00:01+00:00",
        "finished_at": "2026-12-27T05:00:10+00:00",
        "source_rows": 3,
        "accepted": 3,
        "review": 0,
        "pages": 1,
        "reported_pages": 1,
        "plan_sha256": plan_sha,
        "inserted": 2,
        "database_before": 10,
        "database_after": 12,
        "old_rows_unchanged": True,
    }
    write("cycle-status.json", cycle)
    monkeypatch.setattr(coverage, "plan_for", lambda p: (plan, []))
    return root, snap, write, state, cycle, plan


def test_verified_cards_not_market_research(verified):
    root, _, _, _, _, _ = verified
    r = m.read_shortlist(root, now=NOW)
    assert r["state"] == "VERIFIED_PUBLIC_SHORTLIST"
    assert r["tender_candidates"] == r["market_research_count"] == 1
    (c,) = r["items"]
    assert c["title"] == "Поставка КИПиА"
    assert c["buyer_as_published"] == "Покупатель (синтетический)"
    assert c["price_as_published"] == "100000 RUB"
    assert c["live_status"] == c["eligibility"] == "UNVERIFIED"
    assert not r["scope"]["admission_verified"] and not r["market_complete"]
    assert r["recorded_terminal_ingest_proof_verified"]
    assert "external_id" not in c and "source_sha256" not in c


def test_no_new_verified_same_cards(verified):
    root, snap, write, state, cycle, _ = verified
    (snap / "guarded-ingest/new-only.json").unlink()
    write(
        "guarded-ingest/state.json",
        state | {"stage": "no_new", "new": 0, "inserted": 0, "after": 10},
    )
    write("cycle-status.json", cycle | {"inserted": 0, "database_after": 10})
    r = m.read_shortlist(root, now=NOW)
    assert r["state"] == "VERIFIED_PUBLIC_SHORTLIST" and len(r["items"]) == 1


def test_unconfirmed_stale_and_forged_ingest_not_promoted(verified):
    root, snap, write, state, cycle, _ = verified
    write(
        "guarded-ingest/state.json",
        state | {"status": "in_progress", "stage": "preflight"},
    )
    assert m.read_shortlist(root, now=NOW)["state"] == "INGEST_NOT_CONFIRMED"
    write("guarded-ingest/state.json", state)
    write("cycle-status.json", cycle | {"database_after": 11})
    assert m.read_shortlist(root, now=NOW)["items"] is None
    write("cycle-status.json", cycle | {"stage": "capture"})
    assert m.read_shortlist(root, now=NOW)["items"] is None
    write("cycle-status.json", cycle)
    assert (
        m.read_shortlist(root, now=datetime(2026, 12, 29, tzinfo=UTC))["state"]
        == "STALE"
    )
    (snap / "guarded-ingest/new-only.json").chmod(0o644)
    assert m.read_shortlist(root, now=NOW)["items"] is None


def test_verified_zero_separate_from_unknown(verified, monkeypatch):
    root, _, _, _, _, _ = verified
    monkeypatch.setattr(m, "_geh", lambda *a: ([], {"matching_unexpired": 0}))
    r = m.read_shortlist(root, now=NOW)
    assert r["state"] == "VERIFIED_PUBLIC_SHORTLIST" and r["items"] == []
    (root / "geh-active-refresh-20261227T051000Z").mkdir(mode=0o700)
    r = m.read_shortlist(root, now=NOW)
    assert r["state"] == "UNAVAILABLE" and r["items"] is None


def test_public_card_binding_and_public_context(verified, monkeypatch):
    root, _, _, _, _, _ = verified
    real_geh = m._geh
    rows, summary = real_geh(root / "geh-active-refresh-20261227T050000Z", NOW)
    for patch in (
        {"first_party_source_url": "https://etpgpb.ru/procedures/etp/9-syn/"},
        {"first_party_source_url": " https://etpgpb.ru/procedures/etp/1-syn/"},
        {"first_party_source_url": "https://etpgpb.ru/procedures/etp/1-syn /"},
        {"first_party_source_url": "https://etpgpb.ru/procedures/etp/1-syn/ "},
        {"first_party_source_url": "https://etpgpb.ru/procedures/etp/1-syn/?x=token"},
        {"first_party_source_url": "https://etpgpb.ru.evil/procedures/etp/1-syn/"},
        {"title": "synthetic\u202e"},
        {"observed_at_utc": "2026-12-27T05:00:06+00:00"},
    ):
        monkeypatch.setattr(
            m, "_geh", lambda *a, delta=patch: ([rows[0] | delta, *rows[1:]], summary)
        )
        assert m.read_shortlist(root, now=NOW)["items"] is None
    monkeypatch.setattr(
        m,
        "_geh",
        lambda *a: (
            [
                rows[0]
                | {
                    "buyer_as_published": "synthetic\u202e",
                    "price_as_published": "b" * 2049,
                },
                *rows[1:],
            ],
            summary,
        ),
    )
    r = m.read_shortlist(root, now=NOW)
    assert (
        r["items"][0]["buyer_as_published"] is None
        and r["items"][0]["price_as_published"] is None
    )
