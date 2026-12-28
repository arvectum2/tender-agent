"""Idempotently admit only new first-party GEH observations with source-scoped locking.

Read-only on old records. Never retry an unconfirmed prior write automatically.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path('/Users/master/ArvectumSafe/runtime/ta-source-discovery-20261114')
RUN = ROOT / 'autonomous-runner'
GPB = Path('/Users/master/ArvectumSafe/worktrees/ta-gpb-discovery-20261114')
MI = Path('/Users/master/ArvectumSafe/worktrees/tender-agent-mi')
VENV_PY = '/opt/homebrew/bin/python3.15'
API = 'arvectum-local-e2e-api-1'
def utc(): return dt.datetime.now(dt.UTC).isoformat()
def sha(path):
 with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def atomic(path,obj):
 tmp=path.with_name(path.name+'.tmp')
 with tmp.open('x') as f:
  json.dump(obj,f,ensure_ascii=False,indent=2)
  f.flush();os.fsync(f.fileno())
 os.replace(tmp,path)
def cmd(args,*,cwd=None,timeout=180,input=None):
 p=subprocess.run(args,cwd=cwd,input=input,capture_output=True,timeout=timeout,check=False)
 if p.returncode:
  raise RuntimeError(f'{args[0]} failed rc={p.returncode} stderr_tail={p.stderr[-550:].decode(errors="replace")}')
 return p.stdout
def bound_ids(binding):
 # Bind metadata and the source map to one actual read-only API transaction.
 from scripts.research.geh_ta_backup import SQL
 code = """import json,os,sys
from sqlalchemy import create_engine,text
with create_engine(os.environ['AI_CORP_DATABASE_URL']).connect() as c,c.begin():
 c.execute(text('SET TRANSACTION READ ONLY'))
 identity=list(c.execute(text(%r)).one())
 expected=json.loads(sys.stdin.read())
 if identity[:3]!=[expected['database'],expected['role'],expected['database_oid']] or type(identity[3]) is not int or identity[3]//10000!=expected['server_major'] or identity[4] is not False or identity[5]!=expected['system_identifier']:
  raise RuntimeError('GEH source map database mismatch')
 rows=c.execute(text("select external_id,content_hash from procurement_tenders where source='etp_gpb'")).all()
 print(json.dumps([list(r) for r in rows],ensure_ascii=False))
""" % SQL
 return dict(json.loads(cmd(['docker','exec','-i',API,'python','-c',code],timeout=50,input=json.dumps(binding.transaction_claim()).encode())))
def locks():
 # Keep the shared GPB/SIBUR lock contract in this release, not in a temporary worktree.
 from scripts.research import source_write_locks
 return source_write_locks

def process(snapshot):
 from scripts.research.import_gpb_geh_snapshots import normalize, replay
 from scripts.research.run_gpb_archive_import import verify_mi_backup_gate
 from scripts.research.geh_ta_backup import backup_ta_source, binding_from_environment, verify_source
 os.umask(0o077)
 parent=ROOT/'parallel-sources'
 if not re.fullmatch(r'geh-active-refresh-\d{8}T\d{6}Z',snapshot.name) or snapshot.is_symlink() or snapshot.resolve().parent!=parent.resolve():
  raise ValueError('snapshot is outside verified GEH capture root')
 summary=json.loads((snapshot/'capture-status.json').read_text())
 receipts=json.loads((snapshot/'gpb-geh-section-receipts.json').read_text())
 n=summary['expected_pages']
 if not summary['complete'] or summary['verified_pages']!=n or len(receipts)!=n or sorted(r['current_page'] for r in receipts)!=list(range(1,n+1)) or any(r['advertised_last_page']!=n for r in receipts):
  raise ValueError('source pagination incomplete or drifted')
 accepted=[];reviews=[];seen=set()
 for entry in replay(snapshot):
  try:
   row=normalize(entry)
   if row['external_id'] in seen:raise ValueError('duplicate source identity')
   seen.add(row['external_id'])
  except (KeyError,ValueError) as exc:reviews.append((entry['observation']['external_id'],str(exc)))
  else:accepted.append(entry)
 plan=snapshot/'verified-active-plan.json'
 if sha(plan)!=hashlib.sha256(json.dumps(accepted,ensure_ascii=False,indent=2).encode()).hexdigest() or accepted!=json.loads(plan.read_text()):
  raise ValueError('source replay plan changed')
 status_dir=snapshot/'guarded-ingest';status_dir.mkdir(mode=0o700,exist_ok=True)
 if status_dir.is_symlink() or status_dir.resolve().parent!=snapshot.resolve():raise ValueError('guarded ingest directory alias')
 state_file=status_dir/'state.json'
 if state_file.exists():
  prior_state=json.loads(state_file.read_text())
  if prior_state['status']=='completed':print(json.dumps(prior_state,ensure_ascii=False));return
  raise RuntimeError('unconfirmed previous attempt; manual reconciliation required')
 state={'status':'in_progress','created_at':utc(),'snapshot':str(snapshot),'plan_sha256':sha(plan),'valid':len(accepted),'review':len(reviews),'stage':'preflight'}
 def save(**kw):state.update(kw,updated_at=utc());atomic(state_file,state)
 def check_stop():
  if (RUN/'STOP').exists():raise OSError('operator STOP before write')
 save()
 try:
  lock=locks()
  # Same source-scoped locks as the running SIBUR/GEH workers, no concurrent GPB writer.
  with lock.source_guard(RUN,'gpb',lambda:(RUN/'STOP').exists()):
   check_stop()
   if shutil.disk_usage(ROOT).free < 15*1024**3:raise RuntimeError('disk safety threshold')
   binding=binding_from_environment()
   verify_source(binding)
   check_stop()
   existing=bound_ids(binding);new=[e for e in accepted if e['observation']['external_id'] not in existing]
   changed_known=sum(normalize(e)['content_hash']!=existing[e['observation']['external_id']] for e in accepted if e['observation']['external_id'] in existing)
   save(stage='reconciled',before=len(existing),new=len(new),known_changed_immutable=changed_known)
   if not new:
    save(status='completed',stage='no_new',inserted=0,replay_inserted=0,old_rows_unchanged=True)
    print(json.dumps(state,ensure_ascii=False));return
   # A shared backup gate serializes MI snapshots across independent source workers.
   with lock.backup_guard(RUN,lambda:False):
    check_stop()
    save(stage='fresh_MI_backup')
    backup=json.loads(cmd([VENV_PY,'-m','scripts.market_intelligence.backup_pq_postgres'],cwd=MI,timeout=330))
    gate=json.loads(cmd([VENV_PY,'-m','scripts.market_intelligence.verify_internal_runtime'],cwd=MI,timeout=150))
    verify_mi_backup_gate(backup, gate)
    check_stop()
    receipt=backup_ta_source(status_dir.resolve(strict=True),binding)
    check_stop()
    save(stage='backups_verified',mi_sha=backup['sha256'],ta_backup=receipt)
   raw=json.dumps({'accepted':new,'source_binding':binding.transaction_claim()},ensure_ascii=False).encode()
   payload=status_dir/'new-only.json'
   with payload.open('xb') as out:
    out.write(raw);out.flush();os.fsync(out.fileno())
   importer=Path(__file__).with_name('import_gpb_geh_snapshots.py').read_text()
   digest=sha(payload)
   check_stop()
   save(stage='inflight',inflight=True,source_input_sha256=digest)
   # Last cooperative STOP boundary: dispatch has not started. Once invoked,
   # keep reconciliation even when STOP arrives or acknowledgement is lost.
   if (RUN/'STOP').exists():
    save(stage='stopped_before_dispatch',inflight=False)
    raise OSError('operator STOP before write')
   result=json.loads(cmd(['docker','exec','-i',API,'python','-c',importer,'--bound-geh-source'],cwd=GPB,timeout=180,input=raw))
   replayed=json.loads(cmd(['docker','exec','-i',API,'python','-c',importer,'--bound-geh-source'],cwd=GPB,timeout=180,input=raw))
   after=bound_ids(binding)
   if result['inserted']!=len(new) or replayed['inserted'] or replayed['verified']!=len(new) or len(after)!=len(existing)+len(new) or any(after.get(k)!=v for k,v in existing.items()):
    raise RuntimeError('post-import source identity, replay or immutable history failed')
   if any(after.get(normalize(v)['external_id'])!=normalize(v)['content_hash'] for v in new):
    raise RuntimeError('new source hashes mismatch')
   save(status='completed',stage='verified',inflight=False,inserted=result['inserted'],after=len(after),result=result,replay_inserted=0,old_rows_unchanged=True)
   print(json.dumps(state,ensure_ascii=False))
 except Exception as exc:
  save(status='blocked',error_type=type(exc).__name__,error=str(exc)[:500])
  raise

def main():
 parser=argparse.ArgumentParser()
 parser.add_argument('--snapshot',type=Path,required=True)
 args=parser.parse_args()
 process(args.snapshot)
if __name__=='__main__':main()
