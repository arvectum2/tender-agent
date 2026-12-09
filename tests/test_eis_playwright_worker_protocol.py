"""Offline synthetic worker wire and consumer regression."""

import json
import sys
from datetime import datetime, timedelta
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from src.modules.tender_operator_agent_demo import public_44fz_parser as parser
from src.tender_research.browser import eis_playwright_worker as worker
from src.tender_research.eis_access import AccessReason, observe

URL = "https://zakupki.gov.ru/epz/order/extendedsearch/results.html?searchString=fixture&fz223=on"
SECRET = "synthetic-header-secret"
ZERO = '<div class="search-results__total">0 записей</div><div class="search-registry-entrys-block"></div><p class="noRecords">Поиск не дал результатов</p>'


def fake_browser(monkeypatch, code, header=None, *, response_url=URL, page_url=URL):
    fake = ModuleType("playwright.sync_api")
    manager = MagicMock()
    browser = MagicMock()
    context = Mock()
    page = Mock(url=page_url)
    response = Mock(status=code, url=response_url)
    response.header_value.return_value = header
    page.goto.return_value = response
    page.content.return_value = ZERO
    context.new_page.return_value = page
    browser.new_context.return_value = context
    manager.__enter__.return_value.chromium.launch.return_value.__enter__.return_value = browser
    fake.sync_playwright = Mock(return_value=manager)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake)
    return page, context, response, fake


@pytest.mark.parametrize(
    "code,header,expected",
    [
        (403, None, None),
        (429, "120", "120"),
        (503, " 0007 ", "7"),
        (429, SECRET, None),
        (429, "9" * 100, None),
        (503, "Wed, 09 Dec 2026 15:00:00 GMT", "Wed, 09 Dec 2026 15:00:00 GMT"),
        (204, None, None),
        (404, None, None),
    ],
)
def test_worker_preserves_safe_non200_without_reading_html(
    monkeypatch, code, header, expected
):
    page, context, response, _ = fake_browser(monkeypatch, code, header)
    result = worker.browser_fetch(URL)
    assert result == {
        "status": "http_unavailable",
        "http_status": code,
        "retry_after": expected,
    }
    response.header_value.assert_called_once_with("retry-after")
    page.content.assert_not_called()
    context.route.assert_called_once()
    assert SECRET not in json.dumps(result)


def test_worker_missing_header_keeps_code(monkeypatch):
    page, _, response, _ = fake_browser(monkeypatch, 429)
    response.header_value.side_effect = RuntimeError(SECRET)
    assert worker.browser_fetch(URL) == {
        "status": "http_unavailable",
        "http_status": 429,
        "retry_after": None,
    }
    page.content.assert_not_called()


@pytest.mark.parametrize(
    "response_url,page_url",
    [(URL.replace("fz223=on", "fz44=on"), URL), (URL, "https://other.invalid/")],
)
def test_worker_never_attests_status_for_different_navigation(
    monkeypatch, response_url, page_url
):
    page, _, response, _ = fake_browser(
        monkeypatch, 403, response_url=response_url, page_url=page_url
    )
    assert worker.browser_fetch(URL) == {"status": "unexpected_navigation"}
    response.header_value.assert_not_called()
    page.content.assert_not_called()


def test_worker_success_and_existing_route_restrictions(monkeypatch):
    _page, context, response, fake = fake_browser(monkeypatch, 200)
    assert worker.browser_fetch(URL) == {"status": "ok", "html": ZERO}
    response.header_value.assert_not_called()
    callback = context.route.call_args.args[1]
    for url, method, resource, nav, allowed in [
        (URL, "GET", "document", True, True),
        (URL, "HEAD", "xhr", False, True),
        (URL, "POST", "xhr", False, False),
        (URL, "GET", "image", False, False),
        (URL.replace("fz223=on", "fz44=on"), "GET", "document", True, False),
        ("https://other.invalid/", "GET", "xhr", False, False),
    ]:
        route = Mock(
            request=Mock(
                url=url,
                method=method,
                resource_type=resource,
                is_navigation_request=Mock(return_value=nav),
            )
        )
        callback(route)
        assert route.continue_.called is allowed
        assert route.abort.called is not allowed
    assert worker.browser_fetch("https://other.invalid/") == {"status": "denied_url"}
    assert fake.sync_playwright.call_count == 1


def parent_response(monkeypatch, tmp_path, data):
    executable = tmp_path / "worker-python"
    executable.touch()
    proc = Mock(return_value=SimpleNamespace(returncode=0, stdout=json.dumps(data)))
    monkeypatch.setattr(worker.subprocess, "run", proc)
    return str(executable), proc


@pytest.mark.parametrize(
    "code,reason",
    [
        (403, "http_403"),
        (429, "http_429"),
        (503, "http_503"),
        (204, "http_other"),
        (404, "http_other"),
    ],
)
def test_parent_preserves_typed_observation(monkeypatch, tmp_path, code, reason):
    executable, proc = parent_response(
        monkeypatch,
        tmp_path,
        {"status": "http_unavailable", "http_status": code, "retry_after": "120"},
    )
    result = worker.fetch_eis_browser(URL, executable)
    assert result["status"] == "http_unavailable"
    observation = result["access_failure"]
    assert observation["reason"] == reason and observation["http_status"] == code
    assert observation["channel"] == "browser" and observation["stage"] == "search"
    assert (
        observation["absence_proven"] is False
        and observation["automatic_fallback_allowed"] is False
    )
    assert observation["body_sha256"] is None
    assert datetime.fromisoformat(
        observation["retry_not_before_utc"]
    ) - datetime.fromisoformat(observation["observed_at_utc"]) == timedelta(seconds=120)
    proc.assert_called_once()
    assert proc.call_args.args[0][1] == "-I"
    assert proc.call_args.kwargs["timeout"] == 30


@pytest.mark.parametrize(
    "data",
    [
        {"status": "http_unavailable", "http_status": True, "retry_after": None},
        {"status": "http_unavailable", "http_status": 200, "retry_after": None},
        {"status": "http_unavailable", "http_status": 600, "retry_after": None},
        {"status": "http_unavailable", "http_status": "429", "retry_after": None},
        {"status": "http_unavailable", "http_status": 429, "retry_after": SECRET},
        {"status": "http_unavailable", "http_status": 429, "retry_after": 120},
        {"status": "http_unavailable", "http_status": 429, "retry_after": "001"},
        {"status": "http_unavailable", "http_status": 429},
        {
            "status": "http_unavailable",
            "http_status": 429,
            "retry_after": None,
            "url": SECRET,
        },
    ],
)
def test_parent_refuses_invalid_wire(monkeypatch, tmp_path, data):
    executable, _ = parent_response(monkeypatch, tmp_path, data)
    assert worker.fetch_eis_browser(URL, executable) == {
        "status": "invalid_worker_response"
    }


@pytest.mark.parametrize(
    "code,reason", [(403, "http_403"), (429, "http_429"), (503, "http_503")]
)
def test_operator_retains_primary_failure_and_browser_reason(
    monkeypatch, tmp_path, code, reason
):
    executable, proc = parent_response(
        monkeypatch,
        tmp_path,
        {"status": "http_unavailable", "http_status": code, "retry_after": "30"},
    )
    monkeypatch.setenv("ARVECTUM_EIS_PLAYWRIGHT_PYTHON", executable)
    monkeypatch.setattr(
        parser,
        "_get_provider",
        lambda: Mock(_fetch_page=Mock(return_value={"status": "timeout"})),
    )
    result = parser.fetch_public_44fz_search_page(URL)
    assert result["status"] == "timeout" and result["fallback_status"] == "blocked"
    assert result["html"] is None and not result.get("explicit_zero_count")
    assert result["fallback_access_failure"]["reason"] == reason
    assert result["fallback_access_failure"]["absence_proven"] is False
    proc.assert_called_once()


def test_explicit_primary_denial_never_launches_worker(monkeypatch, tmp_path):
    executable, proc = parent_response(
        monkeypatch, tmp_path, {"status": "ok", "html": ZERO}
    )
    monkeypatch.setenv("ARVECTUM_EIS_PLAYWRIGHT_PYTHON", executable)
    reason = observe(
        AccessReason.HTTP_429,
        channel="public_http",
        stage="search",
        status=429,
        retry_after="60",
    )
    monkeypatch.setattr(
        parser,
        "_get_provider",
        lambda: Mock(
            _fetch_page=Mock(
                return_value={"status": "blocked", "access_failure": reason}
            )
        ),
    )
    assert parser.fetch_public_44fz_search_page(URL)["access_failure"] == reason
    proc.assert_not_called()


def test_parent_rejects_duplicate_wire_keys(monkeypatch, tmp_path):
    executable = tmp_path / "worker-python"
    executable.touch()
    monkeypatch.setattr(
        worker.subprocess,
        "run",
        Mock(
            return_value=SimpleNamespace(
                returncode=0,
                stdout='{"status":"http_unavailable","http_status":403,"http_status":429,"retry_after":null}',
            )
        ),
    )
    result = worker.fetch_eis_browser(URL, str(executable))
    assert result == {"status": "worker_unavailable"}
    assert "access_failure" not in result
