"""Provider cooldown is an additive, durable native GET receipt, not a new queue."""

import json
import ssl
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from src.modules.daily_tender_run.soap_discovery import streaming
from src.modules.daily_tender_run.soap_discovery.failure import Failure, FailureHold
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    ident,
    js,
)
from src.tender_research.eis_access import http_reason, observe

from . import test_retry_journal
from .test_retry_journal import NOW, OTHER, URL, Source, batch
from .test_soap_catalog import K

queue_fixture = test_retry_journal.fixture

SECRET = "synthetic-raw-header"


@pytest.mark.parametrize(
    "status,header,seconds",
    [(429, "300", 300), (503, "120", 120), (429, SECRET, None), (503, None, None)],
)
@pytest.mark.parametrize("http_error", [True, False])
def test_stream_status_and_retry_after_are_redacted(
    monkeypatch, tmp_path, status, header, seconds, http_error
):
    directory = tmp_path.resolve() / "private"
    directory.mkdir(mode=0o700)
    headers = {} if header is None else {"Retry-After": header}
    if http_error:
        call = Mock(side_effect=HTTPError(URL, status, SECRET, headers, None))
    else:
        response = Mock(status=status, headers=headers)
        context = Mock()
        context.__enter__ = Mock(return_value=response)
        context.__exit__ = Mock(return_value=False)
        call = Mock(return_value=context)
    monkeypatch.setattr(
        streaming,
        "create_urllib_context",
        lambda _: (ssl.create_default_context(), None),
    )
    monkeypatch.setattr(
        streaming, "build_opener", lambda *a, **kw: SimpleNamespace(open=call)
    )
    with pytest.raises(FailureHold) as error:
        streaming.stream_get(
            URL,
            {},
            directory / "archive.part",
            space=lambda: True,
            progress=lambda: None,
        )
    exc = error.value
    assert exc.code is (
        Failure.DOWNLOAD_HTTP_RATE_LIMIT
        if status == 429
        else Failure.DOWNLOAD_HTTP_TRANSIENT
    )
    observation = exc.access_failure
    assert (
        observation["reason"] == f"http_{status}"
        and observation["http_status"] == status
    )
    assert observation["channel"] == "soap" and observation["stage"] == "attachment"
    assert (
        observation["absence_proven"] is False
        and observation["automatic_fallback_allowed"] is False
    )
    assert observation["body_sha256"] is None
    assert SECRET not in str(exc) and SECRET not in json.dumps(observation)
    assert not list(directory.iterdir()) and call.call_count == 1
    if not http_error:
        response.read1.assert_not_called()
    if seconds is None:
        assert observation["retry_not_before_utc"] is None
    else:
        assert datetime.fromisoformat(
            observation["retry_not_before_utc"]
        ) - datetime.fromisoformat(observation["observed_at_utc"]) == timedelta(
            seconds=seconds
        )


def synthetic_observation(status, at, seconds):
    value = observe(
        http_reason(status), channel="soap", stage="attachment", status=status
    )
    value["observed_at_utc"] = at.isoformat()
    value["retry_not_before_utc"] = (
        None if seconds is None else (at + timedelta(seconds=seconds)).isoformat()
    )
    return value


class Provider(Source):
    def __init__(self, failures):
        super().__init__([])
        self.provider_failures = list(failures)
        self.now = NOW

    def download_to(self, url, path):
        if url == URL and self.provider_failures:
            self.calls.append(url)
            status, seconds = self.provider_failures.pop(0)
            code = (
                Failure.DOWNLOAD_HTTP_RATE_LIMIT
                if status == 429
                else Failure.DOWNLOAD_HTTP_TRANSIENT
            )
            raise FailureHold(
                code, access_failure=synthetic_observation(status, self.now, seconds)
            )
        return super().download_to(url, path)


@pytest.mark.parametrize(
    "status,seconds,wait",
    [(429, 300, 300), (503, 300, 300), (503, 5, 60), (429, None, 60), (429, 0, 60)],
)
def test_durable_provider_pause_across_reopen(queue_fixture, status, seconds, wait):
    q, key = queue_fixture
    t = Provider([(status, seconds)])
    r = batch(q, key, t, NOW)
    due = NOW + timedelta(seconds=wait)
    assert (
        r["pending"] == 2
        and r["verified"] == 0
        and r["rate_limit_until_utc"] == due.isoformat()
    )
    assert t.calls == ["LIST", URL]
    d = q.store.cells / ident(K)
    fp = d / "archive-00000001.failure.json"
    saved = fp.read_bytes()
    record = json.loads(saved)
    assert (
        record["not_before"] == due.isoformat()
        and record["access_failure"]["http_status"] == status
    )
    assert not (d / "archive-00000001.part").exists()
    assert batch(FullQueue(q.root), key, t, due - timedelta(seconds=1)) == r
    assert t.calls == ["LIST", URL]
    t.now = due
    result = batch(FullQueue(q.root), key, t, due)
    assert result["status"] == "VERIFIED" and result["documents"] == 2
    assert t.calls == ["LIST", URL, URL, OTHER] and fp.read_bytes() == saved


def test_second_attempt_respects_policy_even_if_provider_delay_short(queue_fixture):
    q, key = queue_fixture
    t = Provider([(429, 100), (503, 1)])
    batch(q, key, t, NOW)
    t.now = NOW + timedelta(seconds=100)
    r = batch(FullQueue(q.root), key, t, t.now)
    assert r["rate_limit_until_utc"] == (t.now + timedelta(seconds=120)).isoformat()
    assert t.calls == ["LIST", URL, URL] and r["pending"] == 2
    assert batch(q, key, t, t.now + timedelta(seconds=119)) == r


def test_503_without_provider_hint_preserves_existing_transient_behavior(queue_fixture):
    q, key = queue_fixture
    t = Provider([(503, None)])
    r = batch(q, key, t, NOW)
    assert (
        r["verified"] == 1 and r["pending"] == 1 and r["rate_limit_until_utc"] is None
    )
    assert t.calls == ["LIST", URL, OTHER]


@pytest.mark.parametrize(
    "field,value",
    [
        ("stage", "listing"),
        ("http_status", 403),
        ("absence_proven", True),
        ("retry_not_before_utc", "2026-12-07T18:00:01+00:00"),
        ("observed_at_utc", "2026-12-07T18:00:01+00:00"),
        ("url", SECRET),
    ],
)
def test_tampered_observation_never_admits_retry(queue_fixture, field, value):
    q, key = queue_fixture
    t = Provider([(429, 300)])
    batch(q, key, t, NOW)
    fp = q.store.cells / ident(K) / "archive-00000001.failure.json"
    e = json.loads(fp.read_bytes())
    e["access_failure"][field] = value
    fp.write_bytes(js(e))
    with pytest.raises(CollectionHold, match="retry_binding"):
        batch(FullQueue(q.root), key, t, NOW + timedelta(days=1))
    assert t.calls == ["LIST", URL]


def test_streaming_wrapper_keeps_native_reason_and_observation(monkeypatch, tmp_path):
    obs = synthetic_observation(429, NOW, 300)
    transport = object.__new__(streaming.StreamingTransport)
    transport.settings = SimpleNamespace(
        allowed_hosts=("int.zakupki.gov.ru",),
        user_agent="synthetic",
        token_header_name="X-Synthetic",
        token="synthetic",
    )
    transport.admit = Mock()
    transport.space = lambda: True
    transport.progress = lambda: None
    call = Mock(
        side_effect=FailureHold(Failure.DOWNLOAD_HTTP_RATE_LIMIT, access_failure=obs)
    )
    monkeypatch.setattr(streaming, "stream_get", call)
    with pytest.raises(FailureHold) as error:
        transport.download_to(URL, tmp_path / "synthetic.part")
    assert error.value.code is Failure.DOWNLOAD_HTTP_RATE_LIMIT
    assert error.value.access_failure == obs
    transport.admit.assert_called_once()
    call.assert_called_once()


def test_existing_plan_pauses_other_cells_without_second_scheduler(tmp_path):
    from src.modules.daily_tender_run.soap_discovery.generations import GenerationQueue
    from src.modules.daily_tender_run.soap_discovery.queue_runner import inspect
    from src.modules.daily_tender_run.soap_discovery.resumable import put
    from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
    from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

    root = tmp_path.resolve() / "root"
    root.mkdir(mode=0o700)
    q = FullQueue.create(root / "store")
    keys = tmp_path.resolve() / "keys"
    keys.mkdir(mode=0o700)
    key = keys / "key"
    put(key, b"q" * 32)
    other = SliceKey(K.subsystem, "78", K.day, K.document_type)
    raw = js(
        {
            "schema": 2,
            "first_day": K.day.isoformat(),
            "last_day": K.day.isoformat(),
            "regions": [K.region, other.region],
            "document_types": [K.document_type],
        }
    )
    put(root / "plan.json", raw)
    t = Provider([(503, 300)])
    batch(q, key, t, NOW)
    status, eligible = inspect(
        root, digest(raw), GenerationQueue(root / "store"), NOW + timedelta(seconds=299)
    )
    assert status["status"] == "HOLD" and eligible == []
    assert status["rate_limit_until_utc"] == (NOW + timedelta(seconds=300)).isoformat()
    assert any(
        cell["slice"] == ident(other) and cell["status"] == "MISSING"
        for cell in status["cells"]
    )
    status, eligible = inspect(
        root, digest(raw), GenerationQueue(root / "store"), NOW + timedelta(seconds=300)
    )
    assert status["status"] == "PENDING" and set(eligible) == {K, other}
    assert status["rate_limit_until_utc"] is None and t.calls == ["LIST", URL]
