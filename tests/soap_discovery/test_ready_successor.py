"""Synthetic finite successor proof; no live source, provider or scheduler."""
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

from .test_ready_requalification import Fixture
from src.modules.daily_tender_run.soap_discovery import (
    finite_group, full_queue, ready_requalification as requal, ready_successor as suc,
)
from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold, ident, js, put
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

NOW = datetime(2026,12,31,11,10,tzinfo=UTC)
TICK = datetime(2026,12,31,9,32,43,tzinfo=UTC)


class Source(Fixture):
    def __init__(self, k):
        super().__init__()
        self.k = k

    def download(self, url, cap):
        original = super().download(url, cap)
        b = BytesIO()
        with ZipFile(BytesIO(original)) as zin, ZipFile(b,"w",compression=ZIP_DEFLATED) as zout:
            for name in zin.namelist():
                xml = zin.read(name).replace(b"epNotificationEF2020",self.k.document_type.encode())
                xml = xml.replace(b"2026-12-29", self.k.day.isoformat().encode())
                zout.writestr(name,xml)
        return b.getvalue()


class Successor(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.old = self.root/"old"
        self.old.mkdir(mode=0o700)
        self.q = full_queue.FullQueue.create(self.old/"store")
        self.plan = b"synthetic finite exact plan"
        put(self.old/"plan.json", self.plan)
        keys = self.root/"keys"
        keys.mkdir(mode=0o700)
        key = keys/"fixture"
        put(key,b"k"*32)
        # Three complete and one pending EF cells; stopped EZK is the only READY.
        ordinary = [k for k in suc.KEYS.values() if k.document_type=="epNotificationEF2020"]
        for i,k in enumerate(ordinary):
            self.q.batch(k,Source(k),key_file=key,clock=lambda:NOW,batch_size=3 if i<3 else 1)

        def stop(path, data):
            if path.name=="complete-v2.json":
                raise CollectionHold("synthetic_stop")
            return put(path,data)
        with patch.object(full_queue,"put",stop):
            with self.assertRaisesRegex(CollectionHold,"synthetic_stop"):
                self.q.batch(requal.KEY,Source(requal.KEY),key_file=key,clock=lambda:NOW,batch_size=3)
        rows=[{"slice":name,**self.q.status(k,now=NOW)} for name,k in suc.KEYS.items()]
        ledger=finite_group.ledger(self.old,rows)
        row=next(x for x in rows if x["slice"]==ident(requal.KEY))
        self.seal,e=requal.propose_ready_seal(self.old,requal.KEY,row,ledger[ident(requal.KEY)],now=NOW)
        self.hold=js({"at_utc":TICK.isoformat(),"reason":"SOURCE_OR_DISPATCH_REVIEW_REQUIRED"})
        self.intent=js({"at_utc":TICK.isoformat(),"plan_sha256":digest(self.plan)})
        self.terminal=js({"tick_at_utc":TICK.isoformat(),"publication_utc":(TICK+timedelta(minutes=5)).isoformat(),
                          "tick_intent_sha256":digest(self.intent),"status":"HOLD","current_market_complete":False,
                          "scope":suc.SCOPE,"plan_sha256":digest(self.plan),"daily_tick_cap":48,
                          "daily_tick_used_utc":5,"governor_cap":2,"per_cell_archive_cap":16,
                          "coverage":{"cells":rows},"finite_group_ledger":ledger})
        self.proof=js({**e,"state":"INERT_LOCAL_PROPOSAL_NOT_ADMITTED","source_commit":suc.SOURCE,
                       "source_tree":suc.TREE,"hold_sha256":digest(self.hold),
                       "terminal_sha256":digest(self.terminal),"plan_sha256":digest(self.plan),
                       "observed_at_utc":(TICK+timedelta(minutes=20)).isoformat(),
                       "live_queue_changed":False,"old_hold_preserved":True})
        self.args=(self.hold,self.terminal,self.intent,self.proof,self.seal)
        self.new=self.root/"new"
        copytree(self.old,self.new)
        put(self.new/"store/cells"/ident(requal.KEY)/"complete-v2.json",self.seal)
        for target, values in (
            (requal,dict(HOLD_PIN=digest(self.hold),TERMINAL_PIN=digest(self.terminal),INTENT_PIN=digest(self.intent))),
            (suc,dict(PROPOSAL_PIN=digest(self.proof),SEAL_PIN=digest(self.seal))),
            (finite_group,dict(PLAN_PIN=digest(self.plan))),
        ):
            patcher=patch.multiple(target,**values)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_draft_no_authority_and_budget(self):
        p=suc.draft(*self.args,now=NOW)
        self.assertFalse(p["provider_authority"])
        self.assertFalse(p["scheduler_activation"])
        self.assertEqual(p["remaining_utc_day_ticks"],43)
        self.assertEqual(p["max_gets_per_tick"],2)
        self.assertEqual(p["minimum_tick_interval_seconds"],1800)
        self.assertEqual([k for k in p["old_ledger"] if p["old_ledger"][k]!=p["successor_ledger"][k]],[ident(requal.KEY)])
        self.assertEqual(suc.draft(*self.args,now=datetime(2027,1,1,tzinfo=UTC))["remaining_utc_day_ticks"],48)

    def test_expired_or_input_mismatch(self):
        with self.assertRaisesRegex(CollectionHold,"successor_cutoff"):
            suc.draft(*self.args,now=suc.CUTOFF)
        with self.assertRaisesRegex(CollectionHold,"successor_input_pins"):
            suc.draft(*self.args[:-1], self.seal+b"!",now=NOW)

    def test_exact_stage_readonly(self):
        before={str(x.relative_to(self.root)):x.read_bytes() for x in self.root.rglob("*") if x.is_file()}
        r=suc.verify_staged_queue(self.old,self.new,*self.args,now=NOW)
        self.assertEqual((r["verified_cells"],r["pending_cells"],r["missing_cells"]),(4,1,11))
        self.assertFalse(r["scheduler_activation"])
        self.assertEqual(r["provider_calls"],0)
        self.assertEqual(before,{str(x.relative_to(self.root)):x.read_bytes() for x in self.root.rglob("*") if x.is_file()})
        self.assertFalse((self.old/"store/cells"/ident(requal.KEY)/"complete-v2.json").exists())

    def test_stage_scope_and_wrong_ledger(self):
        with self.assertRaisesRegex(CollectionHold,"successor_isolation"):
            suc.verify_staged_queue(self.old,self.old,*self.args,now=NOW)
        (self.new/"store/cells"/"unexpected").mkdir(mode=0o700)
        with self.assertRaisesRegex(CollectionHold,"ready_cell_roster"):
            suc.verify_staged_queue(self.old,self.new,*self.args,now=NOW)

    def test_stage_blob_tamper(self):
        f=next((self.new/"store/blobs").iterdir())
        f.write_bytes(f.read_bytes()+b"tamper")
        with self.assertRaises(CollectionHold):
            suc.verify_staged_queue(self.old,self.new,*self.args,now=NOW)
