import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from src.modules.tender_operator_agent_demo import eis_integration_binary as m

NUMBER = "1" * 19
UID1 = "A" * 32
UID2 = "B" * 32
NS = "http://zakupki.gov.ru/oos/export/1"
EP = "http://zakupki.gov.ru/oos/EPtypes/1"
COMMON = "http://zakupki.gov.ru/oos/common/1"
BASE = "http://zakupki.gov.ru/oos/base/1"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PDF = b"%PDF-1.4\nfixture\n%%EOF"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def word(*, extra=None):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(
            "[Content_Types].xml",
            '<Types><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>',
        )
        z.writestr(
            "word/document.xml",
            f'<w:document xmlns:w="{W}"><w:body><w:p><w:r><w:t>One</w:t><w:tab/><w:t>line</w:t></w:r><w:r><w:p><w:r><w:t>Nested</w:t></w:r></w:p></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>Table</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>',
        )
        if extra:
            z.writestr(extra, b"fixture")
    return out.getvalue()


DOCX = word()


def ref(uid, name, size, *, url=None, extra=""):
    url = url or m.HOST + uid
    return f"<c:attachmentInfo><c:publishedContentId>{uid}</c:publishedContentId><c:fileName>{name}</c:fileName><c:fileSize>{size}</c:fileSize><c:url>{url}</c:url><c:docKindInfo><b:code>POD</b:code><b:name>Scope</b:name></c:docKindInfo>{extra}</c:attachmentInfo>"


def xml(*attachments):
    return (
        f'<export xmlns="{NS}" xmlns:e="{EP}" xmlns:c="{COMMON}" xmlns:b="{BASE}"><epNotificationEF2020><e:versionNumber>1</e:versionNumber><e:commonInfo><e:purchaseNumber>{NUMBER}</e:purchaseNumber></e:commonInfo><e:attachmentsInfo>'
        + "".join(attachments)
        + "</e:attachmentsInfo></epNotificationEF2020></export>"
    ).encode()


def valid():
    return xml(ref(UID1, "scope.docx", len(DOCX)), ref(UID2, "notice.pdf", len(PDF)))


def plan(raw):
    return m.prepare_inventory(
        raw, number=NUMBER, version=1, expected_notice_sha256=sha(raw)
    )


def acquire(raw, stage, fn, ids=(UID1, UID2), pin=None):
    return m.acquire_approved(
        raw,
        number=NUMBER,
        version=1,
        expected_notice_sha256=sha(raw),
        independently_admitted_plan_sha256=pin or plan(raw).plan_sha256,
        approved_attachment_ids=ids,
        private_stage=stage,
        transport=fn,
    )


class InventoryTests(unittest.TestCase):
    def test_exact_and_metadata_no_raw_url(self):
        p = plan(valid())
        self.assertEqual(p.metadata()["advertised_count"], 2)
        self.assertEqual(p.files[0].advertised_size, len(DOCX))
        self.assertEqual(p.files[0].document_kind_code, "POD")
        self.assertEqual(p.files[0].document_id, UID1)
        self.assertFalse(p.metadata()["current_live_status_verified"])
        self.assertFalse(p.metadata()["source_admitted"])
        self.assertNotIn("https://", json.dumps(p.metadata()))
        self.assertEqual(p.plan_sha256, plan(valid()).plan_sha256)

    def test_wrong_context_path_foreign_namespace_and_duplicate(self):
        raws = [
            xml(ref(UID1, "scope.docx", len(DOCX), url="https://example.com/" + UID1)),
            xml(ref(UID1, "scope.docx", len(DOCX), url=m.HOST + UID2)),
            xml(ref(UID1, "scope.docx", len(DOCX), url=m.HOST + UID1 + "?secret=x")),
            xml(ref(UID1, "../scope.docx", len(DOCX))),
            xml(
                ref(UID1, "scope.docx", len(DOCX)),
                ref(UID1.lower(), "other.docx", len(DOCX)),
            ),
            valid().replace(EP.encode(), b"urn:evil"),
            valid().replace(NS.encode(), BASE.encode()),
            valid()
            .replace(b"<epNotificationEF2020>", b"<e:epNotificationEF2020>")
            .replace(b"</epNotificationEF2020>", b"</e:epNotificationEF2020>"),
            valid().replace(b"e:purchaseNumber", b"b:purchaseNumber"),
            valid().replace(b"c:attachmentInfo", b"e:attachmentInfo"),
            valid().replace(b"c:publishedContentId", b"e:publishedContentId"),
            valid().replace(b"b:code", b"c:code"),
            b"<!DOCTYPE export>" + valid(),
            valid().replace(b"<e:versionNumber>1", b"<e:versionNumber>2"),
        ]
        for raw in raws:
            with self.subTest(), self.assertRaises((m.SourceScopeError, ValueError)):
                plan(raw)
        with self.assertRaises(m.SourceScopeError):
            m.prepare_inventory(
                valid(), number=NUMBER, version=1, expected_notice_sha256="0" * 64
            )
        with self.assertRaises(m.SourceScopeError):
            m.prepare_inventory(
                valid(), number="2" * 19, version=1, expected_notice_sha256=sha(valid())
            )

    def test_unsupported_and_size_visible_not_eligible(self):
        p = plan(
            xml(
                ref(UID1, "opaque.sig", 123),
                ref(UID2, "huge.docx", m.MAX_FILE_BYTES + 1),
            )
        )
        self.assertEqual(len(p.files), 2)
        self.assertTrue(all(x.eligibility == "REVIEW_FORMAT_OR_SIZE" for x in p.files))


class AcquisitionTests(unittest.TestCase):
    def test_exact_one_call_each_no_replay_and_readback(self):
        calls = []

        def fn(r):
            calls.append(r.document_id)
            return m.BinaryResponse(
                200, "application/download", DOCX if r.document_id == UID1 else PDF
            )

        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            result = acquire(valid(), p, fn)
            self.assertEqual(calls, [UID1, UID2])
            self.assertTrue(result["all_advertised_originals_complete"])
            self.assertFalse(result["required_packet_complete"])
            self.assertFalse(result["current_live_status_verified"])
            self.assertEqual((p / "originals" / (UID1 + ".docx")).read_bytes(), DOCX)
            self.assertEqual((p / "originals" / (UID2 + ".pdf")).read_bytes(), PDF)
            self.assertEqual(
                (p / "originals" / (UID1 + ".docx")).stat().st_mode & 0o777, 0o600
            )
            self.assertNotIn("https://", json.dumps(result))
            with self.assertRaises(FileExistsError):
                acquire(valid(), p, fn)
            self.assertEqual(calls, [UID1, UID2])

    def test_denial_html_wrong_size_no_second_call(self):
        for response in (
            m.BinaryResponse(403, "", b""),
            m.BinaryResponse(302, "", b"", True),
            m.BinaryResponse(200, "text/html", DOCX),
            m.BinaryResponse(200, "application/download", DOCX + b"x"),
            m.BinaryResponse(200, "application/download", b"X" * len(DOCX)),
        ):
            calls = []
            with tempfile.TemporaryDirectory() as t:

                def fn(r, calls=calls, response=response):
                    calls.append(r.document_id)
                    return response

                out = acquire(valid(), Path(t).resolve(), fn)
                self.assertEqual(calls, [UID1])
                self.assertEqual(out["saved_count"], 0)
                self.assertFalse(out["all_advertised_originals_complete"])
                self.assertEqual(out["files"][1]["disposition"], "NOT_ATTEMPTED")

    def test_invalid_scope_before_transport(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            calls = []

            def fn(r):
                calls.append(r)

            with self.assertRaises(m.SourceScopeError):
                acquire(valid(), p, fn, pin="f" * 64)
            with self.assertRaises(m.SourceScopeError):
                acquire(valid(), p, fn, ids=("C" * 32,))
            p.chmod(0o755)
            with self.assertRaises(m.SourceScopeError):
                acquire(valid(), p, fn)
            self.assertFalse(calls)
            self.assertFalse((p / "ATTACHMENT-ATTEMPT.json").exists())

    def test_stage_or_originals_replaced_during_transport_no_receipt(self):
        for replace_stage in (False, True):
            with tempfile.TemporaryDirectory() as t:
                parent = Path(t).resolve()
                stage = parent / "stage"
                stage.mkdir(mode=0o700)
                calls = []

                def transport(
                    ref,
                    calls=calls,
                    stage=stage,
                    replace_stage=replace_stage,
                    parent=parent,
                ):
                    calls.append(ref.document_id)
                    original = stage if replace_stage else stage / "originals"
                    original.rename(parent / "held")
                    original.mkdir(mode=0o700)
                    return m.BinaryResponse(200, "application/download", DOCX)

                with self.assertRaises(m.SourceScopeError):
                    acquire(valid(), stage, transport)
                self.assertEqual(calls, [UID1])
                self.assertFalse(any(parent.rglob("ATTACHMENT-RESULT.json")))
                self.assertFalse(any(parent.rglob(UID1 + ".docx")))

    def test_partial_saved_then_wrong_format(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t).resolve()
            out = acquire(
                valid(),
                p,
                lambda r: m.BinaryResponse(
                    200,
                    "application/download",
                    DOCX if r.document_id == UID1 else b"Z" * len(PDF),
                ),
            )
            self.assertEqual(out["saved_count"], 1)
            self.assertFalse(out["all_advertised_originals_complete"])
            self.assertEqual((p / "originals" / (UID1 + ".docx")).read_bytes(), DOCX)
            self.assertFalse((p / "originals" / (UID2 + ".pdf")).exists())

    def test_archive_traversal_and_macro_rejected(self):
        for extra in ("../escape", "word/vbaProject.bin"):
            b = word(extra=extra)
            r = xml(ref(UID1, "scope.docx", len(b)))
            with tempfile.TemporaryDirectory() as t:
                out = acquire(
                    r,
                    Path(t).resolve(),
                    lambda _, payload=b: m.BinaryResponse(
                        200, "application/download", payload
                    ),
                    ids=(UID1,),
                )
                self.assertEqual(out["saved_count"], 0)


class ExtractTests(unittest.TestCase):
    def test_exact_locators_nested_table_and_bounded(self):
        out = m.extract_docx_blocks(DOCX, expected_original_sha256=sha(DOCX))
        self.assertEqual(
            [b["literal"] for b in out["blocks"]], ["One\tline", "Nested", "Table"]
        )
        self.assertEqual(
            [b["locator"] for b in out["blocks"]],
            [
                "word/document.xml:paragraph[1]",
                "word/document.xml:paragraph[2]",
                "word/document.xml:paragraph[3]",
            ],
        )
        self.assertTrue(all(x["artifact_sha256"] == sha(DOCX) for x in out["blocks"]))
        self.assertFalse(out["semantic_extraction_complete"])
        short = m.extract_docx_blocks(
            DOCX, expected_original_sha256=sha(DOCX), max_blocks=1
        )
        self.assertTrue(short["truncated"])
        self.assertFalse(short["paragraph_projection_complete"])
        self.assertEqual(short["nonempty_paragraph_count"], 3)
        with self.assertRaises(m.SourceScopeError):
            m.extract_docx_blocks(DOCX, expected_original_sha256="a" * 64)

    def test_media_not_full_extraction(self):
        data = word(extra="word/media/image.png")
        out = m.extract_docx_blocks(data, expected_original_sha256=sha(data))
        self.assertEqual(out["unextracted_embedded_or_comment_part_count"], 1)
        self.assertFalse(out["semantic_extraction_complete"])

    def test_transport_exact_once_no_redirect_credentials(self):
        ref1 = plan(valid()).files[0]

        class Opener:
            def open(self, request, timeout):
                self.request = request
                self.timeout = timeout
                raise HTTPError(request.full_url, 403, "denied", None, None)

        op = Opener()
        with patch.object(m, "create_urllib_opener", return_value=op) as f:
            r = m.ordinary_public_binary_transport(ref1)
        self.assertEqual(r.status, 403)
        self.assertEqual(op.request.full_url, m.HOST + UID1)
        self.assertEqual(op.request.get_method(), "GET")
        self.assertFalse(op.request.has_header("Authorization"))
        self.assertFalse(op.request.has_header("Cookie"))
        f.assert_called_once_with(
            m.HOST + UID1, follow_redirects=False, source_direct_connection=True
        )
