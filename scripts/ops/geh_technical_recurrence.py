"""Source-only bounded GPB technical recurrence; default is read-only preflight."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import re
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from scripts.ops.daily_index_recovery_host import checked_head, existing_lease
from scripts.runtime.macmini_daily_tender import require_full_resource_admission

HOME = Path('/Users/master')
SAFE = HOME / 'ArvectumSafe'
ROOT_ALIAS = SAFE / 'runtime/ta-source-discovery-20261114'
ROOT = Path('/Volumes/ArvectumSSD/Arvectum/storage/tender-agent-safe-20261115/ta-source-discovery-20261114')
RESOURCE = SAFE / 'runtime/ta-resource-governor'
RESEARCH = SAFE / 'worktrees/ta-gpb-discovery-20261114'
RESEARCH_SHA = 'e7a7679cf55c6779912c7565c8db3735b706e9e1'
PYTHON = Path('/opt/homebrew/bin/python3')
DAILY_ROOT = HOME / 'Library/Application Support/Arvectum/daily-locks'
DEPLOY = Path('/Volumes/ArvectumSSD/Arvectum/runtime/tender-agent/deploy.lock')
LABEL = 'com.arvectum.tender-agent-technical-gpb'
LIMIT = 10
MAX_RECEIPTS_BYTES = 16 * 1024**2
ACCESS_STOPS = {401, 402, 403, 429, 503}
MAX_BATCH_SECONDS = 900
INFLIGHT = "recurrence-inflight.json"
LAST = "recurrence-last.json"


def _present(path: Path) -> bool:
    return path.exists() or path.is_symlink()


def _trusted_file(path: Path, *, limit: int | None = None) -> None:
    st = path.lstat()
    if (path.resolve() != path or not stat.S_ISREG(st.st_mode)
            or st.st_uid != os.getuid() or st.st_nlink != 1 or st.st_mode & 0o022
            or (limit is not None and not 0 < st.st_size <= limit)):
        raise ValueError('untrusted existing file')


def _read_pinned(path: Path, limit=MAX_RECEIPTS_BYTES, *, durable=False):
    def identity(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_uid, st.st_nlink,
                st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    _trusted_file(path, limit=limit)
    before = path.lstat()
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if (identity(st)!=identity(before) or not stat.S_ISREG(st.st_mode)
                or st.st_uid!=os.getuid() or st.st_nlink!=1
                or st.st_mode&0o022 or not 0<st.st_size<=limit):
            raise ValueError('untrusted receipt')
        with os.fdopen(fd,'rb',closefd=False) as stream:
            raw = stream.read(st.st_size+1)
        if (len(raw)!=st.st_size or identity(os.fstat(fd))!=identity(st)
                or identity(path.lstat())!=identity(st)):
            raise ValueError('receipt changed during read')
        if durable:
            os.fsync(fd)
        return raw
    finally:
        os.close(fd)


def _json(path: Path, limit=MAX_RECEIPTS_BYTES):
    return json.loads(_read_pinned(path,limit))


def _json_digest(path: Path, limit=MAX_RECEIPTS_BYTES, *, durable=False):
    raw = _read_pinned(path,limit,durable=durable)
    return json.loads(raw),hashlib.sha256(raw).hexdigest()


def worker_dir(root: Path) -> Path:
    return root / 'technical-evidence/gpb'


def cooperation_paths(root: Path, resource: Path, daily_root: Path) -> tuple[Path, ...]:
    run = root / 'autonomous-runner'
    return (daily_root / 'v2/daily-tender-run.flock',
            resource / 'fresh-compute-turn.lock', resource / 'heavy-slot.lock',
            run / 'executor.lock', run / 'fresh-procurement-priority.lock',
            run / 'mutation.lock', run / 'research-backup-gate.lock',
            root / 'technical-evidence/sibur/executor.lock')


def read_receipts(out: Path) -> list[dict]:
    rows = _json(out / 'capture-receipts.json')
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise ValueError('invalid receipt inventory')
    keys = [(r['external_id'], r['document_url']) for r in rows]
    if len(set(keys)) != len(keys):
        raise ValueError('duplicate receipt reference')
    if any(r.get('capture_status') not in {'captured', 'review'} for r in rows):
        raise ValueError('unknown receipt state')
    return rows


def require_root_binding(alias: Path, root: Path) -> None:
    st = alias.lstat()
    if (not stat.S_ISLNK(st.st_mode) or st.st_uid != os.getuid()
            or st.st_nlink != 1 or alias.resolve(strict=True) != root):
        raise ValueError('existing runtime alias target changed')


def preflight(root: Path, resource: Path, daily_root: Path, deploy: Path) -> None:
    if root == ROOT:
        require_root_binding(ROOT_ALIAS, ROOT)
    out = worker_dir(root)
    for path in (root, out, resource, root / 'autonomous-runner', daily_root):
        st = path.lstat()
        if (path.resolve() != path or not stat.S_ISDIR(st.st_mode)
                or st.st_uid != os.getuid() or st.st_mode & 0o022):
            raise ValueError('unsafe existing runtime directory')
    if any(_present(p) for p in (deploy, root / 'STOP', root / 'autonomous-runner/STOP',
                                 out / 'STOP', out / INFLIGHT, daily_root / 'daily-tender-run.lock')):
        raise RuntimeError('maintenance or STOP')
    if shutil.disk_usage(root).free < 15 * 1024**3:
        raise RuntimeError('disk headroom unavailable')
    health = resource / 'health.json'
    _trusted_file(health, limit=4096)
    require_full_resource_admission(health)
    for path in (*cooperation_paths(root, resource, daily_root), out / 'executor.lock'):
        _trusted_file(path)
    if _present(out / LAST):
        last = _json(out / LAST, 65536)
        started = datetime.fromisoformat(last['started_at_utc'])
        if (last.get('status') != 'verified' or started.tzinfo is None
                or started > datetime.now(UTC)):
            raise RuntimeError('invalid previous recurrence receipt')
        if started.astimezone().date() == datetime.now().astimezone().date():
            raise RuntimeError('daily recurrence budget consumed')
    state = _json(out / 'state.json', 65536)
    rows = read_receipts(out)
    if (state.get('status') != 'finished' or type(state.get('attempted')) is not int
            or type(state.get('captured')) is not int or state.get('attempted') != len(rows)
            or state.get('captured') != sum(r.get('capture_status') == 'captured' for r in rows)):
        raise RuntimeError('previous worker not reconciled')


def verify_delta(before: list[dict], after: list[dict], state: dict, out: Path) -> dict:
    if after[:len(before)] != before or not 0 <= len(after)-len(before) <= LIMIT:
        raise ValueError('historical receipts changed or attempt budget exceeded')
    keys = [(r['external_id'], r['document_url']) for r in after]
    if len(keys) != len(set(keys)):
        raise ValueError('duplicate reference or historical replay')
    new = after[len(before):]
    if (state.get('status') != 'finished' or type(state.get('attempted')) is not int
            or type(state.get('captured')) is not int or state.get('attempted') != len(after)):
        raise ValueError('worker terminal receipt not reconciled')
    for r in new:
        if 'http_status' not in r:
            continue
        code = r['http_status']
        if code is None and r.get('capture_status') == 'review' and isinstance(r.get('error'), str) and r['error'].strip():
            continue  # pinned worker emits None when the exception has no HTTP code
        if type(code) is not int or not 100 <= code <= 599:
            raise ValueError('invalid HTTP status evidence')
    if any(r.get('http_status') in ACCESS_STOPS for r in new):
        raise ValueError('access stop requires reconciliation')
    captured = extracted = 0
    for row in new:
        if row.get('capture_status') == 'review':
            continue
        sha = row.get('sha256', '')
        filename = row.get('file', '')
        if (row.get('capture_status') != 'captured' or not re.fullmatch(r'[0-9a-f]{64}', sha)
                or not re.fullmatch(re.escape(sha) + r'\.(doc|xls|rar|7z|zip|docx|xlsx|pdf)', filename)):
            raise ValueError('invalid new original identity')
        path = out / 'originals' / filename
        _trusted_file(path, limit=25*1024**2)
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != sha:
                raise ValueError('new original digest mismatch')
        size = row.get('bytes')
        if type(size) is not int or path.stat().st_size != size:
            raise ValueError('new original size mismatch')
        evidence = _json(out / (sha + '.evidence.json'))
        if evidence.get('source_sha256') != sha or evidence.get('status') not in {'extracted', 'partial_review', 'review', 'empty'}:
            raise ValueError('new extraction receipt mismatch')
        captured += 1
        extracted += evidence['status'] == 'extracted'
    if state.get('captured') != sum(r.get('capture_status') == 'captured' for r in after):
        raise ValueError('capture count mismatch')
    return {'attempted': len(new), 'captured': captured, 'review': len(new)-captured,
            'extracted': extracted, 'extraction_review': captured-extracted}


def _sync_directory(path: Path) -> None:
    fd = os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_new(path: Path, payload: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(payload, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    _sync_directory(path.parent)


def _publish_last(out: Path, payload: dict) -> None:
    path = out / LAST
    if _present(path):
        _trusted_file(path, limit=65536)
    with tempfile.NamedTemporaryFile(mode='w', dir=out, prefix='.recurrence-', delete=False) as stream:
        stage = Path(stream.name)
        try:
            json.dump(payload, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stage.unlink(missing_ok=True)
            raise
    try:
        stage.replace(path)
        _sync_directory(out)
    finally:
        stage.unlink(missing_ok=True)


def _run_worker(root: Path, research: Path, python: Path, fds: tuple[int, ...]) -> None:
    # The worker acquires its own GPB executor.lock; the child also inherits
    # all cooperation leases, so controller death cannot release them early.
    with subprocess.Popen([str(python), '-u', '-m', 'scripts.research.run_technical_evidence',
                           '--root', str(root), '--mode', 'gpb', '--limit', str(LIMIT)],
                          cwd=research, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          pass_fds=fds, start_new_session=True,
                          env={'HOME': str(HOME), 'PATH': '/opt/homebrew/bin:/usr/bin:/bin',
                               'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONNOUSERSITE': '1'}) as proc:
        try:
            code = proc.wait(timeout=MAX_BATCH_SECONDS)
        except subprocess.TimeoutExpired:
            # Signal only this newly created child process group. The durable
            # inflight marker prevents a subsequent blind retry.
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            raise
        if code != 0:
            raise RuntimeError('worker returned nonzero; reconcile before retry')


def run_batch(*, root: Path = ROOT, resource: Path = RESOURCE, daily_root: Path = DAILY_ROOT,
              deploy: Path = DEPLOY, research: Path = RESEARCH, python: Path = PYTHON) -> dict:
    preflight(root, resource, daily_root, deploy)
    with ExitStack() as leases:
        fds = tuple(leases.enter_context(existing_lease(path))
                    for path in cooperation_paths(root, resource, daily_root))
        preflight(root, resource, daily_root, deploy)
        checked_head(research, RESEARCH_SHA)
        out = worker_dir(root)
        # Probe the legacy worker lock without retaining it: the pinned child
        # acquires the same lock itself. Replacing the old LaunchAgent and
        # excluding independent legacy invocations is a separate release gate.
        with existing_lease(out / 'executor.lock'):
            before = read_receipts(out)
            state_before = (out / 'state.json').stat()
        start = datetime.now(UTC).isoformat()
        tick = time.monotonic()
        marker = out / INFLIGHT
        _write_new(marker, {'started_at_utc': start, 'research_sha': RESEARCH_SHA,
                            'attempted_before': len(before), 'limit': LIMIT})
        _run_worker(root, research, python, fds)
        checked_head(research, RESEARCH_SHA)
        with existing_lease(out / 'executor.lock'):
            state_after = (out / 'state.json').stat()
            if (state_before.st_ino, state_before.st_mtime_ns) == (state_after.st_ino, state_after.st_mtime_ns):
                raise ValueError('no new terminal state receipt')
            counts = verify_delta(before, read_receipts(out), _json(out / 'state.json', 65536), out)
            receipt = {'status': 'verified', **counts, 'research_sha': RESEARCH_SHA,
                       'admission': 'normal/10', 'started_at_utc': start,
                       'finished_at_utc': datetime.now(UTC).isoformat(),
                       'elapsed_seconds': round(time.monotonic()-tick, 3)}
            _publish_last(out, receipt)
            marker.unlink()
            _sync_directory(out)
            return receipt


def candidate_plist(checkout: Path, candidate_sha: str) -> bytes:
    if not checkout.is_absolute() or not re.fullmatch(r'[0-9a-f]{40}', candidate_sha):
        raise ValueError('exact candidate source required')
    return plistlib.dumps({'Label': LABEL, 'RunAtLoad': False, 'KeepAlive': False,
                           'StartCalendarInterval': {'Hour': 14, 'Minute': 0},
                           'ProgramArguments': [str(PYTHON), '-m', 'scripts.ops.geh_technical_recurrence',
                                                '--execute', '--candidate-sha', candidate_sha],
                           'WorkingDirectory': str(checkout), 'ProcessType': 'Background', 'Nice': 10,
                           'StandardOutPath': str(SAFE / 'launchlogs/tender-agent' / (LABEL + '.stdout.log')),
                           'StandardErrorPath': str(SAFE / 'launchlogs/tender-agent' / (LABEL + '.stderr.log'))})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--candidate-sha')
    args = parser.parse_args()
    started = datetime.now(UTC).isoformat()
    try:
        if args.execute:
            if not args.candidate_sha or not re.fullmatch(r'[0-9a-f]{40}', args.candidate_sha):
                raise ValueError('exact candidate source required')
            checked_head(Path.cwd(), args.candidate_sha)
            counts = run_batch()
            result = counts
        else:
            preflight(ROOT, RESOURCE, DAILY_ROOT, DEPLOY)
            result = {'status': 'preflight_only', 'execution_performed': False}
        code = 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError):
        result = {'status': 'denied_or_unreconciled', 'execution_performed': 'unverified' if args.execute else False}
        code = 75
    print(json.dumps({'started_at_utc': started, 'finished_at_utc': datetime.now(UTC).isoformat(), **result}), flush=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
