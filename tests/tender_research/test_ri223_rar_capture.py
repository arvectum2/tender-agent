import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event, Lock

import pytest

from src.tender_research.providers import ri223_rar_capture as capture
from src.tender_research.providers import ri223_rar_members as rar
from tests.soap_discovery.test_archive_document_inventory import UID, ref223, sha
from tests.tender_research.test_ri223_rar_members import _mock_listing

ORIGINAL = b"Rar!\x1a\x07\x01\x00" + b"synthetic fixture"
SOURCE_AT = datetime(2026, 12, 29, tzinfo=UTC)
OBSERVED_AT = datetime(2026, 12, 30, tzinfo=UTC)


def prepare(**changes):
    raw = ref223().replace(b"spec.zip", b"spec.rar")
    kwargs = {
        "registry": "32612345678",
        "edition": 1,
        "notice_sha256": sha(raw),
        "source_archive_sha256": "a" * 64,
        "source_chain_sha256": "b" * 64,
        "source_observed_at": SOURCE_AT,
        "source_id": UID,
        "maximum_bytes": 1000,
        "enabled": True,
    }
    kwargs.update(changes)
    return capture.prepare_rar_capture(raw, **kwargs)


def observe(receiver, **changes):
    kwargs = {
        "independently_admitted_plan_sha256": receiver.plan_sha256,
        "final_url": receiver.request_url,
        "status": 200,
        "content_type": "application/octet-stream",
        "content": ORIGINAL,
        "direct": True,
        "redirected": False,
        "observed_at": OBSERVED_AT,
        "trusted_now": OBSERVED_AT,
    }
    kwargs.update(changes)
    return receiver.observe_verified_direct(**kwargs)


def test_default_disabled_and_exact_source_required():
    assert prepare(enabled=False) is None
    for changes in (
        {"source_id": "b" * 32},
        {"edition": 2},
        {"notice_sha256": "c" * 64},
        {"maximum_bytes": capture.MAX_ORIGINAL_BYTES + 1},
        {"source_chain_sha256": "not a pin"},
        {"registry": "0" * 11},
    ):
        with pytest.raises(ValueError):
            prepare(**changes)


@pytest.mark.parametrize("magic", [b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00"])
def test_exact_receiver_preserves_original_and_one_stock_extraction(monkeypatch, magic):
    receiver = prepare()
    content = magic + b"synthetic fixture"
    calls = []

    def inspect(path):
        calls.append(path)
        assert path.read_bytes() == content
        return (rar.Ri223RarMember("docs/spec.pdf", "spec.pdf", b"%PDF-fixture"),)

    monkeypatch.setattr(capture, "extract_ri223_rar_members", inspect)
    out = observe(receiver, content=content)
    body = json.loads(out.receipt)
    assert sha(out.receipt) == out.receipt_sha256
    assert out.original == content and body["original_sha256"] == sha(content)
    assert body["member_status"] == "ALL_SUPPORTED_MEMBERS_STREAMED"
    assert body["members"][0]["content_sha256"] == sha(b"%PDF-fixture")
    assert (
        body["published_utc"] is None
    )  # this archival fixture has an unknown absolute time
    assert not body["current_live_verified"] and not body["full_extraction_verified"]
    assert not body["registration_authorized"] and not body["index_authorized"]
    assert len(calls) == 1 and not calls[0].exists()
    with pytest.raises(ValueError):
        observe(receiver, content=content)
    assert len(calls) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"status": 302},
        {"status": 429},
        {"direct": False},
        {"redirected": True},
        {"final_url": "https://evil.example/file"},
        {"content_type": "text/html"},
        {"content": b"<html>challenge</html>"},
        {"content": b"Rar!\x1a\x07\x01\x01"},
        {"content": b"Rar!\x1a\x07\x00"},
        {"content": ORIGINAL + b"x" * 1024},
        {"observed_at": datetime(2020, 1, 1, tzinfo=UTC)},
        {"trusted_now": SOURCE_AT},
        {"observed_at": datetime(2026, 12, 30)},
    ],
)
def test_invalid_response_never_reaches_extractor_and_no_replay(monkeypatch, changes):
    receiver = prepare()
    monkeypatch.setattr(
        capture,
        "extract_ri223_rar_members",
        lambda *_: pytest.fail("unexpected extraction"),
    )
    with pytest.raises(ValueError):
        observe(receiver, **changes)
    with pytest.raises(ValueError):
        observe(receiver)


def test_admitted_plan_must_match(monkeypatch):
    receiver = prepare()
    monkeypatch.setattr(
        capture,
        "extract_ri223_rar_members",
        lambda *_: pytest.fail("unexpected extraction"),
    )
    with pytest.raises(ValueError):
        observe(receiver, independently_admitted_plan_sha256="f" * 64)
    assert receiver.attempted is False


@pytest.mark.parametrize(
    "name,metadata",
    [
        ("../outside.pdf", "-rw-r--r-- 0 0 0 5 Jan 1 00:00 ../outside.pdf"),
        ("safe.pdf", "lrw-r--r-- 0 0 0 5 Jan 1 00:00 safe.pdf"),
        ("safe.pdf", "-rw-r--r-- 0 0 0 5 Jan 1 00:00 safe.pdf link to /etc/passwd"),
        ("safe.pdf", "-rw-r--r-- 0 0 0 5 Jan 1 00:00 other.pdf"),
        (
            "safe.pdf",
            f"-rw-r--r-- 0 0 0 {rar.MAX_MEMBER_BYTES + 1} Jan 1 00:00 safe.pdf",
        ),
        (
            "safe.pdf",
            f"-rw-r--r-- 0 0 0 {len(ORIGINAL) * rar.MAX_EXPANSION_RATIO + 1} Jan 1 00:00 safe.pdf",
        ),
        ("nested.zip", "-rw-r--r-- 0 0 0 5 Jan 1 00:00 nested.zip"),
    ],
)
def test_unsafe_archive_held_original_but_no_children(monkeypatch, name, metadata):
    _mock_listing(monkeypatch, [name], [metadata])
    monkeypatch.setattr(
        rar, "_stream_member", lambda *_: pytest.fail("must refuse before streaming")
    )
    out = observe(prepare())
    body = json.loads(out.receipt)
    assert body["member_status"] == "NEEDS_REVIEW"
    assert out.original == ORIGINAL and out.members == ()
    assert body["members"] == [] and not body["index_authorized"]


def test_aware_notice_publication_requires_valid_chronology():
    raw = (
        ref223()
        .replace(b"spec.zip", b"spec.rar")
        .replace(b"2026-12-06T09:00:00", b"2026-12-31T09:00:00+03:00")
    )
    with pytest.raises(ValueError, match="predates publication"):
        capture.prepare_rar_capture(
            raw,
            registry="32612345678",
            edition=1,
            notice_sha256=sha(raw),
            source_archive_sha256="a" * 64,
            source_chain_sha256="b" * 64,
            source_observed_at=SOURCE_AT,
            source_id=UID,
            maximum_bytes=1000,
            enabled=True,
        )


def test_concurrent_receipts_must_claim_once_before_processing(monkeypatch):
    receiver = prepare()
    first_read = Event()
    second_lock_wait = Event()
    allow_first_claim = Event()
    lock = Lock()
    lock_entries = []
    calls = []
    original_getattribute = capture.PreparedRarCapture.__getattribute__

    class TracedLock:
        def __enter__(self):
            lock_entries.append(True)
            if len(lock_entries) == 2:
                second_lock_wait.set()
            lock.acquire()

        def __exit__(self, *args):
            lock.release()

    def read(self, name):
        value = original_getattribute(self, name)
        if self is receiver and name == "attempted" and not value:
            first_read.set()
            assert allow_first_claim.wait(5)
        return value

    def inspect(path):
        calls.append(path.read_bytes())
        return (rar.Ri223RarMember("spec.pdf", "spec.pdf", b"fixture"),)

    object.__setattr__(receiver, "_claim_lock", TracedLock())
    monkeypatch.setattr(capture.PreparedRarCapture, "__getattribute__", read)
    monkeypatch.setattr(capture, "extract_ri223_rar_members", inspect)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(observe, receiver, content=ORIGINAL + b"first")
        try:
            assert first_read.wait(5)
            second = pool.submit(observe, receiver, content=ORIGINAL + b"second")
            # Deterministically pause at the previously racy first read;
            # second callback must be waiting for the same atomic claim.
            assert second_lock_wait.wait(5)
        finally:
            allow_first_claim.set()
        out = first.result(timeout=5)
        with pytest.raises(ValueError, match="repeated"):
            second.result(timeout=5)
    assert calls == [ORIGINAL + b"first"]
    assert out is receiver.result
    assert out.original == ORIGINAL + b"first"
    assert prepare()._claim_lock is not receiver._claim_lock
