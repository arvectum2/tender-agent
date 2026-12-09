"""Synthetic DTR transport and actual existing private journal seam."""

import hashlib
import json
import ssl
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest
from test_daily_document_recovery import package

from scripts.ops.recover_daily_index import journal, pending_journal
from src.modules.daily_tender_run import document_recovery as recovery
from src.tender_research.eis_access import AccessFailure, AccessReason, observe

URL = "https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=SYNTHETIC"
NUMBER = "0123456789012345678"
SECRET = "synthetic-raw-error"
CONFIG = SimpleNamespace(document_download_max_size_mb=1)


def opener(monkeypatch, *, status=200, data=None, headers=None, error=None, final=URL):
    response = Mock(status=status, headers=headers if headers is not None else {})
    response.geturl.return_value = final
    response.read.return_value = package() if data is None else data
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    call = Mock(return_value=response, side_effect=error)
    monkeypatch.setattr(
        recovery,
        "create_urllib_context",
        lambda _: (ssl.create_default_context(), False),
    )
    monkeypatch.setattr(recovery, "build_opener", lambda *a: SimpleNamespace(open=call))
    return call, response


@pytest.mark.parametrize("status", [403, 429, 503, 204, 404, 502])
@pytest.mark.parametrize("as_exception", [True, False])
def test_non200_is_typed_never_read_or_retried(monkeypatch, status, as_exception):
    headers = {"Retry-After": "600"}
    err = HTTPError(URL, status, SECRET, headers, None) if as_exception else None
    call, response = opener(monkeypatch, status=status, headers=headers, error=err)
    with pytest.raises(AccessFailure) as failure:
        recovery.fetch_docx(URL, CONFIG)
    obs = failure.value.observation
    expected = f"http_{status}" if status in (403, 429, 503) else "http_other"
    assert (
        obs["reason"] == expected
        and obs["http_status"] == status
        and obs["stage"] == "attachment"
    )
    assert (
        obs["channel"] == "public_http"
        and not obs["absence_proven"]
        and not obs["automatic_fallback_allowed"]
    )
    assert (
        datetime.fromisoformat(obs["retry_not_before_utc"])
        - datetime.fromisoformat(obs["observed_at_utc"])
    ).total_seconds() == 600
    assert (
        obs["body_sha256"] is None
        and SECRET not in str(failure.value)
        and URL not in str(obs)
    )
    assert call.call_count == 1 and call.call_args.kwargs["timeout"] == 30
    response.read.assert_not_called()


@pytest.mark.parametrize(
    "error,reason",
    [
        (TimeoutError(SECRET), "timeout"),
        (URLError(ssl.SSLError(SECRET)), "tls_error"),
        (RuntimeError(SECRET), "transport_error"),
    ],
)
def test_transport_reason_redacted(monkeypatch, error, reason):
    call, response = opener(monkeypatch, error=error)
    with pytest.raises(AccessFailure) as failure:
        recovery.fetch_docx(URL, CONFIG)
    assert (
        failure.value.observation["reason"] == reason
        and failure.value.observation["http_status"] is None
    )
    assert failure.value.__suppress_context__ and SECRET not in str(failure.value)
    assert call.call_count == 1
    response.read.assert_not_called()


@pytest.mark.parametrize(
    "data,reason",
    [
        (b"", "empty_body"),
        (b"<!-- server --><html>Access denied</html>", "unexpected_html"),
        (b"<div>captcha</div>", "captcha_challenge"),
        (b"%PDF-1.7 fixture", "unverified_format"),
        (b"PK\x03\x04 not zip", "unverified_format"),
        (package("../bad"), "unverified_format"),
    ],
)
def test_invalid_200_document_not_returned(monkeypatch, data, reason):
    call, response = opener(
        monkeypatch, data=data, headers={"Content-Type": "application/octet-stream"}
    )
    with pytest.raises(AccessFailure) as failure:
        recovery.fetch_docx(URL, CONFIG)
    obs = failure.value.observation
    assert (
        obs["reason"] == reason
        and obs["http_status"] == 200
        and obs["body_sha256"] == hashlib.sha256(data).hexdigest()
    )
    assert call.call_count == 1 and response.read.call_count == 1


def test_size_and_offsource_limits_and_valid_docx(monkeypatch):
    call, response = opener(monkeypatch, data=b"x" * (1024 * 1024 + 1))
    with pytest.raises(AccessFailure) as failure:
        recovery.fetch_docx(URL, CONFIG)
    assert failure.value.observation[
        "body_sha256"
    ] is None and response.read.call_args.args == (1024 * 1024 + 1,)
    call, response = opener(monkeypatch, final="https://example.invalid/synthetic")
    with pytest.raises(AccessFailure):
        recovery.fetch_docx(URL, CONFIG)
    response.read.assert_not_called()
    with pytest.raises(ValueError):
        recovery.fetch_docx("https://example.invalid/synthetic", CONFIG)
    assert call.call_count == 1
    body = package()
    call, response = opener(monkeypatch, data=body)
    assert recovery.fetch_docx(URL, CONFIG) == body and call.call_count == 1


def test_actual_existing_journal_records_typed_failure_and_blocks_repeat(
    tmp_path, monkeypatch
):
    root = tmp_path.resolve() / "journal"
    call, response = opener(
        monkeypatch, error=HTTPError(URL, 429, SECRET, {"Retry-After": "60"}, None)
    )
    with (
        pytest.raises(AccessFailure),
        journal(root, NUMBER, {"plan": "synthetic"}) as record,
    ):
        recovery.record_access_failure(record, recovery.fetch_docx, URL, CONFIG)
    rows = [
        json.loads(line) for line in next(root.glob("*.jsonl")).read_text().splitlines()
    ]
    assert [r["event"] for r in rows] == [
        "admitted",
        "source_access_failure",
        "requires_review",
    ]
    assert (
        rows[1]["data"]["reason"] == "http_429"
        and rows[1]["data"]["retry_not_before_utc"]
    )
    assert SECRET not in str(rows) and URL not in str(rows)
    with pytest.raises(RuntimeError, match="independent reconciliation"):
        pending_journal(root, NUMBER)
    assert call.call_count == 1
    response.read.assert_not_called()


@pytest.mark.parametrize(
    "stage,key", [("card", "access_failure"), ("inventory", "documents_access_failure")]
)
def test_detail_observation_preserved_for_exact_scope(stage, key):
    obs = observe(AccessReason.HTTP_403, channel="public_http", stage=stage, status=403)
    t = SimpleNamespace(source="eis", law_type="44fz", registry_number=NUMBER)
    detail = SimpleNamespace(law_type="44fz", registry_number=NUMBER, raw={key: obs})
    with pytest.raises(AccessFailure) as failure:
        recovery.source_inventory(t, detail)
    assert failure.value.observation == obs
    detail.raw[key] = {**obs, "url": URL}
    with pytest.raises(ValueError) as failure:
        recovery.source_inventory(t, detail)
    assert not isinstance(failure.value, AccessFailure) and URL not in str(
        failure.value
    )
    detail.registry_number = "0000000000000000000"
    detail.raw[key] = obs
    with pytest.raises(ValueError, match="active source revision"):
        recovery.source_inventory(t, detail)


@pytest.mark.parametrize(
    "bad",
    [
        {"url": URL},
        {"reason": SECRET},
        {"reason": "tls_error", "http_status": 200},
        {"reason": "http_other", "http_status": None},
        {"stage": "search"},
        {"absence_proven": True},
    ],
)
def test_journal_rejects_malformed_typed_evidence(tmp_path, bad):
    root = tmp_path.resolve() / "journal"
    obs = observe(
        AccessReason.HTTP_403, channel="public_http", stage="card", status=403
    )
    obs.update(bad)

    def fail():
        raise AccessFailure(obs)

    with (
        pytest.raises(ValueError, match="invalid source access evidence"),
        journal(root, NUMBER, {"plan": "synthetic"}) as record,
    ):
        recovery.record_access_failure(record, fail)
    rows = [
        json.loads(line) for line in next(root.glob("*.jsonl")).read_text().splitlines()
    ]
    assert [r["event"] for r in rows] == ["admitted", "requires_review"]
    assert URL not in str(rows) and SECRET not in str(rows)
