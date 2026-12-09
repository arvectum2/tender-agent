from dataclasses import replace

import pytest

from src.modules.daily_tender_run.soap_discovery.official_transport import (
    NoRedirect,
    OfficialTransport,
    origin,
)
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold
from src.modules.daily_tender_run.soap_discovery.soap_projection import MAX_ZIP
from src.modules.tender_operator_agent_demo.settings import ZakupkiSoapSettings

from .test_soap_catalog import K, evidence

URL = "https://int.zakupki.gov.ru/example.zip"


@pytest.fixture
def settings():
    return ZakupkiSoapSettings(
        enabled=True,
        token="synthetic-only-token",
        disable_proxy_for_eis=True,
        trust_env_proxy=False,
    )


@pytest.fixture
def root(tmp_path):
    p = tmp_path.resolve() / "private"
    p.mkdir(mode=0o700)
    return p


def response(url=URL):
    return f"<Envelope><Body><getDocsByOrgRegionResponse><archiveUrl>{url}</archiveUrl></getDocsByOrgRegionResponse></Body></Envelope>".encode()


def test_actual_client_offline(settings, root):
    calls = []
    raw = evidence().archives[0]

    def request(url, headers, body, cap):
        calls.append((url, cap))
        if body is not None:
            assert b"getDocsByOrgRegionRequest" in body and b"2026-12-06" in body
            return response(), "text/xml"
        assert headers[settings.token_header_name] == settings.token
        return raw, "application/zip"

    t = OfficialTransport(settings, root, request=request)
    status, urls = t.list(K)
    assert status == "completed" and urls == (URL,)
    assert t.download(URL, len(raw)) == raw and calls[-1] == (URL, len(raw))
    assert not list(root.iterdir()) and t.cap == MAX_ZIP


@pytest.mark.parametrize(
    "bad",
    [
        "http://int.zakupki.gov.ru/a",
        "https://int.zakupki.gov.ru.evil.invalid/a",
        "https://evil.invalid/a",
        "https://user@int.zakupki.gov.ru/a",
        "https://int.zakupki.gov.ru:8443/a",
        "https://int.zakupki.gov.ru/a#fragment",
    ],
)
def test_origin(bad):
    with pytest.raises(CollectionHold):
        origin(bad)


@pytest.mark.parametrize(
    "changes",
    [
        {"trust_env_proxy": True},
        {"disable_proxy_for_eis": False},
        {"individual_base_url": "https://zakupki.gov.ru/other"},
    ],
)
def test_settings(settings, root, changes):
    with pytest.raises(CollectionHold):
        OfficialTransport(replace(settings, **changes), root)


@pytest.mark.parametrize(
    "raw",
    [
        b"<Envelope><archiveUrl>https://int.zakupki.gov.ru/a.zip</archiveUrl></Envelope>",
        b"<!DOCTYPE a><getDocsByOrgRegionResponse/>",
        b"<Envelope><getDocsByOrgRegionResponse/><getDocsByOrgRegionResponse/></Envelope>",
        b"<Envelope><getDocsByOrgRegionResponse/><archiveUrl>https://int.zakupki.gov.ru/a.zip</archiveUrl></Envelope>",
    ],
)
def test_response_scope(settings, root, raw):
    t = OfficialTransport(settings, root, request=lambda *a: (raw, "text/xml"))
    with pytest.raises(RuntimeError):
        t.list(K)


def test_redirect():
    with pytest.raises(CollectionHold):
        NoRedirect().redirect_request(None, None, None, None, None)


def test_size(settings, root):
    raw = evidence().archives[0]
    t = OfficialTransport(settings, root, request=lambda *a: (raw, "application/zip"))
    with pytest.raises(CollectionHold):
        t.download(URL, 1)
    assert not list(root.iterdir())
