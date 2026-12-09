"""Bounded official getDocsIP transport; direct HTTPS, no redirect, no URL log."""

import ssl
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
)
from xml.etree import ElementTree as ET

from src.modules.daily_tender_run.soap_discovery.failure import (
    Failure,
    FailureHold,
    transport_code,
)
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold
from src.modules.daily_tender_run.soap_discovery.soap_projection import MAX_ZIP
from src.modules.tender_operator_agent_demo.settings import DEFAULT_INDIVIDUAL_BASE_URL
from src.modules.tender_operator_agent_demo.zakupki_soap_client import ZakupkiSoapClient
from src.shared.network.http_client import create_urllib_context


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise CollectionHold("redirect_rejected")


def origin(url):
    u = urlsplit(url)
    h = u.hostname or ""
    if (
        u.scheme != "https"
        or u.username
        or u.password
        or u.fragment
        or u.port not in (443, None)
        or not (h == "zakupki.gov.ru" or h.endswith(".zakupki.gov.ru"))
    ):
        raise CollectionHold("origin_rejected")


def fetch(url, headers, body, cap):
    origin(url)
    ctx, _ = create_urllib_context(url)
    if ctx.verify_mode != ssl.CERT_REQUIRED or not ctx.check_hostname:
        raise CollectionHold("tls_policy")
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=ctx), NoRedirect())
    try:
        with opener.open(
            Request(
                url,
                headers=headers,
                data=body,
                method="POST" if body is not None else "GET",
            ),
            timeout=8,
        ) as r:
            if r.status != 200:
                raise CollectionHold("http_status")
            size = r.headers.get("Content-Length")
            if size is not None and (not size.isdecimal() or int(size) > cap):
                raise CollectionHold("size_cap")
            b = r.read(cap + 1)
            if len(b) > cap or (size is not None and len(b) != int(size)):
                raise CollectionHold("size_cap_or_truncation")
            return b, r.headers.get("Content-Type")
    except HTTPError as exc:
        code = (
            "http_auth"
            if exc.code in (401, 403)
            else "http_rate_limit"
            if exc.code == 429
            else "http_status"
        )
        raise CollectionHold(code) from None
    except URLError as exc:
        reason = exc.reason
        code = (
            "tls_error"
            if isinstance(reason, ssl.SSLError)
            else "transport_timeout"
            if isinstance(reason, TimeoutError)
            else "transport_error"
        )
        raise CollectionHold(code) from None
    except ssl.SSLError:
        raise CollectionHold("tls_error") from None
    except TimeoutError:
        raise CollectionHold("transport_timeout") from None


class PrivateSoapClient(ZakupkiSoapClient):
    # The legacy client writes last_error even with debug=False.
    # Only the private collector disables that sink.
    def _write_debug_artifact(self, name, content):
        return None


class OfficialTransport:
    def __init__(self, settings, private_root, *, request=fetch):
        if (
            not settings.configured
            or not settings.disable_proxy_for_eis
            or settings.trust_env_proxy
            or settings.individual_base_url != DEFAULT_INDIVIDUAL_BASE_URL
        ):
            raise CollectionHold("official_settings")
        self.settings = replace(
            settings, debug=False, timeout_seconds=8, max_download_mb=8
        )
        self.private_root = Path(private_root)
        from src.modules.daily_tender_run.soap_discovery.resumable import directory

        directory(self.private_root)
        self.request = request
        self.cap = MAX_ZIP
        self._listing_failure = None
        self.client = PrivateSoapClient(
            self.settings,
            transport=self.soap,
            http_transport=self.http,
            runtime_status_enabled=False,
        )

    def soap(self, envelope, action, timeout):
        try:
            return self._soap(envelope, action, timeout)
        except Exception as exc:  # noqa: BLE001 - fail closed without external exception text
            code = transport_code(exc, listing=True)
            if code is Failure.LISTING_UNCLASSIFIED and isinstance(
                exc, (ET.ParseError, UnicodeError)
            ):
                code = Failure.LISTING_RESPONSE_INVALID
            self._listing_failure = code
            raise FailureHold(code) from None

    def _soap(self, envelope, action, timeout):
        s = self.settings
        headers = {"Content-Type": s.content_type, "User-Agent": s.user_agent}
        if action and s.use_soap_action:
            headers["SOAPAction"] = action
        raw = self.request(
            s.individual_base_url, headers, envelope.encode(), 2 * 1024 * 1024
        )[0]
        if len(raw) > 2 * 1024 * 1024:
            raise CollectionHold("soap_cap")
        text = raw.decode("utf-8", "strict")
        if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
            raise CollectionHold("soap_xml_forbidden")
        root = ET.fromstring(text)
        local = lambda n: n.tag.rsplit("}", 1)[-1]
        if any(local(n) == "Fault" for n in root.iter()):
            raise FailureHold(Failure.LISTING_SOAP_FAULT)
        responses = [n for n in root.iter() if local(n) == "getDocsByOrgRegionResponse"]
        if len(responses) != 1:
            raise CollectionHold("soap_response_identity")
        links = [n for n in root.iter() if local(n) in ("archiveUrl", "archiveURL")]
        inside = [
            n for n in responses[0].iter() if local(n) in ("archiveUrl", "archiveURL")
        ]
        if links != inside:
            raise CollectionHold("soap_archive_scope")
        return text

    def http(self, url, headers, timeout, max_bytes):
        origin(url)
        cap = min(self.cap, max_bytes, MAX_ZIP)
        payload, content_type = self.request(url, headers, None, cap)
        if len(payload) > cap:
            raise CollectionHold("size_cap")
        # Classify non-ZIP bodies before the legacy client's generic exception.
        if not payload.startswith(b"PK"):
            raise FailureHold(Failure.ARCHIVE_INVALID)
        return payload, content_type

    def list(self, key):
        self._listing_failure = None
        try:
            r = self.client.get_docs_by_org_region(
                key.region,
                key.day.isoformat(),
                key.document_type,
                subsystem_type=key.subsystem,
            )
            if r.status != "completed":
                code = {
                    "no_data": Failure.LISTING_NO_DATA,
                    "no_archive_url": Failure.LISTING_NO_ARCHIVE,
                    "soap_fault": Failure.LISTING_SOAP_FAULT,
                    "processing_error": Failure.LISTING_PROVIDER_ERROR,
                    "validation_error": Failure.LISTING_PROVIDER_ERROR,
                }.get(r.status, Failure.LISTING_RESPONSE_INVALID)
                raise FailureHold(code)
            urls = tuple(r.archive_urls)
            for u in urls:
                origin(u)
            return r.status, urls
        except Exception as exc:  # noqa: BLE001 - fail closed without external exception text
            code = self._listing_failure or transport_code(exc, listing=True)
            raise FailureHold(code) from None
        finally:
            self._listing_failure = None

    def resume_list(self, key, expected):
        # URL digest equality is not a provider generation witness.
        raise CollectionHold("provider_generation_unverified")

    def download(self, url, cap):
        origin(url)
        if type(cap) is not int or not 0 < cap <= MAX_ZIP:
            raise CollectionHold("budget")
        self.cap = cap
        try:
            with TemporaryDirectory(dir=self.private_root) as tmp:
                p = Path(tmp)
                r = self.client.download_archive(url, p)
                f = p / "documentation-archive.zip"
                if r.stored_name != f.name or f.stat().st_size > cap:
                    raise CollectionHold("size_cap")
                return f.read_bytes()
        except Exception as exc:  # noqa: BLE001 - fail closed without external exception text
            raise FailureHold(transport_code(exc, listing=False)) from None
        finally:
            self.cap = MAX_ZIP
