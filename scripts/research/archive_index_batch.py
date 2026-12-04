"""Bounded archive queue adapter for the existing gated executor."""
from __future__ import annotations
import argparse, hashlib, json, os, shutil
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from scripts.research.process_sibur_document_batch import operate, select_batch, require_prewrite, verified_bytes, bounded_adaptive_index_batch, load_extraction_receipts, known_indexed_sources
from scripts.research.prepare_sibur_archive_index import ADMITTED_FORMATS as FORMATS


ARCHIVE_INDEX_BATCH_MAX = 10
ARCHIVE_INDEX_CHUNK_BUDGET = 200
ARCHIVE_HEAVY_SINGLETON_MAX = 120

def read(p): return json.loads(p.read_text())


def bridge_rows(root, digest):
    """Read and authenticate the plan; defer byte verification until selection."""
    bridge=root/'sibur-sales-map-20261115/archive-index-bridge-v1.json'
    raw=bridge.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=digest: raise ValueError('bridge digest mismatch')
    b=json.loads(raw)
    if b['schema']!='sibur_archive_index_bridge_v1': raise ValueError('bridge schema')
    src=root/'sibur-archive-discovery/categories/documents'
    rows={}; priority=set()
    for r in b['ready']:
        sha=r['sha256']; p=src/r['file']
        if (not isinstance(sha,str) or len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha)
                or p.parent!=src or p.name!=sha+p.suffix or p.suffix not in FORMATS
                or sha in rows or type(r['size_bytes']) is not int
                or not 0<r['size_bytes']<=25*1024*1024):
            raise ValueError('invalid source identity')
        refs=[x['reference'] for x in r['committed_captures']]
        rows[sha]={'sha256':sha,'file':p.name,'bytes':r['size_bytes'],'references':refs}
        if r['p0_scope']:priority.update(x['external_id'] for x in refs)
    return rows,priority


def stage_selected(root, batch):
    """Verify each selected original and staged copy; never trust metadata alone."""
    src=root/'sibur-archive-discovery/categories/documents'; dst=root/'documents'
    for r in batch:
        sha=r['sha256']; p=src/r['file']; target=dst/p.name
        if p.parent!=src or p.is_symlink() or p.name!=sha+p.suffix or p.suffix not in FORMATS:
            raise ValueError('invalid source identity')
        buf=verified_bytes(p,sha)
        if len(buf)!=r['bytes']: raise ValueError('size mismatch')
        if target.is_symlink(): raise ValueError('staged original mismatch')
        if target.exists():
            if verified_bytes(target,sha)!=buf: raise ValueError('staged original mismatch')
        else:
            if shutil.disk_usage(dst).free<15*1024**3: raise ValueError('disk threshold')
            tmp=target.with_suffix(target.suffix+'.bridge-partial')
            with tmp.open('xb') as f: f.write(buf);f.flush();os.fsync(f.fileno())
            os.link(tmp,target);tmp.unlink()


def stage(root, digest):
    """Explicit full audit helper; live processing uses stage_selected."""
    rows,priority=bridge_rows(root,digest)
    stage_selected(root,rows.values())
    return rows,priority


def execute_selected(dst, batch, mode, gate):
    """At most two read-only OOXML requests in flight. Ingest stays serial."""
    width = 2 if mode == 'extract' and all(
        Path(r['file']).suffix in {'.docx','.xlsx','.pptx'} for r in batch
    ) else 1
    if mode == 'extract':
        print('extraction_workers',width,flush=True)
    def work(row):
        require_prewrite(read(gate))
        return operate(dst,row,mode)
    if width == 1:
        for row in batch:
            result=work(row)
            print(*result,flush=True)
            if result[1]=='review':raise SystemExit(2)
    else:
        with ThreadPoolExecutor(max_workers=width) as pool:
            for start in range(0,len(batch),width):
                # Wait for all launched requests before any next wave.
                results=list(pool.map(work,batch[start:start+width]))
                for result in results:print(*result,flush=True)
                if any(r[1]=='review' for r in results):raise SystemExit(2)


def active_bridge_rows(root, rows):
    """Apply the existing SHA-bound review ledger to direct archive originals."""
    path = root / "sibur-archive-expansion-v86/member-index-queue-reviews-v1.json"
    if not path.exists():
        return rows
    ledger = read(path)
    if ledger.get("schema") != "sibur_member_queue_structural_reviews_v1" or not isinstance(ledger.get("rows"), dict):
        raise ValueError("review ledger schema mismatch")
    for h, row in ledger["rows"].items():
        if len(h) != 64 or any(c not in "0123456789abcdef" for c in h) or row.get("sha256") != h:
            raise ValueError("review ledger identity mismatch")
    return {h: row for h, row in rows.items() if h not in ledger["rows"]}


def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--digest',required=True);p.add_argument('--mode',choices=['extract','index']);p.add_argument('--gate',type=Path,required=True);p.add_argument('--limit',type=int,default=3);p.add_argument('--cap',type=int,default=100);a=p.parse_args();os.umask(0o077)
    require_prewrite(read(a.gate))
    if not 1<=a.limit<=ARCHIVE_INDEX_BATCH_MAX or not 1<=a.cap<=100:raise ValueError('batch bounds')
    os.environ['TA_BATCH_REQUEST_TIMEOUT']='180'
    rows,priority=bridge_rows(a.root,a.digest);rows=active_bridge_rows(a.root,rows);dst=a.root/'documents';indexed=known_indexed_sources(dst);receipts=load_extraction_receipts(dst,queue_indexed=indexed,queue_candidates=rows);batch=select_batch(dst,rows,priority,a.mode,a.limit,a.cap,total_chunk_budget=ARCHIVE_INDEX_CHUNK_BUDGET,heavy_fallback_max=ARCHIVE_HEAVY_SINGLETON_MAX if a.mode=="index" and a.cap==100 else None,extraction_receipts=receipts,indexed_sources=indexed)
    if a.mode == "index":batch=bounded_adaptive_index_batch(dst,batch,receipts)
    stage_selected(a.root,batch)
    print("staged_selected",len(batch),"of",len(rows),flush=True)
    if a.mode=="index":
        print("chunk_budget",ARCHIVE_INDEX_CHUNK_BUDGET,flush=True)
        if batch and "heavy_singleton_chunks" in batch[0]:
            n=batch[0]["heavy_singleton_chunks"]
            if len(batch)!=1 or not a.cap<n<=ARCHIVE_HEAVY_SINGLETON_MAX:
                raise ValueError("heavy singleton bounds")
            print("heavy_singleton",batch[0]["sha256"],n,flush=True)
    execute_selected(dst,batch,a.mode,a.gate)
    print('planned',len(batch),flush=True)

if __name__=='__main__':main()
