"""Isolated fresh MI backup gate tests: no subprocess or database dispatch."""
import fcntl
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

from scripts.research import ingest_verified_geh_snapshot as ingest
from scripts.research.autonomous_runner import Blocked
from scripts.research.geh_ta_backup import SourceBinding


class GehMIPython(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o077))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.runtime = self.root / "autonomous-runner"
        self.runtime.mkdir()
        self.mi = self.root / "mi"
        self.mi.mkdir()
        self.snap = self.root / "parallel-sources" / "geh-active-refresh-20261104T050000Z"
        self.snap.mkdir(parents=True)
        self.state = self.snap / "guarded-ingest" / "state.json"
        self.entry = {"observation": {"external_id": "etp:1"}}
        self._write("capture-status.json", {"expected_pages": 1, "verified_pages": 1, "complete": True})
        self._write("gpb-geh-section-receipts.json", [{"current_page": 1, "advertised_last_page": 1}])
        self._write("verified-active-plan.json", [self.entry])
        self.backup = {"sha256": "a" * 64}
        self.gate = {"status": "pass", "backup": self.backup, "postgresql_mutated_by_preflight": False}
        self.binding = SourceBinding("42","123456789","a"*64)
        self.expected = [
            call(["/opt/homebrew/bin/python3.15", "-m", "scripts.market_intelligence.backup_pq_postgres"],
                 cwd=self.mi, timeout=330),
            call(["/opt/homebrew/bin/python3.15", "-m", "scripts.market_intelligence.verify_internal_runtime"],
                 cwd=self.mi, timeout=150),
        ]

    def _write(self, name, data):
        (self.snap / name).write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def _prove_gates_held(self):
        for filename in ("mutation-gpb.lock", "research-backup-gate.lock"):
            with (self.runtime / filename).open("a") as fp, self.assertRaises(BlockingIOError):
                fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _process(self):
        with (
            patch.multiple(ingest, ROOT=self.root, RUN=self.runtime, MI=self.mi, GPB=self.root),
            patch("scripts.research.import_gpb_geh_snapshots.replay", return_value=[self.entry]),
            patch("scripts.research.import_gpb_geh_snapshots.normalize",
                  return_value={"external_id": "etp:1", "content_hash": "a" * 64}),
            patch.object(ingest, "bound_ids", return_value={}),
            patch("scripts.research.geh_ta_backup.binding_from_environment", return_value=self.binding),
            patch("scripts.research.geh_ta_backup.verify_source"),
            patch("shutil.disk_usage", return_value=SimpleNamespace(free=32 * 1024**3)),
        ):
            ingest.process(self.snap)

    def test_fresh_backup_and_gate_use_only_python315_under_existing_locks(self):
        def cmd(args, **kwargs):
            self._prove_gates_held()
            self.assertEqual(args[0], "/opt/homebrew/bin/python3.15")
            result = self.backup if args[-1].endswith("backup_pq_postgres") else self.gate
            return json.dumps(result).encode()

        with (
            patch.object(ingest, "cmd", side_effect=cmd) as child,
            patch("scripts.research.geh_ta_backup.backup_ta_source",
                  side_effect=RuntimeError("synthetic dispatch stop")) as ta,
            self.assertRaisesRegex(RuntimeError, "synthetic dispatch stop"),
        ):
            self._process()
        self.assertEqual(child.call_args_list, self.expected)
        ta.assert_called_once_with(self.state.parent,self.binding)
        self.assertFalse((self.state.parent / "new-only.json").exists())

    def test_backup_identity_mismatch_cannot_reach_mutation(self):
        gate = self.gate | {"backup": {"sha256": "b" * 64}}
        with (
            patch.object(ingest, "cmd", side_effect=[json.dumps(self.backup), json.dumps(gate)]) as child,
            patch("scripts.research.geh_ta_backup.backup_ta_source") as ta,
            self.assertRaisesRegex(Blocked, "MI gate or fresh backup identity failed"),
        ):
            self._process()
        self.assertEqual(child.call_args_list, self.expected)
        ta.assert_not_called()
        self.assertEqual(json.loads(self.state.read_text())["status"], "blocked")
        self.assertFalse((self.state.parent / "new-only.json").exists())

    def test_operator_stop_after_gate_still_prevents_backup_and_dispatch(self):
        def cmd(args, **kwargs):
            self._prove_gates_held()
            if args[-1].endswith("verify_internal_runtime"):
                (self.runtime / "STOP").touch()
                return json.dumps(self.gate)
            return json.dumps(self.backup)

        with (
            patch.object(ingest, "cmd", side_effect=cmd) as child,
            patch("scripts.research.geh_ta_backup.backup_ta_source") as ta,
            self.assertRaisesRegex(OSError, "operator STOP before write"),
        ):
            self._process()
        self.assertEqual(child.call_args_list, self.expected)
        ta.assert_not_called()
        self.assertFalse((self.state.parent / "new-only.json").exists())
