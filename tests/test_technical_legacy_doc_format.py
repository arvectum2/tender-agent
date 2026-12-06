"""Legacy DOC must never fall back to plain text auto-detection."""
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.research import technical_document_evidence as m
from scripts.research.run_technical_evidence import review_extract

CFB = bytes.fromhex("d0cf11e0a1b11ae1")
TEXTUTIL = Path("/usr/bin/textutil")


@pytest.mark.parametrize("tail", [b"bad", b" SYNTHETIC", " УКРМ".encode()])
def test_truncated_cfb_refused_before_decoder(tmp_path, tail):
    path = tmp_path / "broken.doc"
    raw = CFB + tail
    path.write_bytes(raw)
    with patch.object(m, "archive_stream", return_value=b"fallback") as decoder:
        result = review_extract(path, m.digest(raw))
    assert result["status"] == "review" and not result["parts"]
    decoder.assert_not_called()
    assert path.read_bytes() == raw


@pytest.mark.skipif(not TEXTUTIL.is_file(), reason="native macOS textutil required")
def test_native_valid_doc_and_forced_format(tmp_path):
    src = tmp_path / "fixture.txt"
    src.write_text("SYNTHETIC", encoding="utf8")
    doc = tmp_path / "fixture.doc"
    subprocess.run([str(TEXTUTIL), "-convert", "doc", "-strip", "-output",
                    str(doc), str(src)], check=True, capture_output=True, timeout=10)
    raw = doc.read_bytes()
    assert raw.startswith(CFB)
    with patch.object(m, "archive_stream", wraps=m.archive_stream) as decoder:
        result = m.extract(doc, m.digest(raw))
    assert result["status"] == "extracted"
    assert result["parts"][0]["part"] == "legacy_doc_text"
    assert decoder.call_args.args[0][:5] == [
        str(TEXTUTIL), "-format", "doc", "-convert", "txt"]
    assert doc.read_bytes() == raw


@pytest.mark.skipif(not TEXTUTIL.is_file(), reason="native macOS textutil required")
def test_native_non_word_cfb_not_auto_detected(tmp_path):
    # Full-sized malformed input with CFB magic and text, not a Word file.
    path = tmp_path / "broken.doc"
    raw = (CFB + b" SYNTHETIC").ljust(1024, b" ")
    path.write_bytes(raw)
    result = review_extract(path, m.digest(raw))
    assert result["status"] == "review" and not result["parts"]
    assert path.read_bytes() == raw


def test_forced_decoder_no_text_is_review(tmp_path):
    path = tmp_path / "fixture.doc"
    raw = CFB.ljust(512, b"\0")
    path.write_bytes(raw)
    with patch.object(m, "archive_stream", return_value=b"  \n") as decoder:
        result = review_extract(path, m.digest(raw))
    assert result["status"] == "review" and not result["parts"]
    assert decoder.call_args.args[0][:6] == [
        str(TEXTUTIL), "-format", "doc", "-convert", "txt", "-stdout"]
    assert path.read_bytes() == raw


def test_mislabeled_ooxml_unchanged(tmp_path):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<document><p><t>SYNTHETIC</t></p></document>")
    path = tmp_path / "fixture.doc"
    raw = buf.getvalue()
    path.write_bytes(raw)
    with patch.object(m, "archive_stream") as decoder:
        result = m.extract(path, m.digest(raw))
    assert result["status"] == "extracted"
    assert result["parts"][0]["chars"] == 9
    decoder.assert_not_called()
    assert path.read_bytes() == raw


def test_bad_doc_does_not_poison_valid_zip_sibling(tmp_path):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", "<document><p><t>SYNTHETIC</t></p></document>")
    good = buf.getvalue()
    path = tmp_path / "fixture.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("bad.doc", CFB + b"bad")
        z.writestr("good.docx", good)
    raw = path.read_bytes()
    with patch.object(m, "archive_stream") as decoder:
        result = m.extract(path, m.digest(raw))
    assert result["status"] == "partial_review"
    assert len(result["parts"]) == 1
    assert result["parts"][0]["member"] == "good.docx"
    assert result["parts"][0]["member_sha256"] == m.digest(good)
    assert result["review"] == [{"member": "bad.doc", "reason": "truncated legacy DOC header"}]
    decoder.assert_not_called()
    assert path.read_bytes() == raw
