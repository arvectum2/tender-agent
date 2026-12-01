"""Pure per-hash classification of one frozen captured-member cohort.
No network, database, publication or index operation. Caller supplies verified
read-only DP identities and invokes planner coverage_observer under admission.
Unexplained discrepancies are UNKNOWN, never silently counted as blocked.
"""
import collections
import hashlib
import json
import re
from pathlib import Path
from scripts.research.prepare_sibur_member_index import FORMATS,COLLECTION

SHA=re.compile('[a-f0-9]{64}')
DP_FIELDS=('resource_id','document_id','canonical_uri','collection_id','extraction_status','chunks','embeddings')
DP_REASONS={'dp_extraction_review','dp_extraction_capped','dp_no_chunks','dp_chunk_cap'}
STRUCTURAL_REASONS={'invalid OOXML archive','OOXML validation failed','auto_deferred_file_processing_failure'}
SELECTED_REASONS=STRUCTURAL_REASONS-{'auto_deferred_file_processing_failure'}


def sha(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def valid_dp(h,d):
    return (isinstance(d,dict) and d.get('canonical_uri')=='content-sha256://'+h
            and d.get('collection_id')==COLLECTION and d.get('extraction_status')=='extracted'
            and type(d.get('chunks')) is int and d['chunks']>0 and type(d.get('embeddings')) is int
            and d['chunks']==d['embeddings'] and all(isinstance(d.get(k),str) and d[k] for k in ('resource_id','document_id')))


def valid_review(h,x,source):
    allowed={'dp':DP_REASONS,'structural':STRUCTURAL_REASONS,'selected':SELECTED_REASONS}[source]
    if not isinstance(x,dict) or x.get('sha256')!=h or not isinstance(x.get('reason'),str) or x['reason'] not in allowed:return False
    if x['reason']=='auto_deferred_file_processing_failure':
        return (x.get('review_required') is True and x.get('source_preserved') is True and x.get('scope')=='member'
                and type(x.get('attempts')) is int and x['attempts']>0 and x.get('phase') in {'extract','index','preflight'}
                and isinstance(x.get('plan_sha256'),str) and bool(SHA.fullmatch(x['plan_sha256'])))
    return True


def reconcile(groups,supported,candidates,ready,selected_reviews,*,index,registry,live_dp,structural_reviews,dp_reviews,pending):
    """Classify all observed groups; supported groups define the frozen eligible scope.

    live_dp must be a unique complete collection snapshot keyed by source hash;
    its adapter is responsible for SQL read-only, content hash and embedding checks.
    This function checks receipt identity, not underlying source bytes for every row.
    """
    def keyed(items):
        result={x['sha256']:x for x in items}
        if len(result)!=len(items) or not set(result)<=set(groups):raise ValueError('invalid cohort subset')
        return result
    supported=keyed(supported);candidates=keyed(candidates);ready=keyed(ready);selected=keyed(selected_reviews)
    if not set(candidates)<=set(supported) or not set(ready)|set(selected)<=set(candidates) or set(ready)&set(selected):raise ValueError('invalid planning subsets')
    expected={h for h,g in groups.items() if g['bytes'] and not g.get('extension_alias_review') and Path(g['file']).suffix in FORMATS}
    if expected!=set(supported):raise ValueError('eligible scope mismatch')
    rows=[]
    for h,g in sorted(groups.items()):
        if not SHA.fullmatch(h) or g['sha256']!=h:raise ValueError('invalid source identity')
        row={'sha256':h,'eligible':h in supported,'lineage_sha256':sha(g['chains']),'state':'unknown','reason':'unexplained','dp_identity':None}
        local=index.get(h);live=live_dp.get(h);reg=registry.get(h)
        if h not in supported:
            row.update(state='excluded',reason='empty_member' if not g['bytes'] else 'extension_alias_review' if g.get('extension_alias_review') else 'unsupported_format')
        elif (h in candidates and (h in dp_reviews or h in structural_reviews)) or (h in pending and h in dp_reviews) or (h in index and h in selected):
            row['reason']='contradictory_planning_or_review_state'
        elif local is not None or live is not None or reg is not None:
            if (valid_dp(h,local) and valid_dp(h,live) and all(local[k]==live[k] for k in DP_FIELDS)
                    and live.get('source_binding_verified') is True
                    and (reg is None or (reg.get('sha256')==h and reg.get('dp_index')==local))):
                row.update(state='indexed',reason='verified_dp_identity',dp_identity={k:live[k] for k in DP_FIELDS},lineage_pending=h in candidates)
            else:row['reason']='index_or_registry_binding_mismatch'
        elif h in dp_reviews or h in structural_reviews or h in selected:
            reasons=[];valid=True
            for source,mapping in [('dp',dp_reviews),('structural',structural_reviews),('selected',selected)]:
                if h in mapping:
                    x=mapping[h]
                    if not valid_review(h,x,source):valid=False;continue
                    reasons.append({'source':source,'reason':x['reason'],'receipt_sha256':sha(x)})
            if valid:row.update(state='blocked',reason='documented_review',review_receipts=reasons)
            else:row['reason']='unverified_blocking_receipt'
        elif h in candidates:
            row.update(state='pending',reason='selected_verified_preflight' if h in ready else 'extraction_receipt_pending_index' if h in pending else 'awaiting_bounded_preflight')
        rows.append(row)
    states=collections.Counter(r['state'] for r in rows if r['eligible'])
    if sum(states.values())!=len(supported):raise ValueError('cohort accounting mismatch')
    return {'schema':'sibur_member_coverage_ledger_v1','scope_sha256':sha(sorted(supported)),'rows':rows,'counts':dict(states),'eligible':len(supported),'observed':len(groups),'excluded':len(groups)-len(supported),'unexplained':states['unknown'],'all_eligible_classified':states['unknown']==0,'index_authorized':False,'production_authorized':False}


def normalize_live_dp(rows):
    """Keep invalid identities visible; never interpret broken DP rows as absent."""
    result={}
    for x in rows:
        uri=x['canonical_uri'];h=uri.removeprefix('content-sha256://')
        if uri!='content-sha256://'+h or not SHA.fullmatch(h) or h in result:
            raise ValueError('unexpected or duplicate live collection identity')
        item={k:x[k] for k in DP_FIELDS};n=item['chunks']
        item['source_binding_verified']=(x['content_hash']==h and type(n) is int and n>0
            and all(type(v) is int and v==n for v in (item['embeddings'],x['embedded'],x['ordinals'],x['hashed_chunks'],x['expected_embeddings'])))
        result[h]=item
    return result


DP_QUERY="""BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='10s';
SELECT COALESCE(json_agg(x),'[]') FROM (
 SELECT r.canonical_uri,r.collection_id,r.content_hash,r.resource_id::text,d.document_id::text,d.extraction_status,
 count(DISTINCT c.chunk_id) AS chunks,count(e.embedding_id) AS embeddings,
 count(DISTINCT e.chunk_id) AS embedded,count(DISTINCT c.ordinal) AS ordinals,
 count(DISTINCT c.chunk_id) FILTER (WHERE c.content_hash IS NOT NULL AND length(c.content_hash)=64) AS hashed_chunks,
 count(e.embedding_id) FILTER (WHERE e.provider='llama_cpp' AND e.model='Qwen3-Embedding-4B' AND e.dimension=2560) AS expected_embeddings
 FROM dp_resources r LEFT JOIN dp_documents d ON d.resource_id=r.resource_id
 LEFT JOIN dp_chunks c ON c.document_id=d.document_id LEFT JOIN dp_chunk_embeddings e ON e.chunk_id=c.chunk_id
 WHERE r.collection_id='tender-agent:sibur-public-research'
 GROUP BY r.canonical_uri,r.collection_id,r.content_hash,r.resource_id,d.document_id,d.extraction_status
) x; ROLLBACK;"""


def main():
    import argparse,os,stat,subprocess
    from datetime import UTC,datetime
    from scripts.research import prepare_sibur_member_queue as q
    from scripts.research.compare_sibur_queue_plans import phase,Snapshot
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',required=True,type=Path);p.add_argument('--private-output',required=True,type=Path);a=p.parse_args()
    root=a.root.resolve();out=a.private_output;repo=Path(__file__).resolve().parents[2]
    private=Path('/Volumes/ArvectumSSD/Arvectum/private/tender-agent/sibur-coverage-evidence')
    st=private.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:raise ValueError('private evidence directory unsafe')
    if out.parent!=private or private.resolve()!=private or not re.fullmatch(r'sibur-ac02-coverage-[0-9]{8}T[0-9]{6}Z\.json',out.name) or out.exists() or out.is_symlink():raise ValueError('unsafe evidence destination')
    if q.collector_waiting(root):raise ValueError('collector waiting')
    docs=root/'documents';base=root/'sibur-archive-expansion-v86';folder=root/'sibur-sales-map-20261115'
    regfile=base/'member-index-registry-v1.json';oldfile=base/'member-index-queue-reviews-v1.json'
    index=phase('local_index',lambda:q.local_index(docs));raw=regfile.read_bytes();registry=json.loads(raw)['rows'];oldraw=oldfile.read_bytes();old=json.loads(oldraw)['rows']
    pending,dp_reviews=phase('preflight_receipts',lambda:q.classify(q.load_extraction_receipts(docs,queue_indexed=index),index));known={h:r for h,r in old.items() if h not in index}
    priority_file,priority_sha=q.approved_queue(repo/'.agent/checkpoints/TA-SIBUR-SIONIKA-SALES-MAP-20261115.yaml',folder);pri_bytes=priority_file.read_bytes()
    if hashlib.sha256(pri_bytes).hexdigest()!=priority_sha:raise ValueError('priority changed')
    priorities={x['external_id']:x for x in json.loads(pri_bytes)['rows']}
    query=q.QUERY.replace("c.execute(text('SET TRANSACTION READ ONLY'))","c.execute(text('SET TRANSACTION READ ONLY')); c.execute(text(\"SET LOCAL statement_timeout='8s'\"))")
    if query==q.QUERY:raise ValueError('unexpected research SQL contract')
    db=phase('research_db',lambda:json.loads(subprocess.check_output(['docker','exec','arvectum-local-e2e-api-1','python','-c',query],timeout=10)))
    dp=phase('live_dp',lambda:json.loads(subprocess.check_output(['docker','exec','arvectum-postgres','psql','-X','-qAt','-w','-U','arvectum','-d','arvectum_data','-v','ON_ERROR_STOP=1','-c',DP_QUERY],timeout=12)))
    live=normalize_live_dp(dp);ledger=None;snapshot=Snapshot(root)
    def observe(groups,supported,candidates,ready,review):
        nonlocal ledger
        ledger=reconcile(groups,supported,candidates,ready,review,index=index,registry=registry,live_dp=live,structural_reviews=known,dp_reviews=dp_reviews,pending=pending)
    plan=phase('cohort_build',lambda:q.build(snapshot.path(base),snapshot.path(root/'sibur-archive-discovery/categories/documents'),db,index,10,set(known)|set(dp_reviews),pending,registry,priorities,coverage_observer=observe))
    if ledger is None or ledger['observed']!=plan['counts']['unique_members'] or ledger['eligible']!=plan['counts']['supported_candidates']:raise ValueError('observer/plan count mismatch')
    if regfile.read_bytes()!=raw or oldfile.read_bytes()!=oldraw or priority_file.read_bytes()!=pri_bytes:raise ValueError('shared input drift')
    ledger.update(observed_at=datetime.now(UTC).isoformat(),source_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=repo,text=True).strip(),registry_sha256=hashlib.sha256(raw).hexdigest(),structural_ledger_sha256=hashlib.sha256(oldraw).hexdigest(),priority_sha256=priority_sha,research_db_snapshot_sha256=sha(db),live_dp_snapshot_sha256=sha(dp),local_index_sha256=sha(index),snapshot_manifest_sha256=sha(snapshot.manifest()),scope_limit='captured_member_groups_only_not_whole_market',plan_counts=plan['counts'])
    data=json.dumps(ledger,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
    if len(data)>32*1024**2:raise ValueError('evidence byte bound')
    fd=os.open(out,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
    directory=os.open(private,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(directory)
    finally:os.close(directory)
    if out.read_bytes()!=data:raise ValueError('evidence readback mismatch')
    print(json.dumps({k:v for k,v in ledger.items() if k!='rows'}|{'receipt_file':out.name,'receipt_sha256':hashlib.sha256(data).hexdigest()},sort_keys=True),flush=True)
    return 0 if ledger['all_eligible_classified'] else 2


if __name__=='__main__':raise SystemExit(main())
