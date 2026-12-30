"""Disk-backed ZIP transfer and identity checks for the full queue only."""

from __future__ import annotations

import hashlib
import os
import ssl
import stat
from contextlib import contextmanager
from datetime import UTC, datetime
from http.client import IncompleteRead
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

from src.modules.daily_tender_run.soap_discovery.deadline_https import (
    DeadlineHTTPSHandler,
)
from src.modules.daily_tender_run.soap_discovery.failure import (
    Failure,
    FailureHold,
    transport_code,
)
from src.modules.daily_tender_run.soap_discovery.official_transport import (
    NoRedirect,
    OfficialTransport,
    origin,
)
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    syncdir,
)
from src.modules.tender_operator_agent_demo.zakupki_soap_client import (
    _is_allowed_eis_host,
)
from src.shared.network.http_client import create_urllib_context

CHUNK = 256 * 1024


@contextmanager
def open_blob(path):
    directory(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        s = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(s.st_mode)
            or s.st_nlink != 1
            or s.st_uid != os.getuid()
            or stat.S_IMODE(s.st_mode) != 0o600
        ):
            raise CollectionHold("file_identity_or_cap")
        yield f
        after = os.fstat(f.fileno())
        if not os.path.samestat(s, path.lstat()) or (
            s.st_size,
            s.st_mtime_ns,
            s.st_ctime_ns,
        ) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise CollectionHold("file_changed")


def hash_stream(f, progress=lambda: None):
    h = hashlib.sha256()
    f.seek(0)
    while block := f.read(CHUNK):
        h.update(block)
        progress()
    f.seek(0)
    return h.hexdigest()


def seal_blob(path, blobs, expected, progress=lambda: None):
    with open_blob(path) as f:
        if hash_stream(f, progress) != expected:
            raise CollectionHold("blob_binding")
    dest = blobs / expected
    directory(blobs)
    if os.path.lexists(dest):
        with open_blob(dest) as f:
            if hash_stream(f, progress) != expected:
                raise CollectionHold("blob_conflict")
        path.unlink()
        syncdir(path.parent)
    else:
        # Exclusive cooperative store lock is held by caller. Same filesystem;
        # atomic rename, never replace an existing blob or copy into memory.
        os.rename(path, dest)
        syncdir(blobs)
        syncdir(path.parent)
    return dest


def http_failure(status, retry_after=None):
    if status in (429, 503):
        from src.tender_research.eis_access import http_reason, observe

        code = (
            Failure.DOWNLOAD_HTTP_RATE_LIMIT
            if status == 429
            else Failure.DOWNLOAD_HTTP_TRANSIENT
        )
        return FailureHold(
            code,
            access_failure=observe(
                http_reason(status),
                channel="soap",
                stage="attachment",
                status=status,
                retry_after=retry_after,
            ),
        )
    if status in (404, 410):
        return FailureHold(Failure.DOWNLOAD_URL_GONE)
    if 500 <= status <= 599 or status == 408:
        return FailureHold(Failure.DOWNLOAD_HTTP_TRANSIENT)
    return CollectionHold(
        "http_auth"
        if status in (401, 403)
        else "http_rate_limit"
        if status == 429
        else "http_status"
    )


def stream_get(url, headers, path, *, space, progress, provider_window=None):
    origin(url)
    directory(path.parent)
    ctx, _ = create_urllib_context(url)
    if ctx.verify_mode != ssl.CERT_REQUIRED or not ctx.check_hostname:
        raise CollectionHold("tls_policy")
    handler = (
        DeadlineHTTPSHandler(context=ctx, provider_window=provider_window)
        if provider_window is not None
        else HTTPSHandler(context=ctx)
    )
    opener = build_opener(ProxyHandler({}), handler, NoRedirect())
    try:
        request = Request(url, headers=headers, method="GET")
        timeout = min(8, provider_window()) if provider_window is not None else 8
        with opener.open(request, timeout=timeout) as r:
            if r.status != 200:
                raise http_failure(r.status, r.headers.get("Retry-After"))
            size = r.headers.get("Content-Length")
            if size is not None and not size.isdecimal():
                raise CollectionHold("size_cap_or_truncation")
            if not space():
                raise CollectionHold("disk_admission")
            # Refuse non-ZIP HTTP bodies before persisting any bytes. Retain
            # only a genuine ZIP prefix on interrupted archive acquisition.
            prefix = b""
            while len(prefix) < 2:
                block = r.read1(2 - len(prefix))
                if not block:
                    break
                prefix += block
                progress()
            if prefix != b"PK":
                raise FailureHold(Failure.ARCHIVE_INVALID)
            fd = os.open(
                path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
            )
            h = hashlib.sha256()
            total = 0
            with os.fdopen(fd, "wb") as f:
                block = prefix
                while block:
                    if not space():
                        raise CollectionHold("disk_admission")
                    total += len(block)
                    if size is not None and total > int(size):
                        raise CollectionHold("size_cap_or_truncation")
                    f.write(block)
                    h.update(block)
                    progress()
                    block = r.read1(CHUNK)
                f.flush()
                os.fsync(f.fileno())
            syncdir(path.parent)
            if size is not None and total != int(size):
                raise CollectionHold("size_cap_or_truncation")
            return h.hexdigest()
    except HTTPError as exc:
        raise http_failure(
            exc.code, exc.headers.get("Retry-After") if exc.headers else None
        ) from None
    except IncompleteRead:
        raise CollectionHold("size_cap_or_truncation") from None
    except ConnectionError:
        raise CollectionHold("transport_error") from None
    except URLError as exc:
        raise CollectionHold(
            "tls_error"
            if isinstance(exc.reason, ssl.SSLError)
            else "transport_timeout"
            if isinstance(exc.reason, TimeoutError)
            else "transport_error"
        ) from None
    except ssl.SSLError:
        raise CollectionHold("tls_error") from None
    except TimeoutError:
        raise CollectionHold("transport_timeout") from None


class StreamingTransport(OfficialTransport):
    def __init__(
        self,
        *args,
        space,
        progress,
        admit,
        admit_listing,
        provider_window=None,
        strict_first=False,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.space = space
        self.progress = progress
        self.admit = admit
        self.admit_listing = admit_listing
        self.provider_window = provider_window
        self.strict_first = strict_first

    def list_into(self, key, append):
        from src.modules.daily_tender_run.soap_discovery.soap_listing import collect
        from src.modules.tender_operator_agent_demo.zakupki_soap_client import (
            _request_meta,
        )
        from src.modules.tender_operator_agent_demo.zakupki_soap_templates import (
            build_get_docs_by_org_region_envelope,
        )

        try:
            s = self.settings
            request_id, created = _request_meta()
            body = build_get_docs_by_org_region_envelope(
                token=s.token,
                namespace=s.individual_namespace,
                token_header_name=s.token_header_name,
                request_id=request_id,
                created_time=created,
                mode=s.mode,
                org_region=key.region,
                exact_date=key.day.isoformat(),
                document_type44=key.document_type,
                subsystem_type=key.subsystem,
            ).encode()
            headers = {"Content-Type": s.content_type, "User-Agent": s.user_agent}
            if s.soap_action_uri and s.use_soap_action:
                headers["SOAPAction"] = s.soap_action_uri
            self.admit_listing()
            return collect(
                s.individual_base_url,
                headers,
                body,
                append,
                space=self.space,
                progress=self.progress,
                **(
                    {"provider_window": self.provider_window}
                    if self.provider_window is not None
                    else {}
                ),
            )
        except Exception as exc:  # noqa: BLE001 - fixed private diagnostics
            raise FailureHold(transport_code(exc, listing=True)) from None

    def download_to(self, url, path):
        try:
            origin(url)
            if not _is_allowed_eis_host(
                urlsplit(url).hostname or "", self.settings.allowed_hosts
            ):
                raise CollectionHold("origin_rejected")
            window = self.provider_window
            if self.strict_first:
                from src.modules.daily_tender_run.soap_discovery.signed_expiry import (
                    declared_expiries,
                )

                if window is None:
                    raise CollectionHold("admission_deadline")
                expires = declared_expiries(url)
                if expires:
                    cutoff = min(expires)
                    parent_window = window

                    def expiry_window():
                        left = (cutoff - datetime.now(UTC)).total_seconds()
                        if left <= 0:
                            raise CollectionHold("archive_declared_expired")
                        return min(left, parent_window())

                    window = expiry_window
                window()
            self.admit()
            return stream_get(
                url,
                {
                    "User-Agent": self.settings.user_agent,
                    self.settings.token_header_name: self.settings.token,
                },
                path,
                space=self.space,
                progress=self.progress,
                **({"provider_window": window} if window is not None else {}),
            )
        except FailureHold as exc:
            raise FailureHold(exc.code, access_failure=exc.access_failure) from None
        except Exception as exc:  # noqa: BLE001 - finite diagnostics only
            raise FailureHold(transport_code(exc, listing=False)) from None
