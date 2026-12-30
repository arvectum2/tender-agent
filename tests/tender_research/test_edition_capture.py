"""Disabled internal receipt receiver on one existing prepared transport call."""
import ssl
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from test_daily_document_recovery import package
from test_dtr_eis_access_failure import opener

from src.modules.daily_tender_run import document_recovery
from src.tender_research.edition_capture import prepare_capture
from src.tender_research.edition_links import qualify_reuse, sha
from src.tender_research.eis_access import AccessFailure
from src.tender_research.providers.public_44fz_search import PublicSearchStatus

REG = "0123456789012345678"
CARD = f"https://zakupki.gov.ru/epz/order/notice/ea20/view/common-info.html?regNumber={REG}"
PAGE = CARD.replace("common-info", "documents")
CONFIG = SimpleNamespace(document_download_max_size_mb=1)


def scope():
    from tests.tender_research.test_public_detail_documents import (
        DETAIL_HTML,
        FakeProvider,
        _revision_block,
    )
    page = _revision_block(version=2, state="Действующая", published="02.11.2026 10:00",
                           attachments=[("new.docx", "SYNTHETIC")])
    provider = FakeProvider({
        CARD: {"status":PublicSearchStatus.SUCCESS, "html":DETAIL_HTML},
        PAGE: {"status":PublicSearchStatus.SUCCESS, "html":page},
    })
    detail = provider.fetch_detail(card_url=CARD,registry_number=REG)
    tender = SimpleNamespace(id="one",source="eis",law_type="44fz",registry_number=REG)
    link = detail.document_links[0]
    doc = SimpleNamespace(tender_id=tender.id,source_document_id=link.raw["uid"],
                          file_url=link.url,file_name=link.file_name)
    return tender,detail,doc,sha(page.encode())


def candidate():
    tender,detail,doc,pin = scope()
    return prepare_capture(tender,detail,doc,held_page_sha256=pin,maximum_original_bytes=1024*1024,enabled=True)


def test_disabled_never_needs_scope():
    assert prepare_capture(None,None,None,held_page_sha256="",maximum_original_bytes=0) is None


def test_single_existing_direct_download_produces_qualified_receipt(monkeypatch):
    capture = candidate()
    content = package()
    call,_ = opener(monkeypatch,data=content,final=capture.request_url)
    monkeypatch.setattr(document_recovery,"create_urllib_context",lambda _: (ssl.create_default_context(),True))
    body = document_recovery.fetch_docx(capture.request_url,CONFIG,capture=capture)
    assert body == content and call.call_count == 1
    e = capture.result
    result = qualify_reuse(evidence=e,tender_id="one",maximum_original_bytes=1024*1024)
    assert result["original_sha256"] == sha(content)
    assert result["observation"]["edition"]["revision"] == 2
    with pytest.raises(ValueError,match="unbound prepared capture"):
        document_recovery.fetch_docx(capture.request_url,CONFIG,capture=capture)
    assert call.call_count == 1


@pytest.mark.parametrize("wrong",["proxy","different_final","failed_body","scope","page_pin"])
def test_incomplete_or_unbound_does_not_create_receipt(monkeypatch,wrong):
    tender,detail,doc,pin = scope()
    if wrong=="scope":
        doc.source_document_id="OTHER"
    if wrong in {"scope","page_pin"}:
        with pytest.raises(ValueError):
            prepare_capture(tender,detail,doc,held_page_sha256=(pin if wrong=="scope" else "a"*64),
                            maximum_original_bytes=1024*1024,enabled=True)
        return
    capture=candidate()
    call,_ = opener(monkeypatch,data=(b"invalid" if wrong=="failed_body" else package()),
                    final=(capture.request_url+"-OTHER" if wrong=="different_final" else capture.request_url))
    monkeypatch.setattr(document_recovery,"create_urllib_context",
                        lambda _: (ssl.create_default_context(),wrong!="proxy"))
    with pytest.raises(AccessFailure):
        document_recovery.fetch_docx(capture.request_url,CONFIG,capture=capture)
    assert capture.result is None
    assert call.call_count == (0 if wrong=="proxy" else 1)


def test_strict_redirect_receiver_refuses_to_follow():
    handler=document_recovery.OfficialRedirect(reject=True)
    assert handler.redirect_request(Mock(),Mock(),302,Mock(),{},PAGE) is None


def test_concurrent_callbacks_only_one_qualifies(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import UTC, datetime
    from threading import Event

    from src.tender_research import edition_capture
    capture = candidate()
    entered = Event()
    release = Event()
    calls = []
    real_qualify = edition_capture.qualify_reuse

    def paused_qualify(**kwargs):
        calls.append(kwargs["evidence"].attachment_bytes)
        entered.set()
        assert release.wait(5)
        return real_qualify(**kwargs)

    monkeypatch.setattr(edition_capture, "qualify_reuse", paused_qualify)
    def callback(raw):
        capture.observe_verified_direct(final_url=capture.request_url, content=raw,
                                        observed_at=datetime.now(UTC))
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(callback, package())
        try:
            assert entered.wait(5)
            second = pool.submit(callback, package() + b"second")
            with pytest.raises(ValueError, match="repeated"):
                second.result(timeout=5)
        finally:
            release.set()
        first.result(timeout=5)
    assert len(calls) == 1 and capture.result.attachment_bytes == calls[0]


def test_concurrent_transport_reservation_prevents_second_mock_request(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    capture = candidate()
    content = package()
    call, _ = opener(monkeypatch, data=content, final=capture.request_url)
    entered = Event()
    release = Event()
    def context(_):
        entered.set()
        assert release.wait(5)
        return ssl.create_default_context(), True
    monkeypatch.setattr(document_recovery, "create_urllib_context", context)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(document_recovery.fetch_docx, capture.request_url, CONFIG, capture=capture)
        try:
            assert entered.wait(5)
            second = pool.submit(document_recovery.fetch_docx, capture.request_url, CONFIG, capture=capture)
            with pytest.raises(ValueError, match="unbound prepared capture"):
                second.result(timeout=5)
            assert call.call_count == 0
        finally:
            release.set()
        assert first.result(timeout=5) == content
    assert call.call_count == 1 and capture.result is not None


def test_failed_transport_reservation_not_replayable(monkeypatch):
    from datetime import UTC, datetime
    capture = candidate()
    call, _ = opener(monkeypatch, data=b"invalid", final=capture.request_url)
    monkeypatch.setattr(document_recovery, "create_urllib_context",
                        lambda _: (ssl.create_default_context(), True))
    with pytest.raises(AccessFailure):
        document_recovery.fetch_docx(capture.request_url, CONFIG, capture=capture)
    assert capture.result is None and capture.attempted is True and capture._reservation is None
    with pytest.raises(ValueError, match="unbound prepared capture"):
        document_recovery.fetch_docx(capture.request_url, CONFIG, capture=capture)
    with pytest.raises(ValueError, match="repeated"):
        capture.observe_verified_direct(final_url=capture.request_url, content=package(),
                                        observed_at=datetime.now(UTC))
    assert call.call_count == 1


def test_reserved_capture_rejects_foreign_or_reused_token():
    from datetime import UTC, datetime
    capture = candidate()
    token = capture.reserve_transport(capture.request_url)
    def callback(reservation):
        capture.observe_verified_direct(final_url=capture.request_url, content=package(),
                                        observed_at=datetime.now(UTC), reservation=reservation)
    with pytest.raises(ValueError, match="repeated"):
        callback(object())
    with pytest.raises(ValueError, match="repeated"):
        callback(None)
    callback(token)
    with pytest.raises(ValueError, match="repeated"):
        callback(token)
