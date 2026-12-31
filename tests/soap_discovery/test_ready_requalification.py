"""Offline synthetic archive and exact completion boundary tests."""
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from scripts.run_dtr_soap_shadow import group_dispatch_diagnostic
from src.modules.daily_tender_run.soap_discovery import full_queue, ready_requalification as requal
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold, ident, js, put
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import BASE44, EP, NS44, digest

NOW = datetime(2026, 12, 31, 10, tzinfo=UTC)
K = SliceKey("PRIZ", "77", date(2026, 12, 29), "epNotificationEF2020")


class Fixture:
    urls = tuple(f"https://int.zakupki.gov.ru/{i}.zip" for i in range(3))

    def __init__(self):
        self.calls = []

    def list(self, key):
        self.calls.append("LIST")
        return "completed", self.urls

    def download(self, url, cap):
        self.calls.append(url)
        n = self.urls.index(url)
        xml = f'''<export xmlns="{NS44}"><epNotificationEF2020><versionNumber xmlns="{EP}">1</versionNumber><commonInfo xmlns="{EP}"><purchaseNumber>{n+1:019d}</purchaseNumber><purchaseObjectInfo>Test</purchaseObjectInfo><publishDTInEIS>2026-12-29T10:00:00+03:00</publishDTInEIS></commonInfo><notificationInfo xmlns="{EP}"><procedureInfo><collectingInfo><endDT>2027-01-12T10:30:00+05:00</endDT></collectingInfo></procedureInfo><contractConditionsInfo><maxPriceInfo><maxPrice>125.50</maxPrice><currency><code xmlns="{BASE44}">RUB</code></currency></maxPriceInfo></contractConditionsInfo></notificationInfo></epNotificationEF2020></export>'''.encode()
        b = BytesIO()
        with ZipFile(b, "w", compression=ZIP_DEFLATED) as zip:
            for i in range(68):
                zip.writestr(f"notice-{i}.xml", xml.replace(f"{n+1:019d}".encode(), f"{n*68+i+1:019d}".encode()))
        return b.getvalue()


class ReadyRequalification(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.queue = self.root / "queue"
        self.queue.mkdir(mode=0o700)
        self.q = full_queue.FullQueue.create(self.queue / "store")
        keydir = self.root / "keys"
        keydir.mkdir(mode=0o700)
        key = keydir / "fixture"
        put(key, b"k" * 32)
        self.t = Fixture()

        def before_commit(path, data):
            if path.name == "complete-v2.json":
                raise CollectionHold("synthetic_stop_before_seal")
            return put(path, data)

        with patch.object(full_queue, "put", before_commit):
            with self.assertRaisesRegex(CollectionHold, "synthetic_stop_before_seal"):
                self.q.batch(K, self.t, key_file=key, clock=lambda: NOW, batch_size=3)

        self.cell = self.q._cell(K)
        self.row = {"slice": ident(K), **self.q.status(K, now=NOW)}
        self.assertEqual(self.row["status"], "READY")
        self.ledger = digest(js(requal.roster(self.cell, 3)))
        self.calls = list(self.t.calls)

    def files(self):
        return {str(x.relative_to(self.queue)): x.read_bytes()
                for x in self.queue.rglob("*") if x.is_file()}

    def test_exact_seal_readonly_then_fixture_commit(self):
        before = self.files()
        with patch.object(full_queue.FullQueue, "_urls", side_effect=AssertionError("no secret")), \
             patch.object(full_queue.FullQueue, "_capture", side_effect=AssertionError("no provider")):
            seal, e = requal.propose_ready_seal(self.queue, K, self.row, self.ledger, now=NOW)
        self.assertEqual(before, self.files())
        self.assertEqual(self.calls, self.t.calls)
        self.assertEqual(e["provider_calls"], 0)
        self.assertFalse(e["queue_changed"])
        self.assertEqual(e["documents"], 204)
        # This commit is only a synthetic test, not a production write.
        put(self.cell / "complete-v2.json", seal)
        self.assertEqual(self.q.status(K, now=NOW)["status"], "VERIFIED")
        with self.assertRaisesRegex(CollectionHold, "ready_roster"):
            requal.propose_ready_seal(self.queue, K, self.row, self.ledger, now=NOW)

    def test_old_ledger_mismatch(self):
        with self.assertRaisesRegex(CollectionHold, "ready_ledger"):
            requal.propose_ready_seal(self.queue, K, self.row, "0"*64, now=NOW)
        self.assertFalse((self.cell / "complete-v2.json").exists())

    def test_blob_tamper_no_seal(self):
        blob = next(self.q.store.blobs.iterdir())
        blob.write_bytes(blob.read_bytes() + b"tamper")
        with self.assertRaises(CollectionHold):
            requal.propose_ready_seal(self.queue, K, self.row, self.ledger, now=NOW)
        self.assertFalse((self.cell / "complete-v2.json").exists())

    def test_counter_and_scope_fail_closed(self):
        for row in ({**self.row, "documents": 205}, {**self.row, "status":"HOLD"}):
            with self.assertRaises(CollectionHold):
                requal.propose_ready_seal(self.queue, K, row, self.ledger, now=NOW)
        self.assertFalse((self.cell / "complete-v2.json").exists())

    def test_incident_pins_and_original_hold_preserved(self):
        h = self.root / "home"
        h.mkdir(mode=0o700)
        (h / "journal").mkdir(mode=0o700)
        j = h / "journal" / requal.TICK
        j.mkdir(mode=0o700)
        plan = b"synthetic-plan"
        put(self.queue / "plan.json", plan)
        stamp = "2026-12-31T09:32:43.245299+00:00"
        hold = js({"at_utc": stamp, "reason":"SOURCE_OR_DISPATCH_REVIEW_REQUIRED"})
        intent = js({"at_utc":stamp, "plan_sha256":digest(plan)})
        terminal = js({"tick_at_utc":stamp, "tick_intent_sha256":digest(intent),
                       "status":"HOLD", "current_market_complete":False,
                       "plan_sha256":digest(plan), "coverage":{"cells":[self.row]},
                       "finite_group_ledger":{ident(K):self.ledger}})
        put(h / "HOLD", hold)
        put(h / "latest.json", terminal)
        put(j / "intent.json", intent)
        put(j / "result.json", terminal)
        with patch.multiple(requal, KEY=K, HOLD_PIN=digest(hold),
                            TERMINAL_PIN=digest(terminal), INTENT_PIN=digest(intent)), \
             patch.object(requal.finite_group, "PLAN_PIN", digest(plan)):
            seal, e = requal.prepare_incident(h, self.queue, now=NOW)
            self.assertEqual(e["documents"], 204)
            self.assertEqual(e["hold_sha256"], digest(hold))
            self.assertEqual((h/"HOLD").read_bytes(), hold)
            self.assertEqual((h/"latest.json").read_bytes(), terminal)
            self.assertFalse((self.cell/"complete-v2.json").exists())
            (h/"HOLD").write_bytes(b"changed")
            with self.assertRaisesRegex(CollectionHold, "ready_incident_pins"):
                requal.prepare_incident(h, self.queue, now=NOW)

    def test_diagnostic_bounded(self):
        for code in ("SUPERVISOR_TIMEOUT", "DOWNLOAD_TIMEOUT", "STORE_IO"):
            self.assertEqual(group_dispatch_diagnostic({"status":"HOLD","reason":code},"HOLD")["supervisor_reason"], code)
        self.assertEqual(group_dispatch_diagnostic({"status":"HOLD","reason":"https://private.invalid/token"},"HOLD")["supervisor_reason"], "UNCLASSIFIED")
        self.assertEqual(group_dispatch_diagnostic(None,"HOLD_SOURCE_REVIEW")["supervisor_reason"], "SOURCE_REVIEW")
        self.assertFalse(group_dispatch_diagnostic({"status":"PASS"},"PASS")["http_result_confirmed"])


if __name__ == "__main__":
    main()
