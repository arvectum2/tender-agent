import hashlib
import json
import plistlib
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts.ops import geh_technical_recurrence as m


def dump(path, data):
    path.write_text(json.dumps(data))


def row(i):
    return {'external_id': f'synthetic-{i}', 'document_url': f'https://example.invalid/{i}', 'capture_status': 'review'}


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    root, resource, daily, deploy = (base / x for x in ('root', 'resource', 'daily', 'deploy'))
    out = m.worker_dir(root)
    out.mkdir(parents=True)
    resource.mkdir()
    (out / 'originals').mkdir()
    for path in (*m.cooperation_paths(root, resource, daily), out / 'executor.lock'):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
    health = {'schema': 1, 'status': 'pass', 'mode': 'normal', 'batch_limit': 10,
              'checked_at_utc': datetime.now(UTC).isoformat()}
    dump(resource / 'health.json', health)
    dump(out / 'capture-receipts.json', [row(0)])
    dump(out / 'state.json', {'status': 'finished', 'attempted': 1, 'captured': 0})
    monkeypatch.setattr(m.shutil, 'disk_usage', lambda _: SimpleNamespace(free=30*1024**3))
    monkeypatch.setattr(m, 'checked_head', lambda *args: m.RESEARCH_SHA)
    return {'root': root, 'resource': resource, 'daily_root': daily, 'deploy': deploy}, out, health


@pytest.mark.parametrize('mode,limit', [('reduced', 3), ('paused', 0), ('normal', 3)])
def test_non_normal_refused(runtime, mode, limit):
    args, _, health = runtime
    dump(args['resource'] / 'health.json', {**health, 'mode': mode, 'batch_limit': limit})
    with pytest.raises(RuntimeError): m.preflight(**args)


@pytest.mark.parametrize('seconds', [-101, 1])
def test_bad_timestamp_refused(runtime, seconds):
    args, _, health = runtime
    health['checked_at_utc'] = (datetime.now(UTC) + timedelta(seconds=seconds)).isoformat()
    dump(args['resource'] / 'health.json', health)
    with pytest.raises(RuntimeError): m.preflight(**args)


@pytest.mark.parametrize('marker', ['STOP', m.INFLIGHT])
def test_marker_refused(runtime, marker):
    args, out, _ = runtime
    (out / marker).touch()
    with pytest.raises(RuntimeError): m.preflight(**args)


def test_busy_lock_never_starts_worker(runtime, monkeypatch):
    args, out, _ = runtime
    monkeypatch.setattr(m, '_run_worker', lambda *a: pytest.fail('worker started'))
    with m.existing_lease(args['resource'] / 'heavy-slot.lock'), pytest.raises(BlockingIOError):
        m.run_batch(**args)
    assert not (out / m.INFLIGHT).exists()
    for p in m.cooperation_paths(args['root'], args['resource'], args['daily_root']):
        with m.existing_lease(p): assert p.exists()


def test_success_appends_only_and_releases_leases(runtime, monkeypatch):
    args, out, _ = runtime
    original = b'original fixture'
    sha = hashlib.sha256(original).hexdigest()
    filename = sha + '.pdf'
    new = {**row(1), 'capture_status': 'captured', 'sha256': sha, 'bytes': len(original), 'file': filename}
    def fake(root, research, python, fds):
        assert len(fds) == 8
        assert (out / m.INFLIGHT).is_file()
        for p in m.cooperation_paths(args['root'], args['resource'], args['daily_root']):
            with pytest.raises(BlockingIOError), m.existing_lease(p):
                pytest.fail('lease missing')
        (out / 'originals' / filename).write_bytes(original)
        dump(out / (sha+'.evidence.json'), {'source_sha256': sha, 'status': 'extracted'})
        dump(out / 'capture-receipts.json', [row(0), new])
        dump(out / 'state.json', {'status': 'finished', 'attempted': 2, 'captured': 1})
    monkeypatch.setattr(m, '_run_worker', fake)
    result = m.run_batch(**args)
    assert result['attempted'] == result['captured'] == result['extracted'] == 1
    assert not (out / m.INFLIGHT).exists()
    assert json.loads((out / m.LAST).read_text()) == result
    assert m.read_receipts(out) == [row(0), new]
    with pytest.raises(RuntimeError, match='daily recurrence budget consumed'):
        m.preflight(**args)
    for p in m.cooperation_paths(args['root'], args['resource'], args['daily_root']):
        with m.existing_lease(p): assert p.exists()


@pytest.mark.parametrize('kind', ['nonzero', 'unchanged_state', 'too_many', 'rewrite', 'duplicate', 'access_stop'])
def test_uncertain_or_invalid_batch_retains_marker(runtime, monkeypatch, kind):
    args, out, _ = runtime
    def fake(*a):
        if kind == 'nonzero': raise RuntimeError('worker failed')
        if kind == 'unchanged_state': return
        rows = {'too_many': [row(i) for i in range(12)], 'rewrite': [row(1)],
                'duplicate': [row(0),row(0)], 'access_stop': [row(0),{**row(1), 'http_status': 429}]}[kind]
        dump(out/'capture-receipts.json',rows)
        dump(out/'state.json',{'status':'finished','attempted':len(rows),'captured':0})
    monkeypatch.setattr(m, '_run_worker', fake)
    with pytest.raises((ValueError, RuntimeError)): m.run_batch(**args)
    assert (out/m.INFLIGHT).is_file() and not (out/m.LAST).exists()
    with pytest.raises(RuntimeError): m.preflight(**args)


def test_plist_is_single_non_autostart_job():
    data=plistlib.loads(m.candidate_plist(Path('/isolated/checkout'),'a'*40))
    assert data['Label']==m.LABEL and data['RunAtLoad'] is False and data['KeepAlive'] is False
    assert data['StartCalendarInterval']=={'Hour':14,'Minute':0}
    assert data['ProgramArguments'][-3:]==['--execute','--candidate-sha','a'*40]
    assert 'StartInterval' not in data


def test_child_retains_lock_after_parent_context_exits(tmp_path):
    path = tmp_path / 'lease'
    path.touch(mode=0o600)
    child = None
    try:
        with m.existing_lease(path) as fd:
            child = subprocess.Popen([sys.executable, '-c', 'import sys; print("ready",flush=True); sys.stdin.read()'],
                                     pass_fds=(fd,), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            assert child.stdout.readline() == b'ready\n'
        with pytest.raises(BlockingIOError), m.existing_lease(path):
            pytest.fail('controller exit released child lease')
    finally:
        if child is not None:
            child.stdin.close()
            child.wait(timeout=5)
            child.stdout.close()
    with m.existing_lease(path):
        assert path.exists()


def test_runtime_alias_is_exact_not_arbitrary_symlink(tmp_path):
    target = tmp_path.resolve() / 'target'
    target.mkdir()
    alias = tmp_path / 'alias'
    alias.symlink_to(target, target_is_directory=True)
    m.require_root_binding(alias, target)
    other = tmp_path.resolve() / 'other'
    other.mkdir()
    alias.unlink()
    alias.symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError):
        m.require_root_binding(alias, target)


@pytest.mark.parametrize('status',['429',True,429.0,0])
def test_http_status_wrong_type_or_range_refused(tmp_path,status):
    rows=[{**row(1),'http_status':status}]
    with pytest.raises(ValueError):
        m.verify_delta([],rows,{'status':'finished','attempted':1,'captured':0},tmp_path)


def test_write_new_fsyncs_directory_after_file(tmp_path,monkeypatch):
    import os
    import stat
    calls=[]
    real=os.fsync
    def observe(fd):
        calls.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        real(fd)
    monkeypatch.setattr(os,'fsync',observe)
    m._write_new(tmp_path/'marker.json',{'status':'pending'})
    assert calls==[False,True]


def test_pinned_worker_non_http_error_is_review(tmp_path):
    r = {**row(1), 'http_status': None, 'error': 'URLError'}
    assert m.verify_delta([], [r], {'status': 'finished', 'attempted': 1, 'captured': 0}, tmp_path)['review'] == 1
    for bad in ({**r, 'error': ''}, {**r, 'capture_status': 'captured'}):
        with pytest.raises(ValueError, match='HTTP status'):
            m.verify_delta([], [bad], {'status': 'finished', 'attempted': 1, 'captured': 0}, tmp_path)


@pytest.mark.parametrize('attempted,captured', [(True, 0), (1, False), (1.0, 0), (1, 0.0)])
def test_state_counter_types(runtime, attempted, captured):
    args, out, _ = runtime
    state = {'status': 'finished', 'attempted': attempted, 'captured': captured}
    dump(out / 'state.json', state)
    with pytest.raises(RuntimeError):
        m.preflight(**args)
    with pytest.raises(ValueError):
        m.verify_delta([], [row(1)], state, out)


@pytest.mark.parametrize('size', [True, 1.0, 1, False, 0, 2, '1', None])
def test_captured_original_size_type(tmp_path, size):
    out = tmp_path.resolve()
    (out / 'originals').mkdir()
    original = b'x'
    sha = hashlib.sha256(original).hexdigest()
    filename = sha + '.pdf'
    (out / 'originals' / filename).write_bytes(original)
    dump(out / (sha + '.evidence.json'), {'source_sha256': sha, 'status': 'extracted'})
    new = {**row(1), 'capture_status': 'captured', 'sha256': sha, 'file': filename, 'bytes': size}
    state = {'status': 'finished', 'attempted': 1, 'captured': 1}
    if type(size) is int and size == 1:
        assert m.verify_delta([], [new], state, out) == {
            'attempted': 1, 'captured': 1, 'review': 0, 'extracted': 1, 'extraction_review': 0,
        }
    else:
        with pytest.raises(ValueError, match='new original size mismatch'):
            m.verify_delta([], [new], state, out)
