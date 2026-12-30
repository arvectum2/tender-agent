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
