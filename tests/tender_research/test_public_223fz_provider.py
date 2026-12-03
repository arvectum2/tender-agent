from __future__ import annotations

from unittest.mock import Mock

import pytest

from src.tender_research.providers.public_44fz_search import PublicSearchStatus
from src.tender_research.providers.public_223fz_search import (
    Public223FzSearchProvider,
    parse_223fz_detail,
    parse_223fz_search_results,
)


def _pair(label: str, value: str) -> str:
    return f'<div class="registry-entry__body-title">{label}</div><div class="registry-entry__body-value">{value}</div>'


def test_parse_223fz_normal_card_and_documents():
    body = '<div class="registry-entry">Реестровый номер 12345678901234567890' + _pair("Наименование закупки", "Кабель") + _pair("Заказчик", "АО Тест") + '<a href="/epz/order/notice/file/download.html?id=7">ТЗ.pdf</a></div>'
    item = parse_223fz_search_results(body)[0]
    assert item.registry_number == "12345678901234567890"
    assert item.law_type == "223fz"
    assert item.customer_name == "АО Тест"
    detail = parse_223fz_detail(body, "https://zakupki.gov.ru/notice/1", item.registry_number)
    assert detail.document_links == []
    assert detail.raw["requires_review"] is True
    assert "public_notice_guid_binding_unavailable" in detail.raw["review_reasons"]


def test_parse_223fz_missing_customer_fails_closed():
    body = "Реестровый номер 12345678901234567890" + _pair("Наименование закупки", "Кабель")
    detail = parse_223fz_detail(body, "https://zakupki.gov.ru/notice/1")
    assert detail.customer_name is None
    assert detail.raw["requires_review"] is True
    assert "customer_role_not_explicit" in detail.raw["review_reasons"]


def test_parse_223fz_ambiguous_revision_fails_closed():
    body = "Реестровый номер 12345678901234567890 Редакция 1 Редакция 2" + _pair("Заказчик", "АО Тест")
    detail = parse_223fz_detail(body, "https://zakupki.gov.ru/notice/1")
    assert detail.raw["requires_review"] is True
    assert "revision_state_ambiguous" in detail.raw["review_reasons"]


def test_223fz_provider_never_falls_back_without_detail_url():
    detail = Public223FzSearchProvider().fetch_detail(registry_number="12345678901234567890")
    assert detail.network_status == PublicSearchStatus.UNSUPPORTED_LAYOUT
    assert detail.law_type == "223fz"
    assert "no 44-FZ fallback" in (detail.error_message or "")


def test_unrecognized_223fz_html_must_not_be_reported_as_success():
    body = "<html><body>Иная вёрстка без явно обозначенных полей ЕИС</body></html>"
    detail = parse_223fz_detail(body, "https://example.org/unrecognized", "32616445866")
    assert detail.network_status == PublicSearchStatus.UNSUPPORTED_LAYOUT
    assert detail.raw["requires_review"] is True
    assert "unrecognized_223fz_detail_layout" in detail.raw["review_reasons"]


def test_223fz_document_navigation_is_not_a_download():
    body = (
        _pair("Заказчик", "АО Тест")
        + '<a href="/epz/order/notice/notice223/documents.html?purchaseNoticeNumber=123">Документы</a>'
        + '<a href="https://zakupki.gov.ru/223/filestore/public/1.0/download/fz223/file.html?uid=ABCD">ТЗ.docx</a>'
    )
    detail = parse_223fz_detail(body, "https://zakupki.gov.ru/epz/order/notice/notice223/documents.html", "123")
    assert detail.document_links == []
    assert detail.raw["requires_review"] is True


def test_real_eis_tooltip_with_embedded_html_yields_safe_file_extension():
    html = (
        _pair("Заказчик", "АО Тест")
        + '<a href="https://zakupki.gov.ru/223/filestore/public/1.0/download/fz223/file.html?uid=ABCDEF1234567890ABCDEF1234567890" '
        + """data-tooltip='<span class="custom-tooltiptext">26-004167 ЗД.zip</span>' >26-004167 ЗД</a>"""
    )
    html = _pair("Номер закупки", _NUMBER) + html
    detail = parse_223fz_detail(_scope(html), _DOCS, _NUMBER)
    assert len(detail.document_links) == 1
    assert detail.document_links[0].file_name == "26-004167 ЗД.zip"
    assert detail.document_links[0].raw["filename_from_official_tooltip"] is True


def test_223fz_file_anchor_plain_text_fallback_without_tooltip():
    html = _pair("Заказчик", "АО Тест") + (
        '<a href="/223/purchase/public/download/download.html?id=1234">Документ.pdf</a>'
    )
    html = _pair("Номер закупки", _NUMBER) + html
    detail = parse_223fz_detail(_scope(html), _DOCS, _NUMBER)
    assert [ref.file_name for ref in detail.document_links] == ["Документ.pdf"]


_NUMBER = "12345678901"
_GUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
_MODAL = ("https://zakupki.gov.ru/epz/order/notice/notice223/signview/listModal.html"
          f"?purchaseNoticeGuid={_GUID}&purchaseNoticeNumber={_NUMBER}")
_DOCS = ("https://zakupki.gov.ru/epz/order/notice/notice223/documents.html"
         f"?purchaseNoticeNumber={_NUMBER}&noticeGuid={_GUID}")
_FILE = "https://zakupki.gov.ru/223/filestore/public/1.0/download/fz223/file.html?uid=" + "a" * 32


def _scope(body):
    return '<section>' + _pair('GUID извещения', _GUID) + body + '</section>'


def test_signature_modal_is_resolved_to_number_guid_bound_documents(monkeypatch):
    body = _pair("Номер закупки", _NUMBER) + _pair("Заказчик", "АО Тест") + f'<a href="{_FILE}">ТЗ.pdf</a>'
    provider = Public223FzSearchProvider()
    fetch = Mock(return_value={"status": PublicSearchStatus.SUCCESS, "html": _scope(body)})
    monkeypatch.setattr(provider, "_fetch_page", fetch)
    detail = provider.fetch_detail(card_url=_MODAL, registry_number=_NUMBER)
    fetch.assert_called_once_with(_DOCS, follow_redirects=False)
    assert detail.network_status == PublicSearchStatus.SUCCESS
    assert detail.registry_number == _NUMBER
    assert detail.card_url == _DOCS
    assert detail.raw["requires_review"] is True
    assert len(detail.document_links) == 1
    assert detail.document_links[0].raw["revision_review_required"] is True


@pytest.mark.parametrize("url", [
    _MODAL.replace(_NUMBER, "12345678902"),
    _MODAL.replace(_GUID, "unknown"),
    _MODAL.replace("zakupki.gov.ru", "evil.example"),
    _MODAL.replace("https://", "http://"),
    _MODAL.replace("zakupki.gov.ru", "zakupki.gov.ru:bad"),
    _MODAL + "&noticeGuid=" + _GUID,
    _MODAL + "&purchaseNoticeNumber=",
    _MODAL + "&regNumber=" + _NUMBER,
])
def test_signature_modal_unbound_rejected_before_network(monkeypatch, url):
    provider = Public223FzSearchProvider()
    fetch = Mock()
    monkeypatch.setattr(provider, "_fetch_page", fetch)
    detail = provider.fetch_detail(card_url=url, registry_number=_NUMBER)
    fetch.assert_not_called()
    assert detail.network_status == PublicSearchStatus.UNSUPPORTED_LAYOUT
    assert detail.document_links == []


def test_signature_modal_wrong_page_identity_rejected(monkeypatch):
    provider = Public223FzSearchProvider()
    fetch = Mock(return_value={"status": PublicSearchStatus.SUCCESS, "html": f'<a href="{_FILE}">ТЗ.pdf</a>'})
    monkeypatch.setattr(provider, "_fetch_page", fetch)
    detail = provider.fetch_detail(card_url=_MODAL, registry_number=_NUMBER)
    assert detail.network_status == PublicSearchStatus.UNSUPPORTED_LAYOUT
    assert detail.document_links == []


def test_223_search_preserves_literal_notice_guid_query():
    url = _MODAL.replace("purchaseNoticeGuid", "noticeGuid")
    fragment = f'<div class="registry-entry">Реестровый номер {_NUMBER}<a href="{url}">Подпись</a></div>'
    assert parse_223fz_search_results(fragment)[0].card_url == url


def test_bound_documents_filter_unofficial_and_ambiguous_links(monkeypatch):
    provider = Public223FzSearchProvider()
    body = _pair("Заказчик", "АО Тест") + _pair("Номер закупки", _NUMBER) + f'<a href="{_FILE}">ТЗ.pdf</a>'
    body += f'<a href="{_FILE.replace("zakupki.gov.ru", "evil.example")}">Подмена.pdf</a>'
    body += '<a href="https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=' + 'a' * 32 + '">44.pdf</a>'
    fetch = Mock(return_value={"status": PublicSearchStatus.SUCCESS, "html": _scope(body)})
    monkeypatch.setattr(provider, "_fetch_page", fetch)
    detail = provider.fetch_detail(card_url=_DOCS, registry_number=_NUMBER)
    assert [link.url for link in detail.document_links] == [_FILE]
    assert detail.raw["requires_review"] is True
    fetch.return_value["html"] += " Редакция 1 Редакция 2"
    assert provider.fetch_detail(card_url=_MODAL, registry_number=_NUMBER).document_links == []


def test_bound_notice_redirect_rejected_before_following(monkeypatch):
    from urllib.error import HTTPError

    from src.tender_research.providers import public_44fz_search as transport
    provider = Public223FzSearchProvider()
    opener = Mock()
    opener.open.side_effect = HTTPError(_DOCS, 302, "Found", {}, None)
    factory = Mock(return_value=opener)
    monkeypatch.setattr(transport, "create_urllib_opener", factory)
    detail = provider.fetch_detail(card_url=_MODAL, registry_number=_NUMBER)
    factory.assert_called_once()
    assert factory.call_args.args == (_DOCS,)
    assert factory.call_args.kwargs["follow_redirects"] is False
    assert opener.open.call_count == 1
    assert detail.network_status != PublicSearchStatus.SUCCESS
    assert not detail.document_links


@pytest.mark.parametrize('first,second', [('one.pdf','two.7z'),('two.7z','one.pdf'),('one.pdf','other.pdf')])
def test_bound_notice_conflicting_duplicate_filename_blocks_inventory(monkeypatch,first,second):
    body = _pair("Номер закупки", _NUMBER) + _pair('Заказчик','АО Тест') + f'<a href="{_FILE}">{first}</a><a href="{_FILE}">{second}</a><a href="{_FILE}">{first}</a>'
    body += '<a href="'+_FILE.replace('a'*32,'b'*32)+'">unrelated.pdf</a>'
    provider=Public223FzSearchProvider()
    monkeypatch.setattr(provider,'_fetch_page',lambda *a,**kw:{'status':PublicSearchStatus.SUCCESS,'html':_scope(body)})
    detail=provider.fetch_detail(card_url=_DOCS,registry_number=_NUMBER)
    assert detail.raw['requires_review'] is True
    assert 'conflicting_public_223_attachment_names' in detail.raw['review_reasons']
    assert detail.document_links==[]


def test_bound_notice_duplicate_same_tooltip_keeps_single_link():
    body=_pair("Номер закупки", _NUMBER)+f'<a href="{_FILE}" data-tooltip="one.pdf">Download</a><a href="{_FILE}" data-tooltip="one.pdf">one.pdf</a>'
    detail=parse_223fz_detail(_scope(body),_DOCS,_NUMBER)
    assert [x.file_name for x in detail.document_links]==['one.pdf']
    assert 'conflicting_public_223_attachment_names' not in detail.raw['review_reasons']


@pytest.mark.parametrize('url',[_DOCS,_MODAL,_DOCS.replace('documents.html','common-info.html')])
def test_guid_route_without_separate_registry_is_strict(monkeypatch,url):
    fetch=Mock(return_value={'status':PublicSearchStatus.SUCCESS,'html':_scope(_pair('Номер закупки',_NUMBER)+_pair('Заказчик','АО Тест')+f'<a href="{_FILE}">one.pdf</a>')})
    provider=Public223FzSearchProvider();monkeypatch.setattr(provider,'_fetch_page',fetch)
    detail=provider.fetch_detail(card_url=url)
    fetch.assert_called_once_with(_DOCS,follow_redirects=False)
    assert detail.registry_number==_NUMBER and detail.raw['requires_review'] is True
    assert detail.document_links[0].raw['revision_review_required'] is True


@pytest.mark.parametrize('url',[_DOCS.split('&')[0],_DOCS.replace(_GUID,''),_DOCS+'&regNumber='+_NUMBER,_DOCS.replace('https:','http:'),_DOCS.replace('documents.html','common-info.html').replace(_GUID,'bad')])
def test_incomplete_guid_route_refused_without_registry(monkeypatch,url):
    provider=Public223FzSearchProvider();fetch=Mock(return_value={'status':PublicSearchStatus.NETWORK_ERROR});monkeypatch.setattr(provider,'_fetch_page',fetch)
    detail=provider.fetch_detail(card_url=url)
    fetch.assert_not_called();assert not detail.document_links


@pytest.mark.parametrize('alias',[_FILE.replace('zakupki.gov.ru','zakupki.gov.ru:443'),_FILE.replace('uid=a','uid=%61'),_FILE.replace('a'*32,'A'*32)])
def test_equivalent_official_file_urls_conflicting_names_refused(alias):
    body=_pair("Номер закупки", _NUMBER)+_pair('Заказчик','АО Тест')+f'<a href="{_FILE}">one.pdf</a><a href="{alias}">two.7z</a>'
    detail=parse_223fz_detail(_scope(body),_DOCS,_NUMBER)
    assert not detail.document_links and 'conflicting_public_223_attachment_names' in detail.raw['review_reasons']


def test_equivalent_file_urls_same_name_keep_first_observed_url():
    alias=_FILE.replace('zakupki.gov.ru','zakupki.gov.ru:443')
    body=_pair("Номер закупки", _NUMBER)+_pair('Заказчик','АО Тест')+f'<a href="{alias}">one.pdf</a><a href="{_FILE}">one.pdf</a>'
    detail=parse_223fz_detail(_scope(body),_DOCS,_NUMBER)
    assert [x.url for x in detail.document_links]==[alias]


@pytest.mark.parametrize('identity', [
    '<!-- '+_pair('Номер закупки',_NUMBER)+' -->',
    '<script>var template = '+repr(_pair('Номер закупки',_NUMBER))+';</script>',
    '<a href="?regNumber='+_NUMBER+'">'+_NUMBER+'</a>',
    _pair('Номер закупки','12345678902')+_pair('Номер закупки',_NUMBER),
    '<div hidden>'+_pair('Номер закупки',_NUMBER)+'</div>',
    _pair('Номер закупки',_NUMBER)+_pair('GUID извещения','11111111-2222-3333-4444-555555555555'),
])
def test_bound_notice_weak_or_conflicting_identity_is_metadata_only(monkeypatch,identity):
    provider=Public223FzSearchProvider()
    body=identity+_pair('Заказчик','АО Тест')+f'<a href="{_FILE}">one.pdf</a>'
    monkeypatch.setattr(provider,'_fetch_page',Mock(return_value={'status':'success','html':body}))
    detail=provider.fetch_detail(card_url=_DOCS)
    assert detail.raw['requires_review'] is True
    assert not detail.document_links
    assert detail.network_status==PublicSearchStatus.UNSUPPORTED_LAYOUT


def test_bound_notice_structured_guid_matches_without_revision_authority(monkeypatch):
    body=_pair('Номер закупки',_NUMBER)+_pair('GUID извещения',_GUID)+_pair('Заказчик','АО Тест')+f'<a href="{_FILE}">one.pdf</a>'
    provider=Public223FzSearchProvider()
    monkeypatch.setattr(provider,'_fetch_page',Mock(return_value={'status':'success','html':'<section>'+body+'</section>'}))
    detail=provider.fetch_detail(card_url=_DOCS)
    assert detail.raw['response_number_structurally_matched'] is True
    assert detail.raw['response_guid_observed'] is True
    assert detail.raw['active_revision_verified'] is False and detail.raw['requires_review'] is True
    assert detail.document_links[0].raw['revision_review_required'] is True


@pytest.mark.parametrize("url", [
    _DOCS.replace("/epz/order/notice/notice223/", "/223/purchase/public/purchase/info/"),
    "https://evil.example/223/card/1",
    "https://zakupki.gov.ru/223/card/1",
    "https://zakupki.gov.ru/epz/order/notice/notice223/common-info.html?regNumber=" + _NUMBER + "&regNumber=" + _NUMBER,
])
def test_unsupported_223_legacy_routes_never_fetch(monkeypatch, url):
    provider = Public223FzSearchProvider()
    fetch = Mock()
    monkeypatch.setattr(provider, "_fetch_page", fetch)
    detail = provider.fetch_detail(card_url=url, registry_number=_NUMBER)
    fetch.assert_not_called()
    assert detail.document_links == [] and detail.raw["requires_review"] is True


@pytest.mark.parametrize("path", ["/epz/order/notice/notice223/", "/223/purchase/public/purchase/info/"])
def test_common_info_is_metadata_only_even_with_file_anchor(monkeypatch, path):
    provider = Public223FzSearchProvider()
    url = "https://zakupki.gov.ru" + path + "common-info.html?regNumber=" + _NUMBER
    body = _pair("Заказчик", "АО Тест") + _pair("Номер закупки", _NUMBER) + f'<a href="{_FILE}">file.pdf</a>'
    fetch = Mock(return_value={"status": PublicSearchStatus.SUCCESS, "html": body})
    monkeypatch.setattr(provider, "_fetch_page", fetch)
    detail = provider.fetch_detail(card_url=url, registry_number=_NUMBER)
    fetch.assert_called_once_with(url, follow_redirects=False)
    assert detail.document_links == [] and detail.raw["requires_review"] is True


@pytest.mark.parametrize("kind", ["missing_guid", "other_container", "template", "hidden", "nav", "separate_guid", "root"])
def test_attachment_scope_requires_same_explicit_container(kind):
    number = _pair("Номер закупки", _NUMBER)
    guid = _pair("GUID извещения", _GUID)
    anchor = f'<a href="{_FILE}">file.pdf</a>'
    body = {
        "missing_guid": '<section>'+number+anchor+'</section>',
        "other_container": '<section>'+number+guid+'</section><div>'+anchor+'</div>',
        "template": '<section>'+number+guid+'<template>'+anchor+'</template></section>',
        "hidden": '<section>'+number+guid+'<div hidden>'+anchor+'</div></section>',
        "nav": '<section>'+number+guid+'<nav>'+anchor+'</nav></section>',
        "separate_guid": '<section>'+number+anchor+'</section><div>'+guid+'</div>',
        "root": number+guid+anchor,
    }[kind]
    detail = parse_223fz_detail(body, _DOCS, _NUMBER)
    assert not detail.document_links and detail.raw["requires_review"] is True


@pytest.mark.parametrize('outside', [False, True])
def test_nested_official_anchor_refuses_entire_inventory(outside):
    number = _pair('Номер закупки',_NUMBER)
    guid = _pair('GUID извещения',_GUID)
    plain = f'<a href="{_FILE}">A.pdf</a>'
    nested = f'<a href="{_FILE.replace("a"*32,"b"*32)}"><span>B.pdf</span></a>'
    body = '<section>'+number+guid+plain+(nested if not outside else '')+'</section>'
    if outside:
        body += '<div>'+nested+'</div>'
    detail = parse_223fz_detail(body,_DOCS,_NUMBER)
    assert not detail.document_links
    assert detail.raw['attachment_scope_structurally_observed'] is False
    assert detail.raw['requires_review'] is True
