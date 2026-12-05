from unittest.mock import Mock

import pytest

from scripts.research import run_gpb_archive_import as module


@pytest.fixture
def archive(tmp_path):
    p=tmp_path/'backup.partial'; p.write_bytes(b'PGDMP fixture'); return p

def test_verifies_source_and_streams_archive_without_restore(monkeypatch,archive):
    cmd=Mock(return_value=b'7694400479046774822\n'); monkeypatch.setattr(module,'command',cmd)
    def execute(args,**kwargs):
        assert args==['docker','exec','-i',module.DB,'pg_restore','--list']
        assert kwargs['stdin'].read()==archive.read_bytes()
        return Mock(returncode=0,stdout=b'123 TABLE DATA sample')
    monkeypatch.setattr(module.subprocess,'run',execute); module.verify_ta_archive(archive)
    assert 'pg_control_system()' in cmd.call_args.args[0][-1]
    assert archive.exists()

@pytest.mark.parametrize('identity,rc,stdout',[(b'other',0,b'TABLE DATA'),(b'7694400479046774822',1,b'TABLE DATA'),(b'7694400479046774822',0,b'empty')])
def test_fail_closed(monkeypatch,archive,identity,rc,stdout):
    monkeypatch.setattr(module,'command',Mock(return_value=identity));run=Mock(return_value=Mock(returncode=rc,stdout=stdout));monkeypatch.setattr(module.subprocess,'run',run)
    with pytest.raises(RuntimeError):module.verify_ta_archive(archive)
    if identity==b'other':run.assert_not_called()
    assert archive.exists()

def test_symlink_or_empty_rejected(tmp_path,archive):
    link=tmp_path/'link';link.symlink_to(archive)
    with pytest.raises(ValueError):module.verify_ta_archive(link)
    archive.write_bytes(b'')
    with pytest.raises(ValueError):module.verify_ta_archive(archive)


def test_backup_rejects_wrong_cluster_before_dump(tmp_path, monkeypatch):
    calls=[]
    monkeypatch.setattr(module, 'command', Mock(return_value=b'other'))
    def unexpected(*args, **kwargs):
        calls.append(args)
        raise AssertionError('must not dump a mismatched cluster')
    monkeypatch.setattr(module.subprocess, 'run', unexpected)
    with pytest.raises(RuntimeError, match='identity mismatch'):
        module.backup_ta(tmp_path)
    assert not calls and not list(tmp_path.iterdir())


def test_backup_checks_identity_before_and_after_and_binds_database(tmp_path, monkeypatch):
    events=[]
    def identity(args, **kwargs):
        events.append('identity')
        assert args==['docker','exec',module.DB,'psql','-XqAt','-U','arvectum',
                      '-d','arvectum_local','-v','ON_ERROR_STOP=1','-c',
                      'SELECT system_identifier FROM pg_control_system()']
        return b'7694400479046774822\n'
    def run(args, **kwargs):
        if args[-1]=='--list':
            events.append('list')
            assert args==['docker','exec','-i',module.DB,'pg_restore','--list']
            assert kwargs['stdin'].read()==b'PGDMP synthetic'
            return Mock(returncode=0,stdout=b'TABLE DATA')
        events.append('dump')
        assert args==['docker','exec',module.DB,'pg_dump','-Fc','-U','arvectum',
                      '-d','arvectum_local','--no-owner','--no-acl']
        kwargs['stdout'].write(b'PGDMP synthetic')
        return Mock(returncode=0)
    monkeypatch.setattr(module,'command',identity)
    monkeypatch.setattr(module.subprocess,'run',run)
    receipt=module.backup_ta(tmp_path)
    assert events==['identity','dump','identity','list']
    assert (tmp_path/receipt['file']).read_bytes()==b'PGDMP synthetic'
    import hashlib
    assert receipt['sha256']==hashlib.sha256(b'PGDMP synthetic').hexdigest()


def test_identity_drift_after_dump_keeps_unverified_partial(tmp_path, monkeypatch):
    monkeypatch.setattr(module,'command',Mock(side_effect=[b'7694400479046774822',b'other']))
    def run(args, **kwargs):
        assert args[3]=='pg_dump'
        kwargs['stdout'].write(b'PGDMP synthetic')
        return Mock(returncode=0)
    monkeypatch.setattr(module.subprocess,'run',run)
    with pytest.raises(RuntimeError,match='identity mismatch'):
        module.backup_ta(tmp_path)
    assert not list(tmp_path.glob('*.dump'))
    assert len(list(tmp_path.glob('*.partial')))==1


def test_explicit_target_does_not_change_production_binding(tmp_path, monkeypatch):
    target=module._BackupTarget('a'*64,'synthetic_db','audit_test',b'123456789')
    monkeypatch.setenv('POSTGRES_USER','wrong')
    monkeypatch.setenv('POSTGRES_DB','wrong')
    calls=[]
    def command(args, **kwargs):
        calls.append(args)
        assert args[2]==target.container and args[5:9]==['-U','audit_test','-d','synthetic_db']
        return target.system_identifier
    def run(args, **kwargs):
        calls.append(args)
        if args[-1]=='--list':
            assert args[3]==target.container
            return Mock(returncode=0,stdout=b'TABLE DATA')
        assert args[2]==target.container and args[5:9]==['-U','audit_test','-d','synthetic_db']
        kwargs['stdout'].write(b'PGDMP synthetic')
        return Mock(returncode=0)
    monkeypatch.setattr(module,'command',command)
    monkeypatch.setattr(module.subprocess,'run',run)
    receipt=module._backup_ta(tmp_path,target)
    assert len(calls)==4 and (tmp_path/receipt['file']).is_file()
    live=module._production_backup_target()
    assert (live.container,live.database,live.user,live.system_identifier)==(
        module.DB,'arvectum_local','arvectum',b'7694400479046774822')


@pytest.mark.parametrize('args',[
    ('--privileged','synthetic','audit_test',b'123'),
    ('abc','--bad','audit_test',b'123'),
    ('abc','synthetic','--bad',b'123'),
    ('abc','synthetic','audit_test',b'0'),
    ('abc','synthetic','audit_test',b'123\n'),
])
def test_invalid_target_refused(args):
    with pytest.raises(ValueError,match='invalid backup target'):
        module._BackupTarget(*args)
