from pathlib import Path
from typing import ClassVar
from urllib.error import HTTPError, URLError

import pytest

from src.modules.tender_operator_agent_demo.attachment_downloader import (
    AttachmentTransportError,
    download_procurement_attachments,
)
from src.modules.tender_operator_agent_demo.procurement_schemas import (
    ProcurementAttachment,
)


def _attachment(
    name: str,
    url: str,
    *,
    extension: str | None = None,
) -> ProcurementAttachment:
    return ProcurementAttachment(
        attachment_id=name,
        name=name,
        url=url,
        extension=extension,
        can_download=True,
    )


def test_attachment_downloader_saves_safe_http_attachment(tmp_path: Path):
    result = download_procurement_attachments(
        [
            _attachment(
                "Документация закупки.pdf",
                "https://zakupki.gov.ru/docs/file.pdf",
            )
        ],
        target_dir=tmp_path,
        max_attachments=5,
        max_file_size_bytes=1024,
        max_total_size_bytes=1024,
        transport=lambda _url, _limit: (b"pdf-content", "application/pdf"),
    )

    assert len(result.saved) == 1
    assert result.saved[0].stored_name
    assert "/" not in result.saved[0].stored_name
    assert (tmp_path / result.saved[0].stored_name).read_bytes() == b"pdf-content"


def test_attachment_downloader_allows_legacy_doc(tmp_path: Path):
    result = download_procurement_attachments(
        [
            _attachment(
                "Описание объекта закупки.doc",
                "https://zakupki.gov.ru/docs/spec.doc",
            )
        ],
        target_dir=tmp_path,
        max_attachments=5,
        max_file_size_bytes=1024,
        max_total_size_bytes=1024,
        transport=lambda _url, _limit: (b"doc-content", "application/msword"),
    )

    assert len(result.saved) == 1
    assert result.saved[0].extension == ".doc"
    assert (tmp_path / result.saved[0].stored_name).read_bytes() == b"doc-content"


def test_attachment_downloader_rejects_unsafe_scheme(tmp_path: Path):
    result = download_procurement_attachments(
        [_attachment("notice.pdf", "file:///etc/passwd")],
        target_dir=tmp_path,
        max_attachments=5,
        max_file_size_bytes=1024,
        max_total_size_bytes=1024,
        transport=lambda _url, _limit: (b"never", None),
    )

    assert not result.saved
    assert result.skipped[0].status == "skipped"
    assert "http/https" in (result.skipped[0].note or "")


def test_attachment_downloader_rejects_foreign_domain(tmp_path: Path):
    result = download_procurement_attachments(
        [_attachment("notice.pdf", "https://evil.example/file.pdf")],
        target_dir=tmp_path,
        max_attachments=5,
        max_file_size_bytes=1024,
        max_total_size_bytes=1024,
        transport=lambda _url, _limit: (b"never", None),
    )

    assert not result.saved
    assert "allowlist" in (result.skipped[0].note or "")


def test_attachment_downloader_rejects_unsupported_extension(tmp_path: Path):
    result = download_procurement_attachments(
        [_attachment("malware.exe", "https://zakupki.gov.ru/docs/malware.exe")],
        target_dir=tmp_path,
        max_attachments=5,
        max_file_size_bytes=1024,
        max_total_size_bytes=1024,
        transport=lambda _url, _limit: (b"never", None),
    )

    assert not result.saved
    assert result.skipped[0].extension == ".exe"


def test_attachment_downloader_sanitizes_path_traversal_filename(
    tmp_path: Path,
):
    result = download_procurement_attachments(
        [_attachment("../secret.txt", "https://zakupki.gov.ru/docs/secret.txt")],
        target_dir=tmp_path,
        max_attachments=5,
        max_file_size_bytes=1024,
        max_total_size_bytes=1024,
        transport=lambda _url, _limit: (b"safe", "text/plain"),
    )

    stored_name = result.saved[0].stored_name
    assert stored_name
    assert ".." not in stored_name
    assert "/" not in stored_name
    assert (tmp_path / stored_name).is_file()


def test_attachment_downloader_continues_after_download_error(tmp_path: Path):
    def transport(url: str, _limit: int) -> tuple[bytes, str | None]:
        if "bad" in url:
            raise RuntimeError("timeout")
        return b"ok", "text/plain"

    result = download_procurement_attachments(
        [
            _attachment("bad.txt", "https://zakupki.gov.ru/docs/bad.txt"),
            _attachment("good.txt", "https://zakupki.gov.ru/docs/good.txt"),
        ],
        target_dir=tmp_path,
        max_attachments=5,
        max_file_size_bytes=1024,
        max_total_size_bytes=1024,
        transport=transport,
    )

    assert [item.name for item in result.saved] == ["good.txt"]
    assert [item.name for item in result.skipped] == ["bad.txt"]
    assert result.skipped[0].error == "transport_error:RuntimeError"
    assert "timeout" not in (result.skipped[0].note or "")


def test_attachment_downloader_respects_total_size_limit(tmp_path: Path):
    result = download_procurement_attachments(
        [
            _attachment("one.txt", "https://zakupki.gov.ru/docs/one.txt"),
            _attachment("two.txt", "https://zakupki.gov.ru/docs/two.txt"),
        ],
        target_dir=tmp_path,
        max_attachments=5,
        max_file_size_bytes=10,
        max_total_size_bytes=5,
        transport=lambda _url, _limit: (b"1234", "text/plain"),
    )

    assert [item.name for item in result.saved] == ["one.txt"]
    assert [item.name for item in result.skipped] == ["two.txt"]
    assert "Общий размер" in (result.skipped[0].note or "")


def test_default_transport_uses_repository_verified_opener(monkeypatch):
    from src.modules.tender_operator_agent_demo import attachment_downloader

    url = "https://zakupki.gov.ru/docs/file.pdf"
    opened: list[tuple[str, int]] = []
    created_for: list[tuple[str, bool, bool]] = []

    class FakeResponse:
        status = 200

        def __init__(self) -> None:
            self.headers = {
                "Content-Length": "7",
                "Content-Type": "application/pdf",
            }

        def __enter__(self):
            return self

        def __exit__(self, _exc_type, _exc, _traceback):
            return False

        def read(self, limit: int) -> bytes:
            assert limit == 1025
            return b"payload"

    class FakeOpener:
        def open(self, request, timeout: int):
            opened.append((request.full_url, timeout))
            assert request.headers["Accept-encoding"] == "identity"
            return FakeResponse()

    def fake_create_urllib_opener(
        target_url: str,
        *,
        follow_redirects: bool,
        source_direct_connection: bool,
    ):
        created_for.append((target_url, follow_redirects, source_direct_connection))
        return FakeOpener()

    monkeypatch.setattr(
        attachment_downloader,
        "create_urllib_opener",
        fake_create_urllib_opener,
    )

    payload, content_type = attachment_downloader._default_transport(url, 1024)

    assert payload == b"payload"
    assert content_type == "application/pdf"
    assert created_for == [(url, False, True)]
    assert opened == [(url, 30)]
    assert not hasattr(
        attachment_downloader,
        "_download_with_unverified_context",
    )


def test_default_transport_rebuilds_verified_opener_for_redirect(monkeypatch):
    from src.modules.tender_operator_agent_demo import attachment_downloader

    source_url = "https://zakupki.gov.ru/docs/file.pdf"
    target_url = "https://int44.zakupki.gov.ru/docs/file.pdf"
    created_for: list[tuple[str, bool, bool]] = []

    class FakeResponse:
        status = 200
        headers: ClassVar[dict[str, str]] = {
            "Content-Length": "7",
            "Content-Type": "application/pdf",
        }

        def __enter__(self):
            return self

        def __exit__(self, _exc_type, _exc, _traceback):
            return False

        def read(self, _limit: int) -> bytes:
            return b"payload"

    class RedirectingOpener:
        def open(self, request, timeout: int):
            assert timeout == 30
            raise HTTPError(
                request.full_url,
                302,
                "Found",
                {"Location": target_url},
                None,
            )

    class SuccessfulOpener:
        def open(self, request, timeout: int):
            assert timeout == 30
            assert request.full_url == target_url
            return FakeResponse()

    def fake_create_urllib_opener(
        target: str,
        *,
        follow_redirects: bool,
        source_direct_connection: bool,
    ):
        created_for.append((target, follow_redirects, source_direct_connection))
        if target == source_url:
            return RedirectingOpener()
        return SuccessfulOpener()

    monkeypatch.setattr(
        attachment_downloader,
        "create_urllib_opener",
        fake_create_urllib_opener,
    )

    payload, content_type = attachment_downloader._default_transport(
        source_url,
        1024,
    )

    assert payload == b"payload"
    assert content_type == "application/pdf"
    assert created_for == [(source_url, False, True), (target_url, False, True)]


def test_default_transport_rejects_foreign_redirect(monkeypatch):
    from src.modules.tender_operator_agent_demo import attachment_downloader

    source_url = "https://zakupki.gov.ru/docs/file.pdf"

    class RedirectingOpener:
        def open(self, request, timeout: int):
            assert timeout == 30
            raise HTTPError(
                request.full_url,
                302,
                "Found",
                {"Location": "https://evil.example/file.pdf"},
                None,
            )

    monkeypatch.setattr(
        attachment_downloader,
        "create_urllib_opener",
        lambda _url, *, follow_redirects, source_direct_connection: RedirectingOpener(),
    )

    with pytest.raises(AttachmentTransportError) as exc_info:
        attachment_downloader._default_transport(source_url, 1024)

    assert exc_info.value.code == "redirect_url_rejected"


def test_default_transport_fails_closed_on_certificate_error(monkeypatch):
    from src.modules.tender_operator_agent_demo import attachment_downloader

    url = "https://zakupki.gov.ru/docs/file.pdf"

    class FailingOpener:
        def __init__(self) -> None:
            self.calls = 0

        def open(self, _request, timeout: int):
            assert timeout == 30
            self.calls += 1
            raise URLError("CERTIFICATE_VERIFY_FAILED")

    opener = FailingOpener()
    monkeypatch.setattr(
        attachment_downloader,
        "create_urllib_opener",
        lambda _url, *, follow_redirects, source_direct_connection: opener,
    )

    with pytest.raises(AttachmentTransportError) as exc_info:
        attachment_downloader._default_transport(url, 1024)

    assert exc_info.value.code == "tls_certificate_verify_failed"
    assert opener.calls == 1
    assert not hasattr(
        attachment_downloader,
        "_download_with_unverified_context",
    )



def test_attachment_downloader_preserves_revision_provenance_in_manifest(tmp_path: Path):
    attachment = _attachment("notice.pdf", "https://zakupki.gov.ru/docs/notice.pdf")
    attachment.provenance = {
        "revision": 2,
        "publication_timestamp": "15.09.2026 11:00 (МСК)",
        "active": True,
        "state": "active",
        "source_url": "https://zakupki.gov.ru/revision/2",
    }

    result = download_procurement_attachments(
        [attachment],
        target_dir=tmp_path,
        max_attachments=5,
        max_file_size_bytes=1024,
        max_total_size_bytes=1024,
        transport=lambda _url, _limit: (b"pdf", "application/pdf"),
    )

    assert result.saved[0].provenance == attachment.provenance


def test_ri223_rar_download_preserves_opaque_source_bound_evidence(tmp_path: Path):
    import hashlib

    attachment = _attachment("Документы.rar", "https://zakupki.gov.ru/223/purchase/public/download/download.html?id=123")
    attachment.provenance = {
        "source_regime": "223fz",
        "archive_sha256": "a" * 64,
        "xml_sha256": "b" * 64,
        "xml_member": "notice.xml",
    }
    raw = b"Rar!\x1a\x07\x01\x00" + b"opaque-only-no-extraction"
    result = download_procurement_attachments(
        [attachment], target_dir=tmp_path, max_attachments=1,
        max_file_size_bytes=1024, max_total_size_bytes=1024,
        transport=lambda _url, _limit: (raw, "application/vnd.rar"),
    )
    assert len(result.saved) == 1
    item = result.saved[0]
    assert item.requires_manual_review is True
    assert item.content_inspection_status == "UNINSPECTED_OPAQUE"
    assert item.sha256 == hashlib.sha256(raw).hexdigest()
    assert item.provenance == attachment.provenance
    assert (tmp_path / item.stored_name).read_bytes() == raw
    assert list(tmp_path.iterdir()) == [tmp_path / item.stored_name]


@pytest.mark.parametrize("provenance", [None, {"source_regime": "223fz"}, {"source_regime": "44fz", "archive_sha256": "a", "xml_sha256": "b"}])
def test_rar_without_verified_ri223_source_is_still_rejected(tmp_path: Path, provenance):
    attachment = _attachment("unknown.rar", "https://zakupki.gov.ru/223/purchase/public/download/download.html?id=123")
    attachment.provenance = provenance
    result = download_procurement_attachments(
        [attachment], target_dir=tmp_path, max_attachments=1,
        max_file_size_bytes=1024, max_total_size_bytes=1024,
        transport=lambda *_args: pytest.fail("unsupported file must not be fetched"),
    )
    assert not result.saved
    assert result.skipped[0].error == "unsupported_extension"


def test_ri223_rar_wrong_signature_is_rejected(tmp_path: Path):
    attachment = _attachment("unknown.rar", "https://zakupki.gov.ru/223/purchase/public/download/download.html?id=123")
    attachment.provenance = {
        "source_regime": "223fz", "archive_sha256": "a" * 64,
        "xml_sha256": "b" * 64,
    }
    result = download_procurement_attachments(
        [attachment], target_dir=tmp_path, max_attachments=1,
        max_file_size_bytes=1024, max_total_size_bytes=1024,
        transport=lambda *_args: (b"fake rar", "application/vnd.rar"),
    )
    assert not result.saved
    assert result.skipped[0].error == "invalid_rar_signature"
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('target', ['http://zakupki.gov.ru/223/purchase/public/download/download.html?id=123', 'https://int44.zakupki.gov.ru/223/purchase/public/download/download.html?id=123', 'https://zakupki.gov.ru/223/purchase/public/download/download.html?id=456'])
def test_public_223_attachment_refuses_any_redirect(tmp_path, monkeypatch, target):
    from src.modules.tender_operator_agent_demo import attachment_downloader as mod

    url = 'https://zakupki.gov.ru/223/purchase/public/download/download.html?id=123'
    calls = []
    class Opener:
        def open(self, request, **kwargs):
            calls.append(request.full_url)
            raise HTTPError(request.full_url, 302, 'redirect', {'Location': target}, None)
    monkeypatch.setattr(mod, 'create_urllib_opener', lambda *a, **kw: Opener())
    attachment = _attachment('original.pdf', url)
    attachment.provenance = {'source_regime': '223fz'}
    result = download_procurement_attachments([attachment], target_dir=tmp_path, max_attachments=1, max_file_size_bytes=1024, max_total_size_bytes=1024)
    assert calls == [url]
    assert not result.saved and result.skipped[0].error == 'public_223_redirect_rejected'


@pytest.mark.parametrize('url', ['http://zakupki.gov.ru/223/purchase/public/download/download.html?id=123', 'https://int44.zakupki.gov.ru/223/purchase/public/download/download.html?id=123', 'https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid='+'a'*32])
def test_public_223_rejects_noncanonical_target_before_transport(tmp_path, url):
    attachment = _attachment('original.pdf', url)
    attachment.provenance = {'source_regime': '223fz'}
    result = download_procurement_attachments([attachment], target_dir=tmp_path, max_attachments=1, max_file_size_bytes=1024, max_total_size_bytes=1024, transport=lambda *_: (b'pdf', 'application/pdf'))
    assert not result.saved and result.skipped[0].error == 'url_rejected'


@pytest.mark.parametrize('status,changed,accepted', [(200,False,True),(206,False,False),(200,True,False),(302,False,False)])
def test_public_223_requires_exact_complete_response(tmp_path, monkeypatch, status, changed, accepted):
    from src.modules.tender_operator_agent_demo import attachment_downloader as mod

    url = 'https://zakupki.gov.ru/223/purchase/public/download/download.html?id=123'
    class Response:
        headers: ClassVar = {'Content-Type':'application/pdf', 'Location':url}
        def __enter__(self): return self
        def __exit__(self,*args): return False
        def geturl(self): return url+'4' if changed else url
        def read(self, limit):
            assert accepted
            return b'%PDF-1.7\nsynthetic'
    response = Response()
    response.status = status
    class Opener:
        def open(self, *a, **kw): return response
    monkeypatch.setattr(mod,'create_urllib_opener',lambda *a, **kw: Opener())
    attachment = _attachment('original.pdf',url)
    attachment.provenance = {'source_regime':'223fz'}
    result = download_procurement_attachments([attachment],target_dir=tmp_path,max_attachments=1,max_file_size_bytes=1024,max_total_size_bytes=1024)
    assert bool(result.saved) is accepted
    if accepted:
        assert result.saved[0].requires_manual_review is True
    else:
        assert result.skipped[0].error in {'public_223_response_identity_rejected','public_223_redirect_rejected'}


@pytest.mark.parametrize("provenance", [None, {}, {"source_regime": "44fz"}])
def test_223_specific_url_cannot_enter_untagged_legacy_transport(tmp_path, provenance):
    attachment = _attachment("file.pdf", "https://zakupki.gov.ru/223/purchase/public/download/download.html?id=123")
    attachment.provenance = provenance
    result = download_procurement_attachments([attachment], target_dir=tmp_path, max_attachments=1,
        max_file_size_bytes=1024, max_total_size_bytes=1024,
        transport=lambda *a: pytest.fail("untagged 223 must not fetch"))
    assert not result.saved and result.skipped[0].error == "url_rejected"


@pytest.mark.parametrize('via_error', [True, False])
def test_legacy_redirect_cannot_enter_protected_223_route(monkeypatch, via_error):
    from src.modules.tender_operator_agent_demo import attachment_downloader as mod

    source = 'https://zakupki.gov.ru/docs/file.pdf'
    target = 'https://zakupki.gov.ru/223/purchase/public/download/download.html?id=123'
    calls = []
    class Response:
        status = 302
        headers: ClassVar = {'Location':target}
        def __enter__(self): return self
        def __exit__(self,*args): return False
    class Opener:
        def open(self, request, **kwargs):
            calls.append(request.full_url)
            assert request.full_url == source, 'protected target must not be fetched'
            if via_error:
                raise HTTPError(source,302,'redirect',{'Location':target},None)
            return Response()
    monkeypatch.setattr(mod,'create_urllib_opener',lambda *a,**kw: Opener())
    with pytest.raises(AttachmentTransportError, match='redirect_url_rejected'):
        mod._default_transport(source,1024)
    assert calls == [source]
