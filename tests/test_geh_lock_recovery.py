"""Isolated proof for the GEH source lock path and admission failure state."""

import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scripts.research import ingest_verified_geh_snapshot as ingest
from scripts.research.geh_ta_backup import SourceBinding
from scripts.research import source_write_locks as source_locks


class GehLockRecovery(unittest.TestCase):
    def setUp(self):
        self.addCleanup(os.umask, os.umask(0o077))
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime = self.root / "autonomous-runner"
        self.runtime.mkdir()
        self.snapshot = self.root / "parallel-sources" / "geh-active-refresh-20261227T021505Z"
        self.snapshot.mkdir(parents=True)
        self._write("capture-status.json", {"expected_pages": 1, "verified_pages": 1, "complete": True})
        self._write(
            "gpb-geh-section-receipts.json",
            [{"current_page": 1, "advertised_last_page": 1}],
        )
        self._write("verified-active-plan.json", [])
        self.state = self.snapshot / "guarded-ingest" / "state.json"

    def _write(self, name, data):
        (self.snapshot / name).write_text(json.dumps(data, ensure_ascii=False, indent=2))

    def test_recovered_module_matches_activated_writer_contract(self):
        self.assertIs(ingest.locks(), source_locks)
        self.assertEqual(
            hashlib.sha256(Path(source_locks.__file__).read_bytes()).hexdigest(),
            "5d83a1abdd695355d973f34c68a1b19e12910146acc65b1b32914b1ae7ffba4d",
        )

    def _cross_process_lock(self, name, mode):
        # Distinct process proves compatibility with existing source writers.
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                (
                    "import fcntl,sys; from pathlib import Path\n"
                    "try:\n"
                    " with Path(sys.argv[1]).open('a') as fp:\n"
                    "  fcntl.flock(fp, int(sys.argv[2]) | fcntl.LOCK_NB)\n"
                    "except BlockingIOError:\n"
                    " sys.exit(3)\n"
                ),
                str(self.runtime / name),
                str(mode),
            ],
            capture_output=True,
            check=False,
            timeout=5,
        )
        return proc.returncode

    def test_scope_compatibility_fence_and_backup_lock(self):
        with source_locks.source_guard(self.runtime, "gpb", lambda: False):
            self.assertEqual(self._cross_process_lock("mutation-gpb.lock", fcntl.LOCK_EX), 3)
            self.assertEqual(self._cross_process_lock("mutation.lock", fcntl.LOCK_EX), 3)
            self.assertEqual(self._cross_process_lock("mutation.lock", fcntl.LOCK_SH), 0)
            self.assertEqual(self._cross_process_lock("mutation-sibur.lock", fcntl.LOCK_EX), 0)
            self.assertEqual(self._cross_process_lock("fresh-procurement-priority.lock", fcntl.LOCK_EX), 0)
            with source_locks.backup_guard(self.runtime, lambda: False):
                self.assertEqual(
                    self._cross_process_lock("research-backup-gate.lock", fcntl.LOCK_EX), 3
                )
        self.assertEqual(self._cross_process_lock("mutation-gpb.lock", fcntl.LOCK_EX), 0)

    def _process(self):
        with (
            patch.multiple(ingest, ROOT=self.root, RUN=self.runtime),
            patch("scripts.research.import_gpb_geh_snapshots.replay", return_value=[]),
            patch("shutil.disk_usage", return_value=SimpleNamespace(free=32 * 1024**3)),
            patch("builtins.print"),
            patch("scripts.research.geh_ta_backup.binding_from_environment", return_value=SourceBinding("42","123456789","a"*64)),
            patch("scripts.research.geh_ta_backup.verify_source"),
        ):
            ingest.process(self.snapshot)

    def test_zero_new_finishes_under_real_locks_without_mutation(self):
        with patch.object(ingest, "bound_ids", return_value={}) as read_ids, patch.object(ingest, "cmd") as cmd:
            self._process()
        read_ids.assert_called_once_with(SourceBinding("42","123456789","a"*64))
        cmd.assert_not_called()
        state = json.loads(self.state.read_text())
        self.assertEqual((state["status"], state["stage"]), ("completed", "no_new"))
        self.assertTrue(state["old_rows_unchanged"])
        self.assertEqual(state["inserted"], 0)
        self.assertFalse((self.state.parent / "new-only.json").exists())

    def test_loader_failure_is_terminal_before_mutation(self):
        with (
            patch.object(ingest, "locks", side_effect=FileNotFoundError("lock module unavailable")),
            patch.object(ingest, "bound_ids") as read_ids,
            patch.object(ingest, "cmd") as cmd,
            self.assertRaises(FileNotFoundError),
        ):
            self._process()
        read_ids.assert_not_called()
        cmd.assert_not_called()
        state = json.loads(self.state.read_text())
        self.assertEqual((state["status"], state["stage"]), ("blocked", "preflight"))
        self.assertEqual(state["error_type"], "FileNotFoundError")

    def test_stop_blocks_before_any_database_boundary(self):
        (self.runtime / "STOP").touch()
        with (
            patch.object(ingest, "bound_ids") as read_ids,
            patch.object(ingest, "cmd") as cmd,
            self.assertRaises(source_locks.LockStopped),
        ):
            self._process()
        read_ids.assert_not_called()
        cmd.assert_not_called()
        self.assertEqual(json.loads(self.state.read_text())["status"], "blocked")
