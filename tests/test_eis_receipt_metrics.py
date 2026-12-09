"""Synthetic pinned evidence only: no market or source baseline."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from scripts.diagnostics.eis_receipt_metrics import (
    Attempt,
    Inventory,
    Package,
    Target,
    summarize,
)

NOW = datetime(2026, 12, 9, 10, tzinfo=UTC)


def h(n):
    return f"{n:064x}"


def target(i, channel="public_http", stage="attachment", edition=90, law="44fz"):
    return Target(law, channel, stage, h(i), None if edition is None else h(edition))


def attempt(
    i, t, result="failure", reason="http_429", start=0, end=1, generation=80, **kw
):
    fields = {
        "target": t,
        "generation_sha256": h(generation),
        "attempt_sha256": h(1000 + i),
        "receipt_sha256": h(2000 + i),
        "admitted_at": NOW + timedelta(seconds=start),
        "finished_at": None if end is None else NOW + timedelta(seconds=end),
        "result": result,
        "reason": reason,
    }
    if result in ("verified_original", "reused_original"):
        fields.update(
            original_sha256=h(3000 + int(t.identity_sha256, 16)), original_size=200
        )
    fields.update(kw)
    return Attempt(**fields)


def inventory(*targets, complete=True, number=1):
    t = targets[0]
    return Inventory(t.law, t.channel, t.stage, h(4000 + number), targets, complete)


def report(attempts=(), inventories=(), packages=()):
    return summarize(
        attempts=attempts,
        inventories=inventories,
        packages=packages,
        window_start=NOW,
        as_of=NOW + timedelta(seconds=100),
        scope_sha256=h(5000),
        version_sha256=h(6000),
    )


def row(r, channel, stage="attachment", law="44fz"):
    return next(
        x
        for x in r["groups"]
        if (x["channel"], x["stage"], x["law"]) == (channel, stage, law)
    )


def test_exact_dedup_retry_generation_and_unknown_denominator():
    t = target(1)
    a = attempt(1, t)
    b = attempt(2, t, "verified_original", None, start=5, end=7)
    c = attempt(3, t, "verified_original", None, start=8, end=9, generation=81)
    r = report([a, a, b, c])
    g = row(r, "public_http")
    assert r["unique_attempts"] == 3 and r["duplicate_replays"] == 1
    assert (
        g["attempted_distinct"] == 1
        and g["repeat_attempts_within_window"] == 1
        and g["new_generations_within_window"] == 1
    )
    assert g["original_success"] == {"numerator": 1, "denominator": None, "ratio": None}
    assert g["verified_original_bytes_distinct_identity"] == 200
    assert r["operational_baseline"] is None and r["target"] is None


def test_verified_original_reuse_and_requested_membership():
    t = target(1)
    missing = target(2)
    stored = target(1, "stored")
    unknown = target(3, "stored")
    a = attempt(1, t, "verified_original", None, current_revision_confirmed=True)
    b = attempt(2, stored, "reused_original", None)
    r = report([a, b], [inventory(t, missing), inventory(stored, unknown, number=2)])
    x = row(r, "public_http")
    y = row(r, "stored")
    assert x["original_success"]["ratio"] == 0.5 and x["not_attempted_known"] == 1
    assert x["fresh_original_identities"] == 1 and x["reuse"]["numerator"] == 0
    assert y["reuse"]["ratio"] == 0.5 and y["fresh_original_identities"] == 0
    assert (
        x["unconfirmed_revision"]["numerator"] == 0
        and y["unconfirmed_revision"]["numerator"] == 1
    )
    assert (
        row(report([a], [inventory(t, complete=False)]), "public_http")[
            "requested_denominator"
        ]
        is None
    )


def test_scope_separation_same_id_different_edition_and_law():
    a = attempt(1, target(1, edition=90), "verified_original", None)
    b = attempt(
        2, target(1, edition=91), "verified_original", None, original_sha256=h(22)
    )
    c = attempt(
        3, target(1, law="223fz"), "verified_original", None, original_sha256=h(23)
    )
    r = report([a, b, c])
    assert row(r, "public_http")["original_success"]["numerator"] == 2
    assert row(r, "public_http", law="223fz")["original_success"]["numerator"] == 1


def test_card_metric_and_false_absence_no_cross_generation_promotion():
    t = target(1, stage="card")
    b = target(1, "browser", stage="card")
    other = target(2, stage="card")
    u = target(3, stage="card", edition=None)
    a = [
        attempt(1, t, "verified_card", None, current_revision_confirmed=True),
        attempt(2, b, "explicit_empty", None, absence_claim=True),
        attempt(3, t, "failure", "anubis_challenge", absence_claim=True),
        attempt(4, other, "explicit_empty", None, absence_claim=True),
        attempt(5, u, "unverified", None, absence_claim=True),
        attempt(6, b, "explicit_empty", None, generation=81, absence_claim=True),
    ]
    r = report(a)
    assert r["false_absence"] == {
        "false": 2,
        "attested_empty": 2,
        "unknown": 1,
        "total_claims": 5,
    }
    g = row(r, "public_http", "card")
    assert (
        g["card_success"]["ratio"] == 1 / 3
        and g["unconfirmed_revision"]["numerator"] == 2
    )
    assert g["access_failures"] == [
        {
            "reason": "anubis_challenge",
            "events": 1,
            "affected_identities": 1,
            "restriction": True,
            "first_observed_utc": (NOW + timedelta(seconds=1)).isoformat(),
            "last_observed_utc": (NOW + timedelta(seconds=1)).isoformat(),
        }
    ]


def test_package_latency_complete_censored_unknown_inventory_and_start():
    t1, t2, t3, t4 = [target(i) for i in range(1, 5)]
    records = [
        attempt(1, t1, start=1, end=2),
        attempt(2, t1, "verified_original", None, start=10, end=20),
        attempt(3, t2, "verified_original", None, start=3, end=40),
        attempt(4, t3, "pending", None, start=7, end=None),
        attempt(5, t4, "verified_original", None, start=50, end=70),
    ]
    packages = [
        Package(h(7001), h(7101), h(80), (t1, t2), True, NOW),
        Package(h(7002), h(7102), h(80), (t3,), True, NOW + timedelta(seconds=7)),
        Package(h(7003), h(7103), h(80), (), False, NOW),
        Package(h(7004), h(7104), h(80), (t4,), True, None),
        Package(h(7005), h(7105), h(80), (t4,), True, NOW + timedelta(seconds=50)),
    ]
    r = report(records, packages=packages)["package_latency_seconds"]
    assert r == {
        "complete_count": 2,
        "p50": 20.0,
        "p95": 40.0,
        "right_censored_count": 1,
        "right_censored_elapsed_seconds": [93.0],
        "unknown_inventory_count": 1,
        "unknown_start_count": 1,
        "total_package_samples": 5,
    }


def test_empty_window_no_baseline_or_invented_rates():
    i = Inventory("44fz", "soap", "attachment", h(9000), (), True)
    r = report(inventories=[i])
    assert r["unique_attempts"] == 0
    assert row(r, "soap")["original_success"] == {
        "numerator": 0,
        "denominator": 0,
        "ratio": None,
    }
    assert r["package_latency_seconds"]["p50"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"result": "bad"},
        {"reason": None},
        {"absence_claim": 1},
        {"current_revision_confirmed": True},
        {"finished_at": None},
        {"original_size": 1},
        {"attempt_sha256": "invalid"},
        {"admitted_at": NOW.replace(tzinfo=None)},
        {"reason": "secret"},
    ],
)
def test_invalid_attempt_rejected(change):
    with pytest.raises(ValueError):
        replace(attempt(1, target(1)), **change)


def test_conflicting_attempt_receipt_original_and_complete_inventory_rejected():
    t = target(1)
    a = attempt(1, t)
    with pytest.raises(ValueError, match="immutable attempt"):
        report([a, replace(a, reason="http_503")])
    with pytest.raises(ValueError, match="receipt shared"):
        report([a, replace(a, attempt_sha256=h(9999))])
    b = attempt(2, t, "verified_original", None)
    c = attempt(
        3, target(1, "stored"), "reused_original", None, original_sha256=h(7777)
    )
    with pytest.raises(ValueError, match="conflicting original"):
        report([b, c])
    with pytest.raises(ValueError, match="outside complete inventory"):
        report([a], [inventory(target(2))])
    with pytest.raises(ValueError, match="ambiguous request inventory"):
        report([a], [inventory(t), inventory(t, number=2)])
    with pytest.raises(ValueError, match="outside report window"):
        report([replace(a, finished_at=NOW + timedelta(seconds=101))])


def test_older_generation_does_not_confirm_latest_revision():
    t = target(1, stage="card")
    a = attempt(1, t, "verified_card", None, current_revision_confirmed=True)
    b = attempt(2, t, "failure", "http_403", start=5, end=6, generation=81)
    r = report([a, b])
    assert row(r, "public_http", "card")["unconfirmed_revision"]["numerator"] == 1
    assert report([b, a]) == r


def test_package_admission_precedes_member_and_unknown_window():
    t = target(1)
    a = attempt(1, t, "verified_original", None, start=10, end=20)
    p = Package(h(7001), h(7101), h(80), (t,), True, NOW + timedelta(seconds=11))
    with pytest.raises(ValueError, match="later than member"):
        report([a], packages=[p])
    p = replace(p, first_admitted_at=NOW - timedelta(seconds=1))
    assert (
        report([a], packages=[p])["package_latency_seconds"]["unknown_start_count"] == 1
    )
    p = replace(p, first_admitted_at=NOW)
    r = report(packages=[p])["package_latency_seconds"]
    assert r["right_censored_count"] == 1 and r["right_censored_elapsed_seconds"] == [
        100.0
    ]


def normalized_fixture():
    from dataclasses import asdict

    t = target(1)
    a = attempt(1, t, "verified_original", None, start=3, end=20)
    i = inventory(t, target(2))
    p = Package(h(7001), h(7101), h(80), (t,), True, NOW)
    return {
        "schema": "eis_normalized_receipts_v1",
        "source": "eis",
        "scope_sha256": h(5000),
        "version_sha256": h(6000),
        "window_start_utc": NOW.isoformat(),
        "as_of_utc": (NOW + timedelta(seconds=100)).isoformat(),
        "attempts": [asdict(a)],
        "inventories": [asdict(i)],
        "packages": [asdict(p)],
    }


def test_pinned_input_and_no_raw_data_in_output():
    import hashlib
    import json

    from scripts.diagnostics.eis_receipt_metrics import summarize_pinned_json

    data = normalized_fixture()
    raw = json.dumps(data, default=lambda t: t.isoformat()).encode()
    digest = hashlib.sha256(raw).hexdigest()
    r = summarize_pinned_json(raw, digest)
    assert r["input_sha256"] == digest and r["package_latency_seconds"]["p50"] == 20
    assert (
        r["receipt_set_sha256"]
        and row(r, "public_http")["original_success"]["ratio"] == 0.5
    )
    assert r["operational_baseline"] is None
    with pytest.raises(ValueError, match="digest"):
        summarize_pinned_json(raw, "0" * 64)
    data["attempts"][0]["url"] = "https://example.invalid/synthetic-secret"
    raw = json.dumps(data, default=lambda t: t.isoformat()).encode()
    with pytest.raises(ValueError, match="fields"):
        summarize_pinned_json(raw, hashlib.sha256(raw).hexdigest())
    raw = b'{"schema":"eis_normalized_receipts_v1","schema":"other"}'
    with pytest.raises(ValueError, match="duplicate"):
        summarize_pinned_json(raw, hashlib.sha256(raw).hexdigest())


def test_cli_finite_diagnostics_and_symlink_refusal(tmp_path, monkeypatch, capsys):
    import hashlib
    import json
    import sys

    from scripts.diagnostics.eis_receipt_metrics import main

    data = normalized_fixture()
    raw = json.dumps(data, default=lambda t: t.isoformat()).encode()
    digest = hashlib.sha256(raw).hexdigest()
    path = tmp_path / "input.json"
    path.write_bytes(raw)
    monkeypatch.setattr(
        sys, "argv", ["metrics", "--input", str(path), "--sha256", digest]
    )
    main()
    assert json.loads(capsys.readouterr().out)["input_sha256"] == digest
    link = tmp_path / "link"
    link.symlink_to(path)
    monkeypatch.setattr(
        sys, "argv", ["metrics", "--input", str(link), "--sha256", digest]
    )
    with pytest.raises(SystemExit) as exc:
        main()
    assert (
        exc.value.code == 2
        and capsys.readouterr().err == "Invalid or unverified offline evidence\n"
    )


@pytest.mark.parametrize("status", [403, 429, 503])
def test_actual_a01_failure_projection(monkeypatch, status):
    import ssl
    from types import SimpleNamespace
    from unittest.mock import Mock
    from urllib.error import HTTPError

    from scripts.diagnostics.eis_receipt_metrics import normalize_access_failure
    from src.tender_research.providers import public_44fz_search as provider

    url = "https://zakupki.gov.ru/epz/order/notice/ea20/view/common-info.html?regNumber=0123456789012345678"
    monkeypatch.setattr(
        provider,
        "create_urllib_context",
        lambda _: (ssl.create_default_context(), False),
    )
    call = Mock(
        side_effect=HTTPError(
            url, status, "synthetic raw detail", {"Retry-After": "60"}, None
        )
    )
    monkeypatch.setattr(
        provider, "build_opener", lambda *args, **kwargs: SimpleNamespace(open=call)
    )
    start = datetime.now(UTC)
    result = provider.Public44FzSearchProvider()._fetch_page(url)
    obs = result["access_failure"]
    t = target(1, stage="card")
    a = normalize_access_failure(
        target=t,
        generation_sha256=h(80),
        attempt_sha256=h(1001),
        receipt_sha256=h(2001),
        admitted_at=start,
        observation=obs,
        absence_claim=True,
    )
    r = summarize(
        attempts=[a],
        inventories=[],
        packages=[],
        window_start=start,
        as_of=datetime.now(UTC),
        scope_sha256=h(5000),
        version_sha256=h(6000),
    )
    assert (
        r["false_absence"]["false"] == 1
        and row(r, "public_http", "card")["access_failures"][0]["reason"]
        == f"http_{status}"
    )
    assert row(r, "public_http", "card")["card_success"]["numerator"] == 0
    assert "synthetic raw detail" not in str(r) and url not in str(r)
    assert call.call_count == 1
    with pytest.raises(ValueError, match="scope"):
        normalize_access_failure(
            target=target(1, "browser", stage="card"),
            generation_sha256=h(80),
            attempt_sha256=h(1001),
            receipt_sha256=h(2001),
            admitted_at=start,
            observation=obs,
        )


@pytest.mark.parametrize(
    "reason,status,valid",
    [
        ("tls_error", 200, False),
        ("tls_error", None, True),
        ("http_other", None, False),
        ("http_other", 200, False),
        ("http_other", 204, True),
        ("http_other", 404, True),
        ("http_other", 502, True),
        ("http_other", 429, False),
        ("timeout", 200, False),
        ("transport_error", 200, False),
        ("captcha_challenge", 403, True),
        ("http_403", 403, True),
    ],
)
def test_normalized_access_status_consistency(reason, status, valid):
    from scripts.diagnostics.eis_receipt_metrics import normalize_access_failure
    from src.tender_research.eis_access import AccessReason, observe

    t = target(1, stage="card")
    obs = observe(AccessReason(reason), channel=t.channel, stage=t.stage, status=status)
    observed = datetime.fromisoformat(obs["observed_at_utc"])
    kwargs = {
        "target": t,
        "generation_sha256": h(80),
        "attempt_sha256": h(1001),
        "receipt_sha256": h(2001),
        "admitted_at": observed,
        "observation": obs,
    }
    if valid:
        a = normalize_access_failure(**kwargs)
        assert (
            a.reason == reason and a.result == "failure" and a.finished_at == observed
        )
    else:
        with pytest.raises(ValueError, match="status mismatch"):
            normalize_access_failure(**kwargs)
