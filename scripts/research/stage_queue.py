"""Isolated durable job ledger. No source calls, production writes or worker."""

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from scripts.research import eis_stage_admission as access
from scripts.research.source_catalog import SOURCES, SourceIdentity
from scripts.research.typed_receipts import StageReceipt


class Stage(StrEnum):
    DISCOVER = "discover"
    DETAIL = "detail"
    ATTACHMENT = "attachment"
    EXTRACT = "extract"
    INDEX = "index"
    OUTCOME = "outcome"


class Lane(StrEnum):
    FRESH = "fresh"
    HISTORY = "history"


PARENTS = {
    Stage.DETAIL: {Stage.DISCOVER},
    Stage.ATTACHMENT: {Stage.DETAIL},
    Stage.EXTRACT: {Stage.ATTACHMENT},
    Stage.INDEX: {Stage.EXTRACT},
    Stage.OUTCOME: {Stage.DETAIL, Stage.EXTRACT},
}


def check_hash(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError("invalid SHA-256")


@dataclass(frozen=True, slots=True)
class JobSpec:
    source: str
    namespace: str
    stage: Stage
    external_id: str | None
    unit_sha256: str
    input_sha256: str

    def __post_init__(self):
        if not isinstance(self.stage, Stage):
            raise TypeError("invalid stage")
        source = SOURCES.get(self.source)
        if source is None or self.namespace not in source.namespaces:
            raise ValueError("unknown source namespace")
        check_hash(self.unit_sha256)
        check_hash(self.input_sha256)
        if self.stage == Stage.DISCOVER:
            if self.external_id is not None:
                raise ValueError("discovery scope is not a procurement identity")
        else:
            SourceIdentity(self.source, self.namespace, self.external_id)
            if self.namespace == "sale":
                raise ValueError("sale is observation-only")

    @property
    def canonical(self):
        return json.dumps(
            asdict(self), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

    @property
    def job_id(self):
        return hashlib.sha256(("source-job-v1:" + self.canonical).encode()).hexdigest()


class QueueStore:
    """SQLite prototype: caller supplies an isolated local ledger file.

    A running job is never automatically reclaimed. Completion requires the
    current attempt token and a receipt hash, not merely a successful response.
    The caller must verify artifact bytes and authorization outside this ledger.
    """

    def __init__(self, path: Path):
        if path.is_symlink():
            raise ValueError("symlink ledger")
        self.path = path
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                job_id TEXT PRIMARY KEY, spec TEXT NOT NULL,
                source TEXT NOT NULL, namespace TEXT NOT NULL,
                external_id TEXT, stage TEXT NOT NULL,
                lane TEXT NOT NULL CHECK(lane IN ('fresh','history')),
                status TEXT NOT NULL CHECK(status IN ('queued','running','done','review')),
                input_sha256 TEXT NOT NULL, parent_id TEXT REFERENCES jobs(job_id),
                attempt TEXT, receipt_sha256 TEXT, review_code TEXT,
                receipt_json TEXT, created_at TEXT, started_at TEXT, finished_at TEXT
            )""")
            # Old isolated prototype records remain auditable but their
            # hash-only receipts cannot authorize downstream membership.
            columns = {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}
            for column in ("receipt_json", "created_at", "started_at", "finished_at"):
                if column not in columns:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {column} TEXT")
            db.execute(
                "CREATE INDEX IF NOT EXISTS queue_pending ON jobs(lane,source,stage,status)"
            )
            if "access_channel" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN access_channel TEXT")
            if "access_stage" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN access_stage TEXT")
            if "access_attempts" not in columns:
                db.execute(
                    "ALTER TABLE jobs ADD COLUMN access_attempts INTEGER NOT NULL DEFAULT 0"
                )
            db.execute("""CREATE TABLE IF NOT EXISTS eis_access_gate (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), stopped INTEGER NOT NULL CHECK(stopped IN (0,1)),
                not_before TEXT, last_clock TEXT, retry_job_id TEXT REFERENCES jobs(job_id))""")
            # A missing singleton after schema admission is corruption, not permission.
            if "access_channel" not in columns and "access_attempts" not in columns:
                db.execute("INSERT INTO eis_access_gate(singleton,stopped) VALUES(1,0)")
            elif (
                db.execute("SELECT 1 FROM eis_access_gate WHERE singleton=1").fetchone()
                is None
            ):
                raise ValueError("missing access gate")
            db.execute("""CREATE TABLE IF NOT EXISTS eis_access_failures (
                job_id TEXT NOT NULL REFERENCES jobs(job_id), attempt TEXT NOT NULL,
                attempt_number INTEGER NOT NULL, observation TEXT NOT NULL,
                failed_at TEXT NOT NULL, not_before TEXT, PRIMARY KEY(job_id,attempt))""")
            db.execute("""CREATE TABLE IF NOT EXISTS eis_discovery_interruptions (
                job_id TEXT NOT NULL REFERENCES jobs(job_id), attempt TEXT NOT NULL,
                receipt_json TEXT NOT NULL, receipt_sha256 TEXT NOT NULL,
                PRIMARY KEY(job_id,attempt))""")
            if db.execute(
                "SELECT 1 FROM jobs WHERE source='eis' AND stage IN ('discover','detail','attachment') AND status IN ('running','review') AND access_channel IS NULL LIMIT 1"
            ).fetchone():
                access.stop(db)

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def enqueue(self, spec: JobSpec, lane: Lane, *, parent_id=None):
        if not isinstance(lane, Lane):
            raise TypeError("unknown lane")
        with self.transaction() as db:
            if spec.stage == Stage.DISCOVER:
                if parent_id is not None:
                    raise ValueError("discovery cannot have a parent")
            else:
                p = db.execute(
                    "SELECT * FROM jobs WHERE job_id=?", (parent_id,)
                ).fetchone()
                if (
                    p is None
                    or p["status"] != "done"
                    or p["stage"] not in PARENTS[spec.stage]
                    or p["source"] != spec.source
                    or p["namespace"] != spec.namespace
                    or p["receipt_sha256"] != spec.input_sha256
                    or p["receipt_json"] is None
                    or (
                        p["stage"] == Stage.DISCOVER
                        and spec.external_id not in json.loads(p["receipt_json"])["members"]
                    )
                    or (
                        p["stage"] != Stage.DISCOVER
                        and p["external_id"] != spec.external_id
                    )
                ):
                    raise ValueError("missing or mismatched completed input receipt")
            old = db.execute(
                "SELECT * FROM jobs WHERE job_id=?", (spec.job_id,)
            ).fetchone()
            if old:
                if old["spec"] != spec.canonical:
                    raise ValueError("job hash collision")
                if old["status"] == "queued" and lane == Lane.FRESH:
                    db.execute(
                        "UPDATE jobs SET lane='fresh' WHERE job_id=?", (spec.job_id,)
                    )
                return spec.job_id
            db.execute(
                """INSERT INTO jobs(job_id,spec,source,namespace,external_id,stage,lane,status,input_sha256,parent_id,created_at)
                   VALUES(?,?,?,?,?,?,?,'queued',?,?,?)""",
                (
                    spec.job_id,
                    spec.canonical,
                    spec.source,
                    spec.namespace,
                    spec.external_id,
                    str(spec.stage),
                    str(lane),
                    spec.input_sha256,
                    parent_id,
                    datetime.now(UTC).isoformat(),
                ),
            )
            return spec.job_id

    def claim(
        self, lane: Lane, stage: Stage, source: str, *, channel=None, access_stage=None
    ):
        if (
            not isinstance(lane, Lane)
            or not isinstance(stage, Stage)
            or source not in SOURCES
        ):
            raise ValueError("unknown queue")
        guarded = source == "eis" and stage in access.NETWORK_STAGES
        if (guarded and not access.valid_scope(channel, stage, access_stage)) or (
            not guarded and (channel is not None or access_stage is not None)
        ):
            raise ValueError("explicit EIS channel and stage required")
        with self.transaction() as db:
            now = datetime.now(UTC)
            if guarded:
                now, gate = access.tick(db)
                if access.blocked(gate, now):
                    return None
                if db.execute(
                    "SELECT 1 FROM jobs WHERE source='eis' AND stage IN ('discover','detail','attachment') AND status='running' LIMIT 1"
                ).fetchone():
                    return None
            retry_id = gate["retry_job_id"] if guarded else None
            if retry_id is not None:
                row = db.execute(
                    "SELECT * FROM jobs WHERE job_id=? AND lane=? AND stage=? AND source=? AND status='queued'",
                    (retry_id, str(lane), str(stage), source),
                ).fetchone()
            else:
                row = db.execute(
                    "SELECT * FROM jobs WHERE lane=? AND stage=? AND source=? AND status='queued' ORDER BY rowid LIMIT 1",
                    (str(lane), str(stage), source),
                ).fetchone()
            if row is None:
                return None
            if guarded and (
                row["access_channel"] not in (None, channel)
                or row["access_stage"] not in (None, access_stage)
                or row["access_attempts"] >= access.MAX_ATTEMPTS
            ):
                return None
            attempt = uuid4().hex
            if guarded:
                db.execute(
                    "UPDATE jobs SET status='running',attempt=?,started_at=?,access_channel=?,access_stage=?,access_attempts=access_attempts+1,finished_at=NULL WHERE job_id=?",
                    (attempt, now.isoformat(), channel, access_stage, row["job_id"]),
                )
            else:
                db.execute(
                    "UPDATE jobs SET status='running',attempt=?,started_at=? WHERE job_id=?",
                    (attempt, now.isoformat(), row["job_id"]),
                )
            return dict(
                db.execute(
                    "SELECT * FROM jobs WHERE job_id=?", (row["job_id"],)
                ).fetchone()
            )

    def access_failed(self, job_id, attempt, observation):
        """Record exact running attempt, never complete or authorize a different channel."""
        with self.transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            return self._record_access_failure(db, row, job_id, attempt, observation)

    @staticmethod
    def _record_access_failure(db, row, job_id, attempt, observation):
        if (
            row is None
            or row["status"] != "running"
            or row["attempt"] != attempt
            or row["source"] != "eis"
            or row["stage"] not in access.NETWORK_STAGES
            or row["access_channel"] not in access.CHANNELS
        ):
            raise ValueError("access attempt mismatch")
        now, gate = access.tick(db)
        reason, provider_due, raw = access.validate(observation, row, now)
        due = access.failure_policy(
            reason, row["access_attempts"], now, provider_due
        )
        if due is not None and gate["not_before"] is not None:
            due = max(due, access.utc(gate["not_before"]))
        db.execute(
            "INSERT INTO eis_access_failures VALUES(?,?,?,?,?,?)",
            (
                job_id,
                attempt,
                row["access_attempts"],
                raw,
                now.isoformat(),
                due.isoformat() if due is not None else None,
            ),
        )
        if due is None:
            access.stop(db)
            db.execute(
                "UPDATE jobs SET status='review',review_code=?,finished_at=? WHERE job_id=?",
                (reason.value, now.isoformat(), job_id),
            )
        else:
            db.execute(
                "UPDATE eis_access_gate SET not_before=?,retry_job_id=? WHERE singleton=1",
                (due.isoformat(), job_id),
            )
            db.execute(
                "UPDATE jobs SET status='queued',finished_at=? WHERE job_id=?",
                (now.isoformat(), job_id),
            )
        return {
            "status": "review" if due is None else "queued",
            "not_before": due.isoformat() if due is not None else None,
            "reason": reason.value,
        }

    def record_discovery_interruption(self, job_id, attempt, result):
        """Persist caller-attested partial discovery evidence, never a parent receipt.

        No fetch or automatic admission. The caller binds the actual request
        to the previously admitted job.
        """
        with self.transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            status, members, observation = access.public_discovery_interruption(row, attempt, result)
            if observation is not None:
                outcome = self._record_access_failure(db, row, job_id, attempt, observation)
                failure = db.execute(
                    "SELECT observation,failed_at FROM eis_access_failures WHERE job_id=? AND attempt=?",
                    (job_id, attempt),
                ).fetchone()
                observed_sha = hashlib.sha256(failure["observation"].encode()).hexdigest()
                recorded_at = failure["failed_at"]
            else:
                now, _gate = access.tick(db)
                access.stop(db)
                recorded_at = now.isoformat()
                observed_sha = None
                outcome = {"status": "review", "not_before": None, "reason": "discovery_interrupted_untyped"}
                db.execute(
                    "UPDATE jobs SET status='review',review_code=?,finished_at=? WHERE job_id=?",
                    (outcome["reason"], recorded_at, job_id),
                )
            receipt = {
                "schema": 1,
                "job_id": job_id,
                "attempt": attempt,
                "attempt_number": row["access_attempts"],
                "namespace": row["namespace"],
                "input_sha256": row["input_sha256"],
                "unit_sha256": json.loads(row["spec"])["unit_sha256"],
                "network_status": status,
                "pending_members": members,
                "coverage_incomplete": True,
                "absence_proven": False,
                "access_failure_sha256": observed_sha,
                "recorded_at_utc": recorded_at,
                "disposition": outcome["status"],
                "not_before": outcome["not_before"],
            }
            raw = json.dumps(receipt, sort_keys=True, separators=(",", ":"))
            pin = hashlib.sha256(raw.encode()).hexdigest()
            db.execute(
                "INSERT INTO eis_discovery_interruptions VALUES(?,?,?,?)",
                (job_id, attempt, raw, pin),
            )
            return {**outcome, "interruption_sha256": pin, "pending_count": len(members)}

    def discovery_interruptions(self, job_id):
        """Read local append-only evidence; never issue completion or admission."""
        with self.transaction() as db:
            records = []
            for row in db.execute(
                "SELECT * FROM eis_discovery_interruptions WHERE job_id=? ORDER BY rowid", (job_id,)
            ):
                raw = row["receipt_json"]
                if hashlib.sha256(raw.encode()).hexdigest() != row["receipt_sha256"]:
                    raise ValueError("interruption receipt hash mismatch")
                value = json.loads(raw)
                job = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
                if (job is None or value["job_id"] != job_id or value["attempt"] != row["attempt"]
                        or value["namespace"] != job["namespace"] or value["input_sha256"] != job["input_sha256"]
                        or value["unit_sha256"] != json.loads(job["spec"])["unit_sha256"]):
                    raise ValueError("interruption receipt scope mismatch")
                failure = db.execute(
                    "SELECT observation,failed_at,not_before,attempt_number FROM eis_access_failures WHERE job_id=? AND attempt=?",
                    (job_id, row["attempt"]),
                ).fetchone()
                if failure is None:
                    if value["access_failure_sha256"] is not None:
                        raise ValueError("interruption failure binding mismatch")
                elif (value["access_failure_sha256"] != hashlib.sha256(failure["observation"].encode()).hexdigest()
                        or value["recorded_at_utc"] != failure["failed_at"]
                        or value["not_before"] != failure["not_before"]
                        or value["attempt_number"] != failure["attempt_number"]):
                    raise ValueError("interruption failure binding mismatch")
                records.append({**value, "receipt_sha256": row["receipt_sha256"]})
            return tuple(records)

    def access_status(self):
        """Observe the shared local EIS admission state without claiming work."""
        with self.transaction() as db:
            gate = db.execute(
                "SELECT * FROM eis_access_gate WHERE singleton=1"
            ).fetchone()
            if gate is None:
                raise ValueError("missing access gate")
            now = access.clock()
            if gate["last_clock"] is not None and now < access.utc(gate["last_clock"]):
                raise ValueError("access clock rollback")
            active = db.execute(
                "SELECT job_id FROM jobs WHERE source='eis' AND stage IN ('discover','detail','attachment') AND status='running' LIMIT 2"
            ).fetchall()
            if len(active) > 1:
                raise ValueError("multiple EIS attempts")
            return {
                "stopped": bool(gate["stopped"]),
                "cooldown": access.blocked(gate, now) and not gate["stopped"],
                "not_before": gate["not_before"],
                "retry_job_id": gate["retry_job_id"],
                "running_job_id": active[0]["job_id"] if active else None,
            }

    def get(self, job_id):
        with self.transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            return dict(row) if row is not None else None

    def pending(self, lane: Lane, stage: Stage, source: str, *, limit: int = 20):
        """Bounded observation only, not a worker or automatic retry."""
        if (not isinstance(lane, Lane) or not isinstance(stage, Stage)
                or source not in SOURCES or type(limit) is not int or not 1 <= limit <= 32):
            raise ValueError("invalid pending query")
        with self.transaction() as db:
            rows = db.execute(
                "SELECT job_id FROM jobs WHERE lane=? AND stage=? AND source=? "
                "AND status='queued' ORDER BY rowid LIMIT ?",
                (lane, stage, source, limit),
            ).fetchall()
            return tuple(row["job_id"] for row in rows)

    def complete(self, job_id, attempt, receipt: StageReceipt, artifact_bytes: bytes):
        """Fail closed on exact typed membership, immutable scope and output bytes."""
        if not isinstance(receipt, StageReceipt):
            raise TypeError("typed receipt required")
        receipt.verify_artifact(artifact_bytes)
        with self.transaction() as db:
            row = db.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None or row["attempt"] != attempt or receipt.job_id != job_id:
                raise ValueError("attempt identity mismatch")
            spec = json.loads(row["spec"])
            if (receipt.source != row["source"] or receipt.namespace != row["namespace"]
                    or receipt.stage != row["stage"]
                    or receipt.external_id != row["external_id"]
                    or receipt.unit_sha256 != spec["unit_sha256"]
                    or receipt.input_sha256 != row["input_sha256"]):
                raise ValueError("receipt immutable scope mismatch")
            parent = (db.execute("SELECT * FROM jobs WHERE job_id=?", (row["parent_id"],)).fetchone()
                      if row["parent_id"] is not None else None)
            if ((parent is None and receipt.parent_receipt_sha256 is not None)
                    or (parent is not None and (
                        parent["status"] != "done"
                        or parent["receipt_json"] is None
                        or parent["receipt_sha256"] != receipt.parent_receipt_sha256
                        or parent["receipt_sha256"] != row["input_sha256"]
                    ))):
                raise ValueError("receipt parent binding mismatch")
            if row["status"] == "done":
                if row["receipt_sha256"] == receipt.sha256 and row["receipt_json"] == receipt.canonical:
                    return receipt.sha256
                raise ValueError("different completed receipt")
            if row["status"] != "running":
                raise ValueError("job not running")
            guarded = row["source"] == "eis" and row["stage"] in access.NETWORK_STAGES
            finished = datetime.now(UTC)
            if guarded:
                finished, gate = access.tick(db)
                if (gate["stopped"] or not access.valid_scope(row["access_channel"], row["stage"], row["access_stage"])
                        or gate["retry_job_id"] not in (None, job_id)):
                    raise ValueError("access completion not admitted")
            db.execute(
                "UPDATE jobs SET status='done',receipt_sha256=?,receipt_json=?,finished_at=? WHERE job_id=?",
                (receipt.sha256, receipt.canonical, finished.isoformat(), job_id),
            )
            if guarded:
                db.execute("UPDATE eis_access_gate SET retry_job_id=NULL WHERE singleton=1 AND retry_job_id=?", (job_id,))
            return receipt.sha256

    def reconcile_interrupted(self, job_id, attempt):
        """Idempotently quarantine an exact crashed attempt; never replay."""
        with self.transaction() as db:
            row = db.execute("SELECT status,attempt,review_code,source,stage FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if row is None or row["attempt"] != attempt:
                raise ValueError("attempt identity mismatch")
            if row["status"] == "review" and row["review_code"] == "interrupted_unverified":
                return
            if row["status"] != "running":
                raise ValueError("attempt not running")
            if row["source"] == "eis" and row["stage"] in access.NETWORK_STAGES:
                access.stop(db)
            db.execute(
                "UPDATE jobs SET status='review',review_code='interrupted_unverified',finished_at=? WHERE job_id=?",
                (datetime.now(UTC).isoformat(), job_id),
            )

    def review(self, job_id, attempt, code):
        if (
            not isinstance(code, str)
            or re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code) is None
        ):
            raise ValueError("invalid review code")
        with self.transaction() as db:
            cursor = db.execute(
                "UPDATE jobs SET status='review',review_code=?,finished_at=? WHERE job_id=? AND status='running' AND attempt=?",
                (code, datetime.now(UTC).isoformat(), job_id, attempt),
            )
            if cursor.rowcount != 1:
                raise ValueError("attempt not running")
            row = db.execute("SELECT source,stage FROM jobs WHERE job_id=?", (job_id,)).fetchone()
            if row["source"] == "eis" and row["stage"] in access.NETWORK_STAGES:
                access.stop(db)
