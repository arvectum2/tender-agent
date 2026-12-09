"""Synthetic public EIS boundary regressions; no actual browser or network."""

import hashlib
import io
import json
import ssl
import sys
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from urllib.error import HTTPError, URLError

import pytest

from src.modules.tender_operator_agent_demo import procurement_discovery as discovery
from src.modules.tender_operator_agent_demo import public_44fz_parser as parser
from src.tender_research import document_store
from src.tender_research.browser import playwright_fetcher as browser
from src.tender_research.eis_access import AccessReason, attachment_reason, observe
from src.tender_research.providers import public_44fz_search as provider
from src.tender_research.providers.public_223fz_search import Public223FzSearchProvider

URL = "https://zakupki.gov.ru/epz/order/extendedsearch/results.html?fz44=on"
SECRET = "synthetic-secret-not-for-diagnostics"
ZERO = '<div class="search-results__total">0 записей</div><div class="search-registry-entrys-block"></div><p class="noRecords">Поиск не дал результатов</p>'
CARD = '<a href="/epz/order/notice/ea44/view/common-info.html?regNumber=0888200000224000038">0888200000224000038</a>'
CHALLENGE = (
    '<html><title>Anubis</title><script id="anubis_challenge">'
    + SECRET
    + "</script><h1>Проверяем, что вы не робот</h1>"
    + ZERO
    + CARD
    + "</html>"
)


class Response(io.BytesIO):
    status = 200

    def __init__(self, body):
        super().__init__(body)
        self.headers = {}


def opener(monkeypatch, *values):
    responses = iter(values)

    def respond(*a, **kw):
        v = next(responses)
        if isinstance(v, Exception):
            raise v
        return Response(v)

    call = Mock(side_effect=respond)
    monkeypatch.setattr(
        provider,
        "create_urllib_context",
        lambda _: (ssl.create_default_context(), False),
    )
    monkeypatch.setattr(provider, "build_opener", lambda *_: SimpleNamespace(open=call))
    return call


@pytest.mark.parametrize(
    "body",
    [
        CHALLENGE,
        "<h1>Проверяем, что <b>вы</b> не робот</h1>" + ZERO,
        '<script src="/.within.website/x/cmd/anubis/main.js"></script>' + CARD,
    ],
)
def test_anubis_precedes_zero_and_cards(monkeypatch, body):
    call = opener(monkeypatch, body.encode())
    out = provider.Public44FzSearchProvider().search(query="test")
    assert (
        out.status == "blocked"
        and not out.items
        and out.access_failure["reason"] == "anubis_challenge"
    )
    assert (
        out.access_failure["body_sha256"] == hashlib.sha256(body.encode()).hexdigest()
    )
    assert out.access_failure["absence_proven"] is False
    assert SECRET not in json.dumps(out.access_failure)
    assert call.call_count == 1
    assert parser.classify_public_search_response(body) == "captcha_or_blocked"
    assert provider.parse_44fz_search_results(body) == []


@pytest.mark.parametrize(
    "code,reason", [(403, "http_403"), (429, "http_429"), (503, "http_503")]
)
def test_status_stops_no_browser_or_retry(monkeypatch, code, reason):
    call = opener(
        monkeypatch, HTTPError(URL, code, SECRET, {"Retry-After": "120"}, None)
    )
    monkeypatch.setattr(
        parser, "_get_provider", lambda: provider.Public44FzSearchProvider()
    )
    monkeypatch.setenv("ARVECTUM_EIS_PLAYWRIGHT_PYTHON", "/synthetic/python")
    fallback = Mock(side_effect=AssertionError("browser forbidden after refusal"))
    monkeypatch.setattr(parser, "fetch_eis_browser", fallback)
    result = parser.fetch_public_44fz_search_page(URL)
    e = result["access_failure"]
    assert (
        e["reason"] == reason and e["http_status"] == code and e["retry_not_before_utc"]
    )
    assert (
        datetime.fromisoformat(e["retry_not_before_utc"])
        - datetime.fromisoformat(e["observed_at_utc"])
    ).total_seconds() == 120
    assert SECRET not in json.dumps(result) and result["html"] is None
    assert call.call_count == 1
    fallback.assert_not_called()


@pytest.mark.parametrize(
    "exc,reason",
    [
        (
            URLError(
                ssl.SSLCertVerificationError("certificate verify failed " + SECRET)
            ),
            "tls_error",
        ),
        (TimeoutError(SECRET), "timeout"),
    ],
)
def test_typed_transport_errors_redacted(monkeypatch, exc, reason):
    call = opener(monkeypatch, exc)
    result = provider.Public44FzSearchProvider()._fetch_page(URL)
    assert result["access_failure"]["reason"] == reason and SECRET not in json.dumps(
        result
    )
    assert call.call_count == 1


def test_blank_unknown_and_verified_zero(monkeypatch):
    opener(monkeypatch, b"", "<html>Найдено закупок</html>".encode(), ZERO.encode())
    p = provider.Public44FzSearchProvider()
    assert p.search(query="x").status == "parse_error"
    assert p.search(query="x").status == "parse_error"
    assert p.search(query="x").status == "empty"
    assert parser.classify_public_search_response(ZERO) == "empty_results"
    assert (
        parser.classify_public_search_response(
            ZERO + """<a onclick="downloadCsv('q', '10')">csv</a>"""
        )
        != "empty_results"
    )


def test_card_and_inventory_challenge(monkeypatch):
    call = opener(monkeypatch, CHALLENGE.encode())
    d = provider.Public44FzSearchProvider().fetch_detail(
        registry_number="0888200000224000038"
    )
    assert d.network_status == "blocked" and d.raw["access_failure"]["stage"] == "card"
    assert call.call_count == 1 and not d.document_links
    call = opener(monkeypatch, "<html>Закупка</html>".encode(), CHALLENGE.encode())
    d = provider.Public44FzSearchProvider().fetch_detail(
        registry_number="0888200000224000038"
    )
    assert (
        d.raw["documents_fetch_status"] == "blocked"
        and d.raw["documents_access_failure"]["stage"] == "inventory"
    )
    assert not d.document_links and call.call_count == 2


def test_223_inherits_block_without_empty(monkeypatch):
    call = opener(monkeypatch, CHALLENGE.encode())
    result = Public223FzSearchProvider().search(query="test")
    assert (
        result.status == "blocked"
        and result.access_failure["reason"] == "anubis_challenge"
        and call.call_count == 1
    )


def test_broken_page_after_filter_is_not_empty(monkeypatch):
    e = observe(
        AccessReason.HTTP_429, channel="public_http", stage="search", status=429
    )
    fetch = Mock(
        side_effect=[
            {
                "status": "parsed",
                "html": """<a onclick="downloadCsv('q', '100')">csv</a>""",
            },
            {"status": "blocked", "html": None, "access_failure": e},
        ]
    )
    monkeypatch.setattr(discovery, "fetch_public_44fz_search_page", fetch)
    monkeypatch.setattr(
        discovery,
        "parse_44fz_search_results",
        lambda _: [
            {
                "title": "synthetic",
                "reestr_number": "0888200000224000038",
                "procedure_type": "Запрос котировок",
                "initial_price": 100,
                "warnings": [],
            }
        ],
    )
    result = discovery.search_public_44fz(
        "test",
        procedure_type="Электронный аукцион",
        apply_supplier_relevance=False,
        max_results=2,
    )
    assert (
        result["outcome"] == "source_unavailable"
        and result["access_failure"] == e
        and not result["source_coverage_complete"]
    )
    assert fetch.call_count == 2


def test_playwright_challenge_no_html_or_screenshot(monkeypatch):
    page = Mock()
    page.goto.return_value = SimpleNamespace(status=200)
    page.content.return_value = CHALLENGE
    page.url = URL
    b = Mock()
    b.new_context.return_value.new_page.return_value = page
    manager = MagicMock()
    manager.__enter__.return_value.chromium.launch.return_value = b
    monkeypatch.setitem(sys.modules, "playwright", SimpleNamespace())
    monkeypatch.setitem(
        sys.modules,
        "playwright.sync_api",
        SimpleNamespace(sync_playwright=lambda: manager),
    )
    monkeypatch.setattr(browser, "is_private_url", lambda _: False)
    result = browser.PlaywrightFetcher(save_screenshots=True).fetch(URL)
    assert (
        result.status == "blocked"
        and result.access_failure["reason"] == "anubis_challenge"
    )
    assert result.html is None and result.extracted_text is None
    page.screenshot.assert_not_called()
    b.close.assert_called_once()


def test_attachment_challenge_stops_remaining_documents(monkeypatch, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from src.shared.db.base import Base
    from src.tender_research.repository import TenderRepository

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        r = TenderRepository(s)
        t = r.upsert_tender(
            {
                "source": "eis",
                "external_id": "123",
                "registry_number": "123",
                "title": "synthetic",
            }
        )
        for i in (1, 2):
            r.upsert_document(
                {
                    "tender_id": t.id,
                    "source_document_id": str(i),
                    "file_name": f"{i}.pdf",
                    "file_url": URL + str(i),
                    "download_status": "pending",
                }
            )
        s.flush()
        call = Mock(return_value=Response(CHALLENGE.encode()))
        monkeypatch.setattr(
            document_store, "_build_url_opener", lambda *_: SimpleNamespace(open=call)
        )
        result = document_store.download_tender_documents(
            r,
            t,
            SimpleNamespace(data_dir=str(tmp_path), document_download_max_size_mb=1),
        )
        assert result == {"downloaded": 0, "failed": 1} and call.call_count == 1
        assert sorted(d.download_status for d in t.documents) == ["failed", "pending"]
        d = next(d for d in t.documents if d.download_status == "failed")
        assert (
            json.loads(d.error_message.removeprefix("EIS_ACCESS "))["reason"]
            == "anubis_challenge"
        )
        assert SECRET not in d.error_message and not list(tmp_path.rglob("*.pdf"))
    assert attachment_reason(b"<html>unexpected</html>") == AccessReason.UNEXPECTED_HTML


@pytest.mark.parametrize(
    "body",
    [
        "<!--" + ZERO + "-->",
        "<template>" + ZERO + "</template>",
        "<div hidden>" + ZERO + "</div>",
        '<div style="display: none">' + ZERO + "</div>",
        '<script type="text/plain">' + ZERO + "</script>",
        ZERO + "<div>captcha</div>",
        ZERO + "<p>включите javascript</p>",
    ],
)
def test_false_zero_not_empty(monkeypatch, body):
    from src.tender_research.eis_access import explicit_zero_html

    assert not explicit_zero_html(body)
    call = opener(monkeypatch, body.encode())
    result = provider.Public44FzSearchProvider().search(query="synthetic")
    assert result.status != "empty"
    assert parser.classify_public_search_response(body) != "empty_results"
    assert call.call_count == 1


@pytest.mark.parametrize(
    "payload",
    [
        b"<!-- server error --><html>Access denied</html>",
        b'<?xml version="1.0"?><html>Access denied</html>',
        b"<div>Verify you are human</div>",
        b"not a PDF",
        b"PK\x03\x04wrong-format",
    ],
)
def test_no_invalid_pdf_published(monkeypatch, tmp_path, payload):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from src.shared.db.base import Base
    from src.tender_research.repository import TenderRepository

    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        repo = TenderRepository(session)
        tender = repo.upsert_tender(
            {
                "source": "eis",
                "external_id": "123",
                "registry_number": "123",
                "title": "synthetic",
            }
        )
        for i in (1, 2):
            repo.upsert_document(
                {
                    "tender_id": tender.id,
                    "source_document_id": str(i),
                    "file_name": f"{i}.pdf",
                    "file_url": URL + str(i),
                    "download_status": "pending",
                }
            )
        session.flush()
        response = Response(payload)
        response.headers = {"Content-Type": "application/octet-stream"}
        call = Mock(return_value=response)
        monkeypatch.setattr(
            document_store, "_build_url_opener", lambda *_: SimpleNamespace(open=call)
        )
        result = document_store.download_tender_documents(
            repo,
            tender,
            SimpleNamespace(data_dir=str(tmp_path), document_download_max_size_mb=1),
        )
        assert result == {"downloaded": 0, "failed": 1}
        assert call.call_count == 1
        assert sorted(d.download_status for d in tender.documents) == [
            "failed",
            "pending",
        ]
        assert not list(tmp_path.rglob("*.pdf"))
    engine.dispose()


@pytest.mark.parametrize(
    "name,payload",
    [
        ("ok.pdf", b"%PDF-1.7\nfixture"),
        ("ok.docx", b"PK\x03\x04fixture"),
        ("ok.doc", bytes.fromhex("d0cf11e0a1b11ae1") + b"fixture"),
        ("ok.rar", b"Rar!\x1a\x07\x00fixture"),
        ("ok.7z", b"7z\xbc\xaf\x27\x1cfixture"),
    ],
)
def test_known_signature_gate_preserves_recognized_prefix(name, payload):
    assert (
        attachment_reason(payload, "application/octet-stream", file_name=name) is None
    )


def test_unknown_format_needs_exact_pin():
    payload = b"synthetic unknown bytes"
    assert (
        attachment_reason(payload, file_name="file.unknown")
        == AccessReason.UNVERIFIED_FORMAT
    )
    assert (
        attachment_reason(
            payload,
            file_name="file.unknown",
            pinned_sha256=hashlib.sha256(payload).hexdigest(),
        )
        is None
    )
    assert (
        attachment_reason(
            b"<html>blocked</html>",
            file_name="file.unknown",
            pinned_sha256=hashlib.sha256(b"<html>blocked</html>").hexdigest(),
        )
        == AccessReason.UNEXPECTED_HTML
    )


@pytest.mark.parametrize(
    "body",
    [
        ZERO + "<a onclick=\"downloadCsv('q', 10)\">csv</a>",
        ZERO + '<div class="search-results__total extra">10 записей</div>',
        "<details><summary>More</summary>" + ZERO + "</details>",
        "<select>" + ZERO + "</select>",
        '<style>.hidden{display:none}</style><div class="hidden">' + ZERO + "</div>",
        ZERO + "<a onclick=\"downloadCsv('q', unknownCount)\">csv</a>",
        ZERO
        + "<a onclick=\"downloadCsv('q', '0')\">csv</a><a onclick=\"downloadCsv('q', 10)\">csv</a>",
    ],
)
def test_ambiguous_zero_additional_regression(monkeypatch, body):
    from src.tender_research.eis_access import explicit_zero_html

    assert not explicit_zero_html(body)
    call = opener(monkeypatch, body.encode())
    result = provider.Public44FzSearchProvider().search(query="synthetic")
    assert result.status != "empty"
    assert parser.classify_public_search_response(body) != "empty_results"
    assert call.call_count == 1


@pytest.mark.parametrize(
    "suffix",
    [
        "",
        "<a onclick=\"downloadCsv('q', 0)\">csv</a>",
        "<a onclick=\"downloadCsv('q', '0')\">csv</a>",
    ],
)
def test_zero_count_positive_control(monkeypatch, suffix):
    body = ZERO + suffix
    call = opener(monkeypatch, body.encode())
    assert (
        provider.Public44FzSearchProvider().search(query="synthetic").status == "empty"
    )
    assert parser.classify_public_search_response(body) == "empty_results"
    assert call.call_count == 1


@pytest.mark.parametrize(
    "body,expected_empty",
    [
        (ZERO + "<button onclick=\"download&#67;sv('q', 37)\">csv</button>", False),
        (ZERO + "<button onclick=\"download&#x43;sv('q', 37)\">csv</button>", False),
        (ZERO + "<button onclick=\"downloadCsv('q', &#51;&#55;)\">csv</button>", False),
        (
            ZERO
            + "<button onclick=\"download&#67;sv('q', &apos;0&apos;)\">csv</button>",
            True,
        ),
        (
            ZERO
            + "<button onclick=\"download&#67;sv('q', unknownCount)\">csv</button>",
            False,
        ),
        ("<dialog>" + ZERO + "</dialog>", False),
        ("<dialog open>" + ZERO + "</dialog>", True),
        ("<dialog open><dialog>" + ZERO + "</dialog></dialog>", False),
    ],
)
def test_r4_static_count_and_dialog(monkeypatch, body, expected_empty):
    from src.tender_research.eis_access import explicit_zero_html

    assert explicit_zero_html(body) is expected_empty
    call = opener(monkeypatch, body.encode())
    actual = provider.Public44FzSearchProvider().search(query="synthetic")
    assert (actual.status == "empty") is expected_empty
    assert (
        parser.classify_public_search_response(body) == "empty_results"
    ) is expected_empty
    assert call.call_count == 1
