"""Exact hash-pinned owner-admitted held GEH state alternative. Read-only."""
from __future__ import annotations
import hashlib,json,os,re,stat
from pathlib import Path
HEX=re.compile(r'[0-9a-f]{64}')
KEYS={'schema','snapshot_name','old_state_sha256','old_cycle_sha256','recovery_plan_sha256','recovery_state_sha256','new_only_sha256','source_binding_sha256'}

def require(ok):
    if not ok:raise ValueError('held GEH recovery evidence not admitted')

def checked(path,expected=None,limit=5_000_000,private=False):
    path=Path(path);st=path.lstat()
    require(stat.S_ISREG(st.st_mode) and not path.is_symlink() and st.st_uid==os.geteuid() and st.st_nlink==1 and 0<st.st_size<=limit)
    if private:require(stat.S_IMODE(st.st_mode)==0o600 and path.resolve(strict=True)==path)
    raw=path.read_bytes();after=path.stat()
    require((st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)==(after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns))
    pin=hashlib.sha256(raw).hexdigest()
    require(expected is None or pin==expected)
    return json.loads(raw),pin

def load_from_environment():
    name=os.environ.get('TA_GEH_RECOVERY_ADMISSION_FILE');pin=os.environ.get('TA_GEH_RECOVERY_ADMISSION_SHA256')
    if name is None and pin is None:return None
    require(bool(name) and isinstance(pin,str) and HEX.fullmatch(pin))
    path=Path(name);require(path.is_absolute())
    p,_=checked(path,pin,limit=4096,private=True)
    return validate(p)

def validate(p):
    require(type(p) is dict and set(p)==KEYS and p['schema']=='ta.geh-held-recovery-reader/1')
    require(isinstance(p['snapshot_name'],str) and re.fullmatch(r'geh-active-refresh-\d{8}T\d{6}Z',p['snapshot_name']))
    require(all(isinstance(p[k],str) and HEX.fullmatch(p[k]) for k in KEYS-{'schema','snapshot_name'}))
    return p

def resolve(snapshot,admission=None):
    """Never scan for arbitrary recovery states; only the designated held snapshot."""
    old=snapshot/'guarded-ingest'/'state.json'
    if admission is None:return old,None
    p=validate(admission)
    if snapshot.name!=p['snapshot_name']:return old,None
    require(not snapshot.is_symlink() and not old.parent.is_symlink())
    old_state,_=checked(old,p['old_state_sha256'])
    cycle,_=checked(snapshot/'cycle-status.json',p['old_cycle_sha256'])
    folder=snapshot/('guarded-ingest-recovery-'+p['recovery_plan_sha256'][:16])
    require(not folder.is_symlink() and folder.resolve(strict=True).parent==snapshot.resolve(strict=True))
    state_path=folder/'state.json';state,_=checked(state_path,p['recovery_state_sha256'])
    payload,_=checked(folder/'new-only.json',p['new_only_sha256'])
    require(old_state.get('status')=='blocked' and old_state.get('stage')=='fresh_MI_backup' and old_state.get('inflight') is None)
    require(cycle.get('status')=='blocked' and cycle.get('stage')=='admission' and cycle.get('plan_sha256')==old_state.get('plan_sha256'))
    require(state.get('status')=='completed' and state.get('stage')=='verified' and state.get('inflight') is False and state.get('old_rows_unchanged') is True and type(state.get('replay_inserted')) is int and state['replay_inserted']==0)
    require(state.get('recovery_plan_sha256')==p['recovery_plan_sha256'] and state.get('source_input_sha256')==p['new_only_sha256'] and state.get('snapshot')==old_state.get('snapshot') and state.get('plan_sha256')==old_state.get('plan_sha256'))
    require(all(type(state.get(k)) is int and state[k]==old_state.get(k) for k in ('before','new','known_changed_immutable','valid','review')))
    require(state['new']>0 and type(state.get('inserted')) is int and state['inserted']==state['new'] and type(state.get('after')) is int and state['after']==state['before']+state['new'])
    require(state.get('ta_backup',{}).get('source_binding_sha256')==p['source_binding_sha256'])
    require(type(payload) is dict and set(payload)=={'accepted','source_binding'} and type(payload['accepted']) is list)
    claim=payload['source_binding']
    require(type(claim) is dict and set(claim)=={'database','role','database_oid','server_major','primary','system_identifier'} and claim['database']=='arvectum_local' and claim['role']=='arvectum' and type(claim['server_major']) is int and claim['server_major']==19 and claim['primary'] is True)
    require(type(claim['database_oid']) is str and re.fullmatch(r'[1-9][0-9]{0,9}',claim['database_oid']) and type(claim['system_identifier']) is str and re.fullmatch(r'[1-9][0-9]{0,19}',claim['system_identifier']))
    return state_path,{'original_attempt_status':'blocked','recovery_state_sha256':p['recovery_state_sha256'],'recovery_plan_sha256':p['recovery_plan_sha256'],'recovery_completed_at_utc':state['updated_at']}
