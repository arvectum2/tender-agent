from dataclasses import replace

import pytest

from src.modules.daily_tender_run.soap_discovery.archive_acquisition_plan import (
    ArchivedControl,
    archive_acquisition_plan,
)
from src.modules.daily_tender_run.soap_discovery.archive_document_inventory import (
    HeldOriginal,
)
from tests.soap_discovery.test_archive_document_inventory import (
    BYTES,
    inventory44,
    inventory223,
    ref44,
    ref223,
    sha,
)


def ctl(inv, held=()):
    return ArchivedControl(inv, held, "a"*64, "b"*64, "notice.xml")


def plan(*values):
    return archive_acquisition_plan(values, seed_sha256="c"*64, availability_sha256="d"*64)


def test_exact_archived_reuse_never_redownload_and_plan_never_admits():
    inv = inventory44(ref44())
    ref = inv.refs[0]
    held = HeldOriginal(inv.notice_sha256, ref.url_sha256, ref.name, sha(BYTES), len(BYTES), BYTES)
    out = plan(ctl(inv, (held,)))
    assert not out["conditional_batches"]
    assert out["cases"][0]["originals"][0]["state"] == "EXACT_ARCHIVED_LOCAL_REUSE_ONLY"
    assert out["cases"][0]["first_step"].startswith("REVALIDATE_CURRENT")
    assert not out["execution_enabled"] and not out["current_live_verified"]
    assert out["provider_calls"] == out["admitted_request_cap"] == 0
    assert out == plan(ctl(inv, (held,)))


def test_exact_pin_per_batch_and_bounded_44_candidates():
    inv = inventory44(ref44())
    refs = tuple(replace(inv.refs[0], source_id=f"{i:032x}", url_sha256=sha(str(i).encode()),
                         advertised_size=8_000_000) for i in range(5))
    inv = replace(inv, refs=refs)
    out = plan(ctl(inv))
    assert [len(x["attachment_ids"]) for x in out["conditional_batches"]] == [2, 2, 1]
    assert all(x["maximum_bytes"] <= 20_000_000 for x in out["conditional_batches"])
    assert all(x["notice_sha256"] == inv.notice_sha256 for x in out["conditional_batches"])
    assert all(x["state"].startswith("BLOCKED") for x in out["conditional_batches"])


def test_223_unknown_size_zip_and_rar_hold_not_an_automatic_transport():
    inv = inventory223(ref223())
    ref = inv.refs[0]
    rar = replace(ref, source_id="b"*32, url_sha256="c"*64, name="archive.rar")
    out = plan(ctl(replace(inv, refs=(ref, rar))))
    rows = out["cases"][0]["originals"]
    assert rows[0]["advertised_bytes"] is None and rows[0]["maximum_bytes"] == 8_000_000
    assert rows[0]["processing"] == "BOUNDED_ZIP_MEMBER_REVIEW"
    assert rows[1]["state"] == "HOLD_RAR_ORIGINAL_TRANSPORT_REVIEW"
    assert len(out["conditional_batches"]) == 1


def test_cross_control_duplicate_url_never_implicitly_reused_or_queued():
    inv = inventory44(ref44())
    other = replace(inv, registry="0"*19, notice_sha256="e"*64)
    out = plan(ctl(inv), ctl(other))
    assert not out["conditional_batches"]
    assert all(row["originals"][0]["state"].startswith("DUPLICATE_URL") for row in out["cases"])
    with pytest.raises(ValueError):
        plan(ctl(inv), ctl(inv))


def test_missing_or_invalid_scope_fails_closed():
    inv = inventory44(ref44())
    with pytest.raises(ValueError):
        plan(ctl(replace(inv, refs=(inv.refs[0], inv.refs[0]))))
    with pytest.raises(ValueError):
        plan(replace(ctl(inv), archive_sha256="bad"))
    assert not plan(ctl(replace(inv, refs=None)))["conditional_batches"]
