from datetime import UTC, datetime
from pathlib import Path

import pytest

from scripts.ops import run_dtr_one_listing_trial as m
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey

NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
K = SliceKey("PRIZ", "77", NOW.date().replace(day=29))
OTHER = SliceKey("PRIZ", "78", NOW.date().replace(day=29))


def test_guard_single_exact_cell_and_no_replay():
    def worker(root, pin, **kw):
        assert pin == "a" * 64
        check = kw["before_dispatch"]
        fresh = {"cells": [{"status": "MISSING"}] * 8}
        assert check(fresh, K)
        assert not check(fresh, OTHER)
        assert not check({"cells": [{"status": "PENDING"}] + fresh["cells"][1:]}, K)
        return {"fixture": True}

    g = m.guarded_tick("a" * 64, worker, lambda: NOW)
    kw = {"collect": True, "batch_size": 2, "before_dispatch": lambda *_: True}
    assert g(Path("/fixture"), "a" * 64, **kw) == {"fixture": True}
    with pytest.raises(CollectionHold, match="trial_dispatch_scope"):
        g(Path("/fixture"), "a" * 64, **(kw | {"batch_size": 3}))
    with pytest.raises(CollectionHold, match="trial_no_replay"):
        g(Path("/fixture"), "a" * 64, **(kw | {"first_timeout": ("fixture", "pin")}))


def test_dispatch_guard_deadline_closes():
    def worker(root, pin, **kw):
        assert not kw["before_dispatch"]({"cells": [{"status": "MISSING"}] * 8}, K)
        return {"fixture": "closed"}

    g = m.guarded_tick("a" * 64, worker, lambda: m.DEADLINE)
    assert g(
        Path("/fixture"),
        "a" * 64,
        collect=True,
        batch_size=1,
        before_dispatch=lambda *_: True,
    ) == {"fixture": "closed"}


def test_existing_claim_rejects_even_before_queue_access(tmp_path):
    home = tmp_path / "trial"
    home.mkdir()
    (home / "ONE-LISTING-CLAIM.json").write_text("{}")
    with pytest.raises(CollectionHold, match="trial_previous_state"):
        m.assert_initial_scope(home, tmp_path / "does-not-exist", b"{}", now=NOW)
