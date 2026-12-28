"""Exact owner-admitted GEH source database backup gate; no default DB fallback."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

API = "arvectum-local-e2e-api-1"
DB = "arvectum-local-e2e-db-1"
DATABASE = "arvectum_local"
ROLE = "arvectum"
SQL = """SELECT current_database(), current_user,
(SELECT oid::text FROM pg_database WHERE datname=current_database()),
current_setting('server_version_num')::int, pg_is_in_recovery(),
system_identifier::text FROM pg_control_system()"""
API_CODE = '''import json,os
from sqlalchemy import create_engine,text
with create_engine(os.environ["AI_CORP_DATABASE_URL"]).connect() as c,c.begin():
 c.execute(text("SET TRANSACTION READ ONLY"))
 print(json.dumps(list(c.execute(text(%r)).one())))
''' % SQL
DB_SQL = SQL.replace("SELECT ", "SELECT json_build_array(", 1).replace(
    "system_identifier::text FROM", "system_identifier::text) FROM")


@dataclass(frozen=True)
class SourceBinding:
    database_oid: str
    system_identifier: str
    source_sha256: str

    def transaction_claim(self):
        return {"database": DATABASE, "role": ROLE, "database_oid": self.database_oid,
                "server_major": 19, "primary": True, "system_identifier": self.system_identifier}

    def admit(self, row):
        if (
            type(row) is not list or len(row) != 6
            or row[:3] != [DATABASE, ROLE, self.database_oid]
            or type(row[3]) is not int or row[3] // 10000 != 19
            or row[4] is not False or row[5] != self.system_identifier
        ):
            raise RuntimeError("GEH exact PG19 source database binding mismatch")


def load_binding(path: Path, expected_sha256: str) -> SourceBinding:
    """Only deployment-provided, owner-private and exact digest-pinned evidence."""
    st = path.lstat()
    if (
        not path.is_absolute() or path.resolve(strict=True) != path
        or not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid()
        or stat.S_IMODE(st.st_mode) != 0o600 or st.st_nlink != 1
        or not 0 < st.st_size <= 4096
    ):
        raise ValueError("unsafe GEH source database binding")
    raw = path.read_bytes()
    after = path.stat()
    if (st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns) != (
        after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns
    ) or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("GEH source database binding changed")
    row = json.loads(raw)
    if (
        set(row) != {"schema","database","role","database_oid","system_identifier","server_major","primary","api_container","db_container"}
        or row["schema"] != "ta.geh-source-db-binding/1"
        or row["database"] != DATABASE or row["role"] != ROLE
        or type(row["server_major"]) is not int or row["server_major"] != 19
        or row["primary"] is not True
        or row["api_container"] != API or row["db_container"] != DB
        or not isinstance(row["database_oid"], str) or not re.fullmatch(r"[1-9][0-9]{0,9}",row["database_oid"])
        or not isinstance(row["system_identifier"],str) or not re.fullmatch(r"[1-9][0-9]{0,19}",row["system_identifier"])
    ):
        raise ValueError("unexpected GEH source database binding")
    return SourceBinding(row["database_oid"],row["system_identifier"],expected_sha256)


def binding_from_environment():
    return load_binding(Path(os.environ["TA_GEH_SOURCE_DB_BINDING_FILE"]),
                        os.environ["TA_GEH_SOURCE_DB_BINDING_SHA256"])


def _read(args, *, timeout=30):
    p = subprocess.run(args, capture_output=True, check=False, timeout=timeout)
    if p.returncode:
        raise RuntimeError("GEH source database readback failed")
    return p.stdout


def verify_source(binding):
    """Both independently addressed actual API and container DB must match held pin."""
    api = json.loads(_read(["docker","exec",API,"python","-c",API_CODE]))
    db = json.loads(_read(["docker","exec",DB,"psql","-XqAt","-U",ROLE,"-d",DATABASE,
                           "-v","ON_ERROR_STOP=1","-c",DB_SQL]))
    binding.admit(api)
    binding.admit(db)
    if api != db:
        raise RuntimeError("GEH API/database source metadata disagreement")


def verify_archive_listing(raw):
    if not isinstance(raw, bytes) or len(raw) > 16 * 1024 * 1024:
        raise ValueError("bounded source archive listing required")
    if re.findall(rb"(?m)^;\s+dbname:\s+(\S+)\s*$",raw) != [DATABASE.encode()]:
        raise RuntimeError("GEH backup archive database mismatch")
    if not re.search(rb"(?m)^\d+;\s+\d+\s+\d+\s+TABLE\s+public\s+procurement_tenders\s+\S+\s*$",raw):
        raise RuntimeError("GEH backup lacks procurement_tenders table")
    if not re.search(rb"(?m)^\d+;\s+\d+\s+\d+\s+TABLE DATA\s+public\s+procurement_tenders\s+\S+\s*$",raw):
        raise RuntimeError("GEH backup lacks procurement_tenders table data")


def backup_ta_source(folder: Path, binding):
    """Keep failed partials; publish only named-source backup with exact TOC."""
    folder = Path(folder)
    st = folder.lstat()
    if folder.resolve(strict=True) != folder or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
        raise ValueError("unsafe GEH backup directory")
    verify_source(binding)
    dest = folder / ("archive-ta-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f") + ".dump")
    partial = dest.with_suffix(".partial")
    fd = os.open(partial, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as out:
        subprocess.run(["docker","exec",DB,"pg_dump","-Fc","-U",ROLE,"-d",DATABASE,
                        "--no-owner","--no-acl"], stdout=out, stderr=subprocess.PIPE,
                       timeout=180, check=True)
        out.flush(); os.fsync(out.fileno())
    partial.chmod(0o600)
    if not partial.stat().st_size:
        raise ValueError("empty GEH source backup")
    verify_source(binding)
    with partial.open("rb") as archive:
        result = subprocess.run(["docker","exec","-i",DB,"pg_restore","--list"],
                                stdin=archive,capture_output=True,timeout=60,check=False)
    if result.returncode:
        raise RuntimeError("GEH backup listing verification failed")
    verify_archive_listing(result.stdout)
    verify_source(binding)
    # Do not overwrite an existing full archive.
    os.link(partial,dest)
    partial.unlink()
    with dest.open("rb") as f:
        pin = hashlib.file_digest(f,"sha256").hexdigest()
    return {"file":dest.name,"sha256":pin,"source_binding_sha256":binding.source_sha256}
