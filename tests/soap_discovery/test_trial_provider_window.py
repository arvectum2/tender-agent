"""No real provider calls: exercise both actual HTTP open boundaries with a fake opener."""

import ssl
from datetime import timedelta
from types import SimpleNamespace

import pytest

from scripts.ops import run_dtr_one_listing_trial as trial
from src.modules.daily_tender_run.soap_discovery import (
    queue_runner,
    soap_listing,
    streaming,
)
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold

CUT = trial.DEADLINE
URL = "https://int.zakupki.gov.ru/fixture"


def test_absolute_and_monotonic_are_intersection_not_alternatives():
    now = CUT - timedelta(seconds=1)
    remaining = queue_runner.provider_window(
        CUT, 11, wall_clock=lambda: now, monotonic_clock=lambda: 10
    )
    assert remaining == 1
    for wall, monotonic in ((CUT, 10), (now, 11)):
        with pytest.raises(CollectionHold, match="admission_deadline"):
            queue_runner.provider_window(
                CUT,
                11,
                wall_clock=lambda wall=wall: wall,
                monotonic_clock=lambda monotonic=monotonic: monotonic,
            )


@pytest.mark.parametrize("method", ["POST", "GET"])
@pytest.mark.parametrize("expired_by", ["absolute", "monotonic"])
def test_worker_actual_opener_after_parent_admission_cannot_cross_cutoff(
    tmp_path, monkeypatch, method, expired_by
):
    # The parent admitted at 23:59:59. The potentially slower child
    # TLS preparation finishes either at the absolute or monotonic bound.
    tick = {"wall": CUT - timedelta(seconds=1), "mono": 10.0}
    opens = []

    def window():
        return queue_runner.provider_window(
            CUT,
            11,
            wall_clock=lambda: tick["wall"],
            monotonic_clock=lambda: tick["mono"],
        )

    assert window() == 1
    module = soap_listing if method == "POST" else streaming

    def context(_):
        if expired_by == "absolute":
            tick["wall"] = CUT
        else:
            tick["mono"] = 11
        return SimpleNamespace(verify_mode=ssl.CERT_REQUIRED, check_hostname=True), None

    def open_remote(*a, **kw):
        opens.append("network")
        raise AssertionError("no provider must be invoked")

    monkeypatch.setattr(module, "create_urllib_context", context)
    monkeypatch.setattr(module, "HTTPSHandler", lambda **_: object())
    monkeypatch.setattr(module, "DeadlineHTTPSHandler", lambda **_: object())
    monkeypatch.setattr(
        module, "build_opener", lambda *_: SimpleNamespace(open=open_remote)
    )
    tmp_path.chmod(0o700)
    with pytest.raises(CollectionHold, match="admission_deadline"):
        if method == "POST":
            list(
                module.stream_post(
                    URL,
                    {},
                    b"fixture",
                    space=lambda: True,
                    progress=lambda: None,
                    provider_window=window,
                )
            )
        else:
            module.stream_get(
                URL,
                {},
                tmp_path / "archive.part",
                space=lambda: True,
                progress=lambda: None,
                provider_window=window,
            )
    assert opens == []


def test_child_cli_receives_absolute_trial_pin(monkeypatch):
    observed = []
    monkeypatch.setattr(queue_runner, "worker", lambda *a, **kw: observed.append(kw))
    args = [
        "/fixture",
        "PRIZ",
        "77",
        "2026-12-29",
        "epNotificationEF2020",
        "3",
        "pin",
        "/gov",
        "2",
        "1",
        "2",
        "11",
        "1",
        "/key",
        "1",
        "4",
        "cutoff=" + CUT.isoformat(),
    ]
    assert queue_runner.main(args) == 0
    assert observed == [{"provider_cutoff": CUT}]


def test_trial_passes_fixed_cutoff_to_stock_tick():
    def worker(*_, **kw):
        assert kw["provider_cutoff"] == CUT
        return {"fixture": True}

    g = trial.guarded_tick("a" * 64, worker, lambda: CUT - timedelta(seconds=1))
    assert g(
        "/fixture",
        "a" * 64,
        collect=True,
        batch_size=2,
        before_dispatch=lambda *_: True,
    ) == {"fixture": True}


def test_parent_tick_anchors_child_deadline_and_transmits_utc_pin(
    tmp_path, monkeypatch
):
    """Delayed preflight: parent has only 1 second, cannot grant a fresh 30."""
    from contextlib import nullcontext
    from datetime import datetime
    from pathlib import Path

    from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey

    now = CUT - timedelta(seconds=1)
    k = SliceKey("PRIZ", "77", now.date() - timedelta(days=1))
    args = []

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now

    monkeypatch.setattr(queue_runner, "datetime", Clock)
    # The strict absolute input remains a real datetime, not a clock subclass.
    guard = queue_runner.provider_window

    def check(cutoff, deadline, **kw):
        monkeypatch.setattr(queue_runner, "datetime", datetime)
        try:
            return guard(cutoff, deadline, wall_clock=lambda: now, **kw)
        finally:
            monkeypatch.setattr(queue_runner, "datetime", Clock)

    monkeypatch.setattr(queue_runner, "provider_window", check)
    monkeypatch.setattr(queue_runner.time, "monotonic", lambda: 10.0)
    monkeypatch.setattr(queue_runner, "directory", lambda _: None)
    monkeypatch.setattr(queue_runner, "GenerationQueue", lambda _: object())
    monkeypatch.setattr(queue_runner, "cycle_lock", lambda _: nullcontext(3))
    monkeypatch.setattr(queue_runner, "inspect", lambda *_: ({}, [k]))
    monkeypatch.setattr(queue_runner, "checked_key", lambda *_: None)
    monkeypatch.setattr(queue_runner, "read", lambda *_: b"fixture")
    monkeypatch.setattr(queue_runner, "governor_limit", lambda *_: 2)
    monkeypatch.setattr(queue_runner, "queue_disk_admitted", lambda _: True)
    monkeypatch.setattr(queue_runner, "marker_identity", lambda _: (2, 3))
    monkeypatch.setattr(
        queue_runner,
        "supervise_progress",
        lambda a, **_: args.extend(a) or "EXIT_OK",
    )
    assert (
        queue_runner.tick(
            Path(tmp_path),
            "a" * 64,
            governor_path=tmp_path / "gov",
            key_file=tmp_path / "key",
            collect=True,
            provider_cutoff=CUT,
        )["cycle"]["status"]
        == "PASS"
    )
    assert args[-1] == "cutoff=" + CUT.isoformat()
    assert float(args[15]) == 11.0


@pytest.mark.parametrize("method", ["POST", "GET"])
@pytest.mark.parametrize("expired_by", ["absolute", "monotonic"])
def test_actual_urllib_connection_checks_after_tcp_tls_before_http_bytes(
    tmp_path, monkeypatch, method, expired_by
):
    """Real urllib HTTPSHandler and HTTPConnection send, fake connect only."""
    import http.client

    tick = {"wall": CUT - timedelta(seconds=1), "mono": 10.0}
    sent = []
    closed = []
    connected = []

    def window():
        return queue_runner.provider_window(
            CUT,
            11,
            wall_clock=lambda: tick["wall"],
            monotonic_clock=lambda: tick["mono"],
        )

    class Socket:
        def settimeout(self, timeout):
            assert timeout > 0

        def sendall(self, data):
            sent.append(data)

        def close(self):
            closed.append(True)

    def connect(self):
        connected.append(True)
        self.sock = Socket()
        if expired_by == "absolute":
            tick["wall"] = CUT
        else:
            tick["mono"] = 11.0

    monkeypatch.setattr(http.client.HTTPSConnection, "connect", connect)
    mod = soap_listing if method == "POST" else streaming
    monkeypatch.setattr(
        mod,
        "create_urllib_context",
        lambda _: (ssl.create_default_context(), None),
    )
    with pytest.raises(CollectionHold, match="admission_deadline"):
        if method == "POST":
            list(
                mod.stream_post(
                    URL,
                    {},
                    b"fixture",
                    space=lambda: True,
                    progress=lambda: None,
                    provider_window=window,
                )
            )
        else:
            tmp_path.chmod(0o700)
            mod.stream_get(
                URL,
                {},
                tmp_path / "archive.part",
                space=lambda: True,
                progress=lambda: None,
                provider_window=window,
            )
    assert connected == [True]
    assert sent == []
    assert closed


def test_trial_post_separate_body_cannot_send_after_header_cutoff(monkeypatch):
    import http.client

    from src.modules.daily_tender_run.soap_discovery.deadline_https import (
        DeadlineHTTPSConnection,
    )

    state = {"monotonic": 10.0}
    sent = []

    def window():
        return queue_runner.provider_window(
            CUT,
            11,
            wall_clock=lambda: CUT - timedelta(seconds=1),
            monotonic_clock=lambda: state["monotonic"],
        )

    class Socket:
        def settimeout(self, timeout):
            assert timeout == 1

        def sendall(self, data):
            sent.append(data)
            state["monotonic"] = 11.0

        def close(self):
            pass

    def connect(self):
        self.sock = Socket()

    monkeypatch.setattr(http.client.HTTPSConnection, "connect", connect)
    conn = DeadlineHTTPSConnection("example.invalid", provider_window=window)
    conn.send(b"header")
    with pytest.raises(CollectionHold, match="admission_deadline"):
        conn.send(b"body")
    assert sent == [b"header"]
