from datetime import UTC, date, datetime

import pytest

from scripts.advance_soap_queue_daily_plan import extend
from src.modules.daily_tender_run.soap_discovery.backlog import load_plan
from src.modules.daily_tender_run.soap_discovery.full_queue import FullQueue
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    js,
    put,
)
from src.modules.daily_tender_run.soap_discovery.runner import cycle_lock
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

NOW = datetime(2026, 12, 27, 10, tzinfo=UTC)


@pytest.fixture
def stage(tmp_path):
    root = tmp_path.resolve()
    FullQueue.create(root / "store")
    put(root / "cycle.lock", b"")
    raw = js(
        {
            "schema": 2,
            "first_day": "2026-12-16",
            "last_day": "2026-12-25",
            "regions": ["77", "78"],
            "document_types": ["epNotificationEF2020", "purchaseNotice"],
        }
    )
    put(root / "plan.json", raw)
    return root, raw, digest(raw)


def test_dry_then_atomic_append_preserves_old_keys_and_payload(stage):
    root, raw, old = stage
    old_keys = load_plan(root, old, full=True).keys()
    proof = extend(root, old, date(2026, 12, 26), now=NOW)
    assert proof["mode"] == "DRY_RUN" and proof["added_cells"] == 4
    assert (root / "plan.json").read_bytes() == raw and not (
        root / "plan-history"
    ).exists()
    result = extend(root, old, date(2026, 12, 26), now=NOW, apply=True)
    assert result == proof | {"mode": "APPLIED"}
    assert (
        load_plan(root, result["next_sha256"], full=True).keys()[: len(old_keys)]
        == old_keys
    )
    assert (root / "plan-history" / f"{old}.json").read_bytes() == raw
    assert not list((root / "store/cells").iterdir())
    with pytest.raises(CollectionHold):
        extend(root, old, date(2026, 12, 26), now=NOW, apply=True)


def test_stop_on_future_skip_and_locked_writer(stage):
    root, raw, old = stage
    for target, clock in [
        (date(2026, 12, 27), NOW),
        (date(2026, 12, 26), datetime(2026, 12, 26, 23, tzinfo=UTC)),
    ]:
        with pytest.raises(CollectionHold):
            extend(root, old, target, now=clock, apply=True)
    with cycle_lock(root), pytest.raises(CollectionHold):
        extend(root, old, date(2026, 12, 26), now=NOW, apply=True)
    assert (root / "plan.json").read_bytes() == raw and not (
        root / "plan-history"
    ).exists()
