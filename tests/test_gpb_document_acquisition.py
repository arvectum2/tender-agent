import io
import zipfile

from scripts.research.acquire_gpb_documents import valid_bytes


def test_capture_only_archive_signatures():
    assert valid_bytes(b"Rar!\x1a\x07\x01", ".rar")
    assert valid_bytes(b"7z\xbc\xaf\x27\x1c", ".7z")
    assert valid_bytes(b"PK\x03\x04", ".zip")
    assert not valid_bytes(b"<html>Denied</html>", ".zip")
    assert not valid_bytes(b"MZ", ".exe")


def test_ooxml_requires_expected_structure():
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr("word/document.xml", "<document/>")
    assert valid_bytes(raw.getvalue(), ".docx")
    assert not valid_bytes(raw.getvalue(), ".xlsx")


def test_pdf_requires_eof():
    assert valid_bytes(b"%PDF-1.7\n%%EOF", ".pdf")
    assert not valid_bytes(b"%PDF-1.7", ".pdf")


def test_equal_content_keeps_prior_source_receipts():
    import pytest

    from scripts.research.link_gpb_document_receipts import reconcile_capture_metadata

    base = {"source": "etp_gpb", "capture_status": "verified_private_original", "dp_index": None}
    prior = {**base, "capture_receipt": {"document_url": "a"}}
    new = {**base, "capture_receipts": [{"document_url": "a"}, {"document_url": "b"}]}
    assert reconcile_capture_metadata(prior, new)
    assert not reconcile_capture_metadata(new, new)
    with pytest.raises(ValueError, match="removed or changed"):
        reconcile_capture_metadata(new, prior | {"capture_receipts": [{"document_url": "b"}]})


def test_failure_codes_do_not_include_raw_exception():
    import http.client
    from urllib.error import HTTPError

    from scripts.research.acquire_gpb_documents import CaptureRejected, capture_failure

    for exc,reason in [(http.client.RemoteDisconnected('private response'),'remote_disconnected'),
                       (ValueError('private response'),'validation_unclassified'),
                       (CaptureRejected('html_response'),'html_response'),
                       (HTTPError('https://example.invalid/private',429,'private response',{},None),'http_status')]:
        r=capture_failure({'external_id':'fixture'},exc)
        assert r['failure_reason']==reason and r['capture_status']=='review'
        assert 'private' not in str(r)
    assert r['http_status']==429


def test_capture_distinguishes_html_empty_and_format(tmp_path,monkeypatch):
    from types import SimpleNamespace

    import pytest

    from scripts.research import acquire_gpb_documents as m

    row={'original_filename':'test.pdf','document_url':'https://example.invalid/file'}
    class Response:
        status=200
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def geturl(self):return row['document_url']
        def read(self,*args):return self.raw
    for raw,mime,reason in [(b'','application/pdf','empty_response'),
                            (b'<html>','text/html; charset=utf-8','html_response'),
                            (b'invalid','application/pdf','invalid_signature_or_format')]:
        res=Response();res.raw=raw;res.headers={'Content-Type':mime}
        monkeypatch.setattr(m,'build_opener',lambda *a,res=res:SimpleNamespace(open=lambda *a,**k:res))
        with pytest.raises(m.CaptureRejected) as err:m.capture(tmp_path,row)
        assert err.value.reason_code==reason
    assert not list(tmp_path.iterdir())
