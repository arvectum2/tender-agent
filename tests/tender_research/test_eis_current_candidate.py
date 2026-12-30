from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.modules.tender_operator_agent_demo.eis_integration_binary import (
    prepare_inventory,
)
from src.tender_research.providers import eis_current_candidate as cur
from tests.soap_discovery.test_archive_document_inventory import UID, ref44, sha
from tests.tender_research.test_public_detail_documents import _revision_block

REG = "0123456789012345678"
NOW = datetime(2026, 12, 12, 12, tzinfo=UTC)
RAW = ref44()
INV = prepare_inventory(RAW, number=REG, version=1, expected_notice_sha256=sha(RAW))


def prepare():
    return cur.prepare_candidate(
        RAW,
        registry=REG,
        edition=1,
        notice_sha256=sha(RAW),
        inventory_plan_sha256=INV.plan_sha256,
        enabled=True,
    )


def header(status="Подача заявок", registry=REG):
    return f'<span class="cardMainInfo__purchaseLink distancedText"><a href="#">№ {registry}</a></span><span class="cardMainInfo__state distancedText">{status}</span>'


def common(status="Подача заявок", registry=REG):
    return (
        header(status, registry)
        + '<span class="cardMainInfo__title">Объект закупки</span><span class="cardMainInfo__content">Разработка сайта</span>'
        '<span class="cardMainInfo__title">Начальная цена</span><span class="cardMainInfo__content">125,50 ₽</span>'
        '<span class="section__title">Дата и время окончания срока подачи заявок</span>'
        '<span class="section__info">20.12.2026 10:30 (МСК+2)</span>'
    ).encode()


def docs(name="scope.pdf", version=1, state="Действующая"):
    return (
        header()
        + _revision_block(
            version=version,
            state=state,
            published="06.12.2026 10:00",
            attachments=[(name, UID)],
        )
    ).encode()


def run(tmp_path, transport, **changes):
    tmp_path.chmod(0o700)
    kw = {
        "registry": REG,
        "edition": 1,
        "notice_sha256": sha(RAW),
        "inventory_plan_sha256": INV.plan_sha256,
        "independently_admitted_plan_sha256": prepare().plan_sha256,
        "independently_admitted_attempt_sha256": cur.admitted_attempt_digest(
            prepare(), tmp_path
        ),
        "private_stage": tmp_path,
        "transport": transport,
        "clock": lambda: NOW,
    }
    kw.update(changes)
    return cur.observe_candidate(RAW, **kw)


def test_exact_source_pass_and_no_replay(tmp_path):
    calls = []

    def transport(url):
        calls.append(url)
        return cur.PageResponse(
            200, url, "text/html", common() if len(calls) == 1 else docs()
        )

    out = run(tmp_path, transport)
    assert out["state"] == "PASS_CURRENT_PUBLIC_MATCH"
    assert out["documents"]["attachment_count"] == 1
    assert out["current_public_open_revision_observed"] is True
    assert not any(
        out[k] for k in ("eligibility_verified", "owner_go", "registration_authorized")
    )
    assert len(calls) == 2 and (tmp_path / "common.html").read_bytes() == common()
    with pytest.raises(FileExistsError):
        run(tmp_path, transport)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "raw",
    [
        common("Закупка отменена"),
        common(registry="0" * 19),
        common().replace(b"125,50", b"125,60"),
        common().replace(b"20.12.2026", b"21.12.2026"),
        common() + header().encode(),
        common().replace(
            b'<span class="cardMainInfo__state',
            b'<span hidden class="cardMainInfo__state',
        ),
    ],
)
def test_common_holds_before_documents(tmp_path, raw):
    calls = []

    def transport(url):
        calls.append(url)
        return cur.PageResponse(200, url, "text/html", raw)

    out = run(tmp_path, transport)
    assert out["state"] == "HOLD" and len(calls) == 1
    assert not (tmp_path / "documents.html").exists()


@pytest.mark.parametrize(
    "raw",
    [
        docs(name="changed.pdf"),
        docs(version=2),
        docs(state="Недействующая"),
        docs(state="Проект действующей"),
        docs().replace(b"06.12.2026", b"07.12.2026"),
        docs().replace(
            b"regNumber=0123456789012345678&versionNumber=1",
            b"regNumber=9999999999999999999&versionNumber=1",
        ),
    ],
)
def test_documents_mismatch_holds(tmp_path, raw):
    calls = []

    def transport(url):
        calls.append(url)
        return cur.PageResponse(
            200, url, "text/html", common() if len(calls) == 1 else raw
        )

    result = run(tmp_path, transport)
    assert result["state"] == "HOLD" and len(calls) == 2
    assert not result["eligibility_verified"]


@pytest.mark.parametrize(
    "status,final",
    [(403, None), (429, None), (302, None), (200, "https://evil.example/")],
)
def test_access_denial_no_second_request(tmp_path, status, final):
    calls = []

    def transport(url):
        calls.append(url)
        return cur.PageResponse(status, final or url, "text/html", common())

    out = run(tmp_path, transport)
    assert out["reason"] == "source_access_failed_or_redirected" and len(calls) == 1


def test_prepare_default_disabled_and_unadmitted_plan_no_calls(tmp_path):
    assert (
        cur.prepare_candidate(
            None,
            registry=None,
            edition=None,
            notice_sha256=None,
            inventory_plan_sha256=None,
        )
        is None
    )
    with pytest.raises(cur.CurrentSourceHold):
        run(
            tmp_path,
            lambda *_: pytest.fail("unadmitted"),
            independently_admitted_plan_sha256="f" * 64,
        )
    assert not list(tmp_path.iterdir())


def test_ordinary_transport_one_exact_direct_request(monkeypatch):
    response = Mock(status=200, headers={"Content-Type": "text/html"})
    response.geturl.return_value = prepare().common_url
    response.read.return_value = common()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    call = Mock(return_value=response)
    opener = Mock(return_value=SimpleNamespace(open=call))
    monkeypatch.setattr(cur, "create_urllib_opener", opener)
    assert cur.ordinary_direct_page(prepare().common_url).raw == common()
    opener.assert_called_once_with(
        prepare().common_url, follow_redirects=False, source_direct_connection=True
    )
    assert call.call_count == 1
    with pytest.raises(cur.CurrentSourceHold):
        cur.ordinary_direct_page("https://evil.example")
    assert call.call_count == 1


def test_attempt_pin_cannot_move_to_new_stage(tmp_path):
    one = tmp_path / "one"
    two = tmp_path / "two"
    one.mkdir(mode=0o700)
    two.mkdir(mode=0o700)
    pin = cur.admitted_attempt_digest(prepare(), one)
    with pytest.raises(cur.CurrentSourceHold, match="attempt_unadmitted"):
        run(
            two,
            lambda *_: pytest.fail("wrong stage"),
            independently_admitted_attempt_sha256=pin,
        )
    assert not list(two.iterdir())


@pytest.mark.parametrize(
    "markup",
    [
        '<div style="visibility: hidden !important">{}</div>',
        '<div style="content-visibility:hidden">{}</div>',
        '<div style="opacity: 0.00">{}</div>',
        "<noscript>{}</noscript>",
        "<div inert>{}</div>",
        '<div aria-hidden="TRUE">{}</div>',
        '<div class="d-none">{}</div>',
    ],
)
def test_hidden_open_status_is_not_current_evidence(tmp_path, markup):
    body = common().decode()
    hidden = markup.format(header())
    raw = body.replace(header(), hidden, 1).encode()
    calls = []

    def transport(url):
        calls.append(url)
        return cur.PageResponse(200, url, "text/html", raw)

    result = run(tmp_path, transport)
    assert result["state"] == "HOLD" and len(calls) == 1
    assert not result["current_public_open_revision_observed"]


@pytest.mark.parametrize("second_name", ["scope.pdf", "different.pdf"])
def test_duplicate_active_attachment_not_silently_deduped(tmp_path, second_name):
    raw = (
        header()
        + _revision_block(
            version=1,
            state="Действующая",
            published="06.12.2026 10:00",
            attachments=[("scope.pdf", UID), (second_name, UID)],
        )
    ).encode()
    calls = []

    def transport(url):
        calls.append(url)
        return cur.PageResponse(
            200, url, "text/html", common() if len(calls) == 1 else raw
        )

    out = run(tmp_path, transport)
    assert (
        out["state"] == "HOLD"
        and out["reason"] == "current_attachment_duplicate_or_identity_unbound"
    )
    assert len(calls) == 2 and not out["current_public_open_revision_observed"]
