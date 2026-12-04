"""Finite resumable SIBUR archive import lane, coordinated with the shared mutation lock."""
from __future__ import annotations

import argparse
import ast
import base64
import ctypes
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from scripts.research.capture_sibur_archive import atomic
from src.modules.tender_connectors.sibur.archive_parser import (
    CATEGORIES,
    MAX_IMPORT_RAW,
    MAX_IMPORT_WIRE,
    _read_original,
    _unique_json_members,
    canonical_archive_json,
    project_archive,
    read_archive_original,
)

MI_PY = "/Users/master/ArvectumSafe/.venvs/tender-agent-mi/bin/python"
API = "arvectum-local-e2e-api-1"
DB = "arvectum-local-e2e-db-1"


def stamp():
    return datetime.now(UTC).isoformat()


def running(root):
    with (root/"archive.lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


def command(args, cwd=None, timeout=180, data=None):
    p=subprocess.run(args,cwd=cwd,input=data,capture_output=True,timeout=timeout,check=False)
    if p.returncode:
        raise RuntimeError(f"{args[0]} exit {p.returncode}; reconcile before retry")
    return p.stdout


def db_code(repo):
    # The receiver must use the exact candidate parser, not a stale module
    # from an active container. Deliver only these four local source files.
    root = repo / "src/modules/tender_connectors/sibur"
    folder = repo / "scripts/research"
    def strip_imports(source, modules):
        tree = ast.parse(source)
        lines = source.splitlines(keepends=True)
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module in modules:
                lines[node.lineno-1:node.end_lineno] = ["\n"]*(node.end_lineno-node.lineno+1)
        return "".join(lines)
    parser = (root/"parser.py").read_text()
    archive = strip_imports((root/"archive_parser.py").read_text(),
        {"__future__", "src.modules.tender_connectors.sibur.parser"})
    public = strip_imports((folder/"import_sibur_public_snapshot.py").read_text().rsplit(
        'if __name__ == "__main__":',1)[0],
        {"__future__", "src.modules.tender_connectors.sibur.archive_parser",
         "scripts.research.verify_sibur_public_snapshot"})
    importer = strip_imports((folder/"import_sibur_archive.py").read_text(),
        {"__future__", "scripts.research.import_sibur_public_snapshot",
         "src.modules.tender_connectors.sibur.archive_parser"})
    code = f"{parser}\n{archive}\n{public}\n{importer}"
    compile(code, "<archive importer>", "exec")
    return code


def backup_ta(root):
    path=root/("sibur-archive-"+datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")+".dump")
    tmp=path.with_suffix(".partial")
    with tmp.open("xb") as f:
        subprocess.run(["docker","exec",DB,"sh","-c",
                        'exec pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-acl'],
                       stdout=f,stderr=subprocess.PIPE,timeout=180,check=True)
        f.flush()
        os.fsync(f.fileno())
    if not tmp.stat().st_size:
        raise ValueError("empty TA backup")
    command(["/opt/homebrew/opt/postgresql@16/bin/pg_restore","-l",str(tmp)],timeout=60)
    tmp.replace(path)
    with path.open("rb") as f:
        return {"file":path.name,"sha256":hashlib.file_digest(f,"sha256").hexdigest()}


def prepare_with_originals(root, category, pages):
    if not 1 <= len(pages) <= 25:
        raise ValueError("bounded archive page batch required")
    originals = []
    total = 0
    for page in pages:
        receipt, raw = read_archive_original(root/category, category, page)
        total += len(raw)
        if total > MAX_IMPORT_RAW:
            raise ValueError("archive original batch bounds")
        originals.append({"receipt": receipt, "raw_b64": base64.b64encode(raw).decode("ascii")})
    return project_archive(originals), originals


def prepare(root, category, pages):
    return prepare_with_originals(root, category, pages)[0]


def import_wire(payload, originals):
    wire = canonical_archive_json({"projection": payload, "originals": originals}).encode()
    if len(wire) > MAX_IMPORT_WIRE:
        raise ValueError("archive import wire bounds")
    return wire


def prepare_bounded_batch(root, category, pages):
    """Return largest admissible contiguous prefix; never advance a skipped page."""
    if (not 1 <= len(pages) <= 25 or any(type(n) is not int for n in pages)
            or pages != list(range(pages[0], pages[0] + len(pages)))):
        raise ValueError("bounded contiguous archive pages required")
    originals = []
    total = 0
    for page in pages:
        receipt, raw = read_archive_original(root/category, category, page)
        if total + len(raw) > MAX_IMPORT_RAW:
            break
        total += len(raw)
        originals.append({"receipt": receipt, "raw_b64": base64.b64encode(raw).decode("ascii")})
    for count in range(len(originals), 0, -1):
        selected = originals[:count]
        payload = project_archive(selected)
        wire = canonical_archive_json({"projection": payload, "originals": selected}).encode()
        if len(wire) <= MAX_IMPORT_WIRE:
            return pages[:count], payload, selected, wire
    raise ValueError("first archive page exceeds batch bounds; review required")


# This trust root is provisioned outside the importer by the authorized
# administrator. No CLI, environment, run-root or grant-file override.
# The importer must run as an unprivileged service account. All directory
# ancestors and approved grant copies must be administrator-owned and not
# group/world writable. consumed.log must be pre-provisioned by the
# administrator, root-owned, mode 0660 with the dedicated service group,
# and protected by the OS system append-only flag (macOS SF_APPEND).
# Never reset or recreate it on retry; unsupported platforms fail closed.
# No authority files or actual grants are created by this code.
_AUTHORITY_ROOT = Path("/private/etc/arvectum/sibur-original-transfer")
_TRUSTED_UID = 0
_MAX_LEDGER_BYTES = 8 * 1024 * 1024
_LEDGER_NAME = "consumed.log"


def _darwin_acl_library():
    # Use the system library, never PATH, a caller-provided command or filename.
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    lib.acl_get_fd_np.argtypes = [ctypes.c_int, ctypes.c_int]
    lib.acl_get_fd_np.restype = ctypes.c_void_p
    lib.acl_free.argtypes = [ctypes.c_void_p]
    lib.acl_free.restype = ctypes.c_int
    return lib


def _require_no_extended_acl(fd):
    """Conservatively reject every extended ACL on the exact opened inode.

    Darwin acl_get_fd_np(ACL_TYPE_EXTENDED) reports ENOENT for an absent ACL
    on a valid descriptor. Other errors and unsupported platforms deny
    admission. No interpretation of ACL principal or inheritance is needed:
    even a benign ACL requires separate administrator review.
    """
    if sys.platform != "darwin":
        raise ValueError("trusted original transfer ACL verification unsupported")
    try:
        lib = _darwin_acl_library()
        ctypes.set_errno(0)
        acl = lib.acl_get_fd_np(fd, 0x100)
        error = ctypes.get_errno()
        if acl:
            lib.acl_free(acl)
            raise ValueError("trusted original transfer extended ACL refused")
        if error != errno.ENOENT:
            raise ValueError("trusted original transfer ACL verification failed")
    except (OSError, AttributeError) as exc:
        raise ValueError("trusted original transfer ACL verification unavailable") from exc


def _open_authority_dir():
    """Return a descriptor anchored in an administrator-controlled directory."""
    if os.geteuid() == 0:
        raise ValueError("unprivileged original transfer service required")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        root = os.fstat(fd)
        if root.st_uid != _TRUSTED_UID or root.st_mode & 0o022:
            raise ValueError("untrusted original transfer authority directory")
        _require_no_extended_acl(fd)
        for component in _AUTHORITY_ROOT.parts[1:]:
            nxt = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = nxt
            st = os.fstat(fd)
            if st.st_uid != _TRUSTED_UID or st.st_mode & 0o022:
                raise ValueError("untrusted original transfer authority directory")
            _require_no_extended_acl(fd)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _trusted_approval(digest, raw):
    """Require an independent administrator-owned copy of the exact grant."""
    try:
        authority = _open_authority_dir()
        try:
            name = digest + ".json"
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=authority)
            with os.fdopen(fd, "rb") as stream:
                before = os.fstat(stream.fileno())
                if (not stat.S_ISREG(before.st_mode) or before.st_uid != _TRUSTED_UID
                        or before.st_mode & 0o022 or before.st_nlink != 1
                        or before.st_size != len(raw) or not 0 < before.st_size <= 8192):
                    raise ValueError("untrusted original transfer grant issuer")
                _require_no_extended_acl(stream.fileno())
                approved = stream.read(8193)
                after = os.fstat(stream.fileno())
                if (approved != raw or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                        or after != os.stat(name, dir_fd=authority, follow_symlinks=False)):
                    raise ValueError("trusted original transfer grant mismatch")
        finally:
            os.close(authority)
    except OSError as exc:
        raise ValueError("trusted original transfer grant approval missing") from exc


def _ledger_file_trusted(st):
    """Require administrator ownership and kernel-enforced append-only writes."""
    return (
        stat.S_ISREG(st.st_mode)
        and st.st_uid == _TRUSTED_UID
        and stat.S_IMODE(st.st_mode) == 0o660
        and st.st_gid in {os.getegid(), *os.getgroups()}
        and st.st_nlink == 1
        and bool(getattr(st, "st_flags", 0) & stat.SF_APPEND)
    )


def _transfer_ledger(digest, *, consume):
    """Atomically reserve the entire pair; never refund an uncertain dispatch.

    The fixed pre-provisioned ledger is shared across all run roots and processes.
    Its administrator-controlled parent and system append-only flag prevent
    replacement and truncation by the unprivileged importer.
    A partial record, unavailable ledger or fsync failure blocks dispatch.
    """
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("invalid grant ledger identity")
    try:
        authority = _open_authority_dir()
        try:
            fd = os.open(_LEDGER_NAME, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=authority)
            with os.fdopen(fd, "r+b", buffering=0) as stream:
                fcntl.flock(stream, fcntl.LOCK_EX)
                st = os.fstat(stream.fileno())
                if (not _ledger_file_trusted(st)
                        or st.st_size > _MAX_LEDGER_BYTES
                        or st != os.stat(_LEDGER_NAME, dir_fd=authority, follow_symlinks=False)):
                    raise ValueError("unsafe original transfer consumption ledger")
                _require_no_extended_acl(stream.fileno())
                data = stream.read(_MAX_LEDGER_BYTES + 1)
                records = data[:-1].split(b"\n") if data else []
                if (len(data) != st.st_size or len(data) > _MAX_LEDGER_BYTES
                        or (data and not data.endswith(b"\n"))
                        or any(not re.fullmatch(rb"[0-9a-f]{64}", row) for row in records)
                        or len(set(records)) != len(records)):
                    raise ValueError("corrupt original transfer consumption ledger")
                key = digest.encode("ascii")
                if key in records:
                    raise ValueError("original transfer grant already consumed")
                if consume:
                    record = key + b"\n"
                    if len(data) + len(record) > _MAX_LEDGER_BYTES:
                        raise ValueError("original transfer consumption ledger full")
                    if stream.write(record) != len(record):
                        raise ValueError("incomplete original transfer reservation")
                    os.fsync(stream.fileno())
                    os.fsync(authority)
                    after = os.fstat(stream.fileno())
                    if (after.st_size != len(data) + len(record)
                            or after != os.stat(_LEDGER_NAME, dir_fd=authority, follow_symlinks=False)):
                        raise ValueError("original transfer reservation changed")
        finally:
            os.close(authority)
    except OSError as exc:
        raise ValueError("original transfer consumption ledger unavailable") from exc


def require_original_transfer(grant_path, grant_sha256, *, category, pages, originals, wire):
    """Validate an exact-batch grant independently approved by the administrator.

    The caller's digest proves integrity, not authority. The protected approval
    store must contain the same grant bytes. Its entire append/replay allowance
    is reserved in the fixed consumption ledger before either dispatch.
    """
    if grant_path is None or not isinstance(grant_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", grant_sha256):
        raise ValueError("original transfer approval required")
    raw = _read_original(grant_path, 8192, "unsafe original transfer grant")
    if hashlib.sha256(raw).hexdigest() != grant_sha256:
        raise ValueError("original transfer grant digest mismatch")
    grant = json.loads(raw, object_pairs_hook=_unique_json_members)
    required = {"schema", "recipient", "purpose", "category", "pages", "wire_sha256",
                "max_total_raw_bytes", "max_total_wire_bytes", "expires_at"}
    if not isinstance(grant, dict) or set(grant) != required:
        raise ValueError("original transfer grant schema")
    raw_bytes = sum(len(base64.b64decode(x["raw_b64"], validate=True)) for x in originals)
    if (grant["schema"] != "sibur_original_transfer_grant_v1"
            or grant["recipient"] != API
            or grant["purpose"] != "local_archive_projection_replay"
            or grant["category"] != category
            or not isinstance(grant["pages"], list)
            or any(type(n) is not int for n in grant["pages"])
            or grant["pages"] != pages
            or grant["wire_sha256"] != hashlib.sha256(wire).hexdigest()
            or type(grant["max_total_raw_bytes"]) is not int
            or not 2 * raw_bytes <= grant["max_total_raw_bytes"] <= 2 * MAX_IMPORT_RAW
            or type(grant["max_total_wire_bytes"]) is not int
            or not 2 * len(wire) <= grant["max_total_wire_bytes"] <= 2 * MAX_IMPORT_WIRE):
        raise ValueError("original transfer grant scope or volume mismatch")
    try:
        expiry = datetime.fromisoformat(grant["expires_at"])
        if expiry.tzinfo is None or datetime.now(UTC) >= expiry:
            raise ValueError("expired grant")
    except (TypeError, ValueError) as exc:
        raise ValueError("original transfer grant expiry invalid") from exc
    _trusted_approval(grant_sha256, raw)
    return grant_sha256


def next_batch(root, cursors, active):
    source=json.loads((root/"state.json").read_text()) if (root/"state.json").exists() else {}
    for cat in CATEGORIES:
        start=cursors.get(cat,0)+1
        ready=[]
        for n in range(start,start+25):
            if not (root/cat/f"p{n:05d}.json").exists():
                break
            ready.append(n)
        terminal=source.get(cat,{}).get("status") in {"review","blocked","advertised_pages_traversed","traversed_with_review"}
        if ready and (len(ready)==25 or not active or terminal):
            return cat,ready
    return None


def run(root,runtime,mi,repo,out,state,*,grant_path=None,grant_sha256=None):
    path=out/"state.json"
    def update(**kwargs):
        state.update(kwargs,updated_at=stamp(),pid=os.getpid())
        atomic(path,state)
    if state.get("inflight"):
        update(status="blocked",error="unconfirmed write; verify exact source rows before retry")
        return
    if state.get("status")=="blocked":
        return
    code=db_code(repo)
    while not (out/"STOP").exists():
        active=running(root)
        batch=next_batch(root,state.get("cursors",{}),active)
        if batch is None:
            if not active:
                update(status="finished",step="all captured contiguous pages processed; review source gaps separately")
                return
            update(status="waiting",step="await next 25 verified archive pages")
            time.sleep(15)
            continue
        category,pages=batch
        pages,payload,originals,wire=prepare_bounded_batch(root,category,pages)
        def admitted(category=category, pages=pages, originals=originals, wire=wire):
            return require_original_transfer(grant_path, grant_sha256, category=category,
                                             pages=pages, originals=originals, wire=wire)
        _transfer_ledger(admitted(), consume=False)
        raw=json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()
        sha=hashlib.sha256(raw).hexdigest()
        input_path=out/(sha+".input.json")
        if not input_path.exists():
            with input_path.open("xb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
        if hashlib.sha256(input_path.read_bytes()).hexdigest()!=sha:
            raise ValueError("input provenance mismatch")
        update(status="running",step="wait shared mutation lock",category=category,pages=pages,input_sha256=sha)
        with (runtime/"mutation.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if (out/"STOP").exists():
                update(status="stopped")
                return
            if shutil.disk_usage(out).free < 15*1024**3:
                raise ValueError("disk safety threshold")
            update(step="fresh MI backup and runtime gate")
            command([MI_PY,"-m","scripts.market_intelligence.backup_pq_postgres"],mi)
            gate=json.loads(command([MI_PY,"-m","scripts.market_intelligence.verify_internal_runtime"],mi))
            if gate.get("status")!="pass" or not gate.get("backup",{}).get("sha256"):
                raise ValueError("MI acceptance gate failed")
            backup=backup_ta(out)
            approval_sha=admitted()
            update(step="archive append",inflight=True,backup=backup,mi_backup_sha256=gate["backup"]["sha256"],
                   original_transfer_grant_sha256=approval_sha)
            _transfer_ledger(admitted(), consume=True)
            admitted()
            result=json.loads(command(["docker","exec","-i",API,"python","-c",code],repo,600,wire))
            admitted()
            replay=json.loads(command(["docker","exec","-i",API,"python","-c",code],repo,600,wire))
            if replay["inserted"] or replay["before"]!=result["after"]:
                raise ValueError("archive replay not idempotent")
        receipt=out/(sha+".result.json")
        atomic(receipt,{"result":result,"replay":replay,"source_input_sha256":sha,"backup":backup})
        cursors=state.get("cursors",{}).copy()
        cursors[category]=pages[-1]
        update(status="running",step="page batch verified",inflight=False,cursors=cursors,
               inserted_total=state.get("inserted_total",0)+result["inserted"],
               existing_changed_total=state.get("existing_changed_total",0)+result["existing_changed"],
               date_review_total=state.get("date_review_total",0)+len(payload["review"]),
               last_result={k:v for k,v in result.items() if k not in {"pages","changed"}},
               latest_receipt=receipt.name)
    update(status="stopped",step="operator STOP")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","runtime","mi","repo"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--privacy-grant",type=Path)
    p.add_argument("--privacy-grant-sha256")
    a=p.parse_args()
    os.umask(0o077)
    out=a.root/"import"
    out.mkdir(mode=0o700,exist_ok=True)
    with (out/"import.lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print("SIBUR archive importer already running")
            return
        path=out/"state.json"
        s=json.loads(path.read_text()) if path.exists() else {"status":"new","cursors":{}}
        try:
            run(a.root,a.runtime,a.mi,a.repo,out,s,grant_path=a.privacy_grant,grant_sha256=a.privacy_grant_sha256)
        except Exception as exc:
            s.update(status="blocked",error_type=type(exc).__name__,error=str(exc)[:300],updated_at=stamp())
            atomic(path,s)
            raise


if __name__=="__main__":
    main()
