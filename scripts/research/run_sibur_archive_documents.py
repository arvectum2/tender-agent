"""Acquire and link source-bound archive documents, independently of the active DP index."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import ssl
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, ProxyHandler, build_opener

from scripts.research.acquire_sibur_documents import (
    SUPPORTED,
    fetch,
    type_matches,
)
from scripts.research.capture_sibur_archive import atomic
from scripts.research.capture_sibur_public_snapshot import NoRedirect
from scripts.research.import_sibur_public_snapshot import build_rows
from scripts.research.run_sibur_archive_import import (
    API,
    MI_PY,
    backup_ta,
    command,
    prepare_with_originals,
)
from scripts.research.triage_sibur_document_text import classify_text
from src.modules.tender_connectors.sibur.archive_parser import canonical_archive_json

ALLOWED=SUPPORTED | {".pptx"}
COMPRESSED={".zip", ".7z", ".rar"}
GAP_SHA="ed7265020c235c7f384eaf6f60df70a8760135e1dd31b15737b92382d10d9ce9"
ARCHIVE_BATCH_SIZE=100
ARCHIVE_BATCH_MAX=100
MAX_PENDING_BATCHES=3
RESTRICTED={401,402,403,429,503}


def stamp():
    return datetime.now(UTC).isoformat()


def source_refs(root, hashes):
    folder=root/"import"
    state=json.loads((folder/"state.json").read_text())
    cursors=state.get("cursors",{})
    refs=defaultdict(list)
    priority=set()
    ids=set()
    for f in sorted(folder.glob("*.result.json")):
        rc=json.loads(f.read_text())
        sha=rc["source_input_sha256"]
        if f.name!=sha+".result.json" or rc["replay"]["inserted"]:
            raise ValueError("invalid import receipt")
        raw=(folder/(sha+".input.json")).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=sha:
            raise ValueError("archival input integrity mismatch")
        payload=json.loads(raw)
        pages=payload["pages"]
        cat=pages[0]["category"]
        nums=[x["page"] for x in pages]
        if nums[-1]>cursors.get(cat,0):
            continue
        expected, originals = prepare_with_originals(root,cat,nums)
        if canonical_archive_json(payload)!=canonical_archive_json(expected):
            raise ValueError("raw archive replay mismatch")
        records=build_rows(payload["groups"],archive=True,archive_payload=payload,originals=originals)
        for group, record in zip(payload["groups"], records, strict=True):
            key=record["external_id"]
            if hashes.get(key)!=record["content_hash"]:
                continue
            ids.add(key)
            for o in group["observations"]:
                if classify_text(o["title"]+" "+o["subject"]):
                    priority.add(key)
                for url in o["documentation_urls"]:
                    ref={"external_id":key,"source_sha256":o["source_sha256"],
                         "source_row":o["source_row"],"source_url":o["source_url"]}
                    if ref not in refs[url]:
                        refs[url].append(ref)
    return dict(refs),priority,len(ids)


def archive_tls_context():
    # Use the verified Homebrew trust bundle on the Mac mini, not an
    # incomplete CA set in the baseline venv. Keep TLS verification enabled.
    bundle = Path("/opt/homebrew/etc/openssl@4/cert.pem")
    return ssl.create_default_context(cafile=str(bundle) if bundle.is_file() else None)


def acquisition_order(refs, priority, requested=()):
    """Prefer requested procedure/URL pairs only when already source-bound."""
    ranks={}
    for row in requested:
        url=row["url"]
        if url in refs and set(row["ids"]) & {r["external_id"] for r in refs[url]}:
            ranks[url]=min(ranks.get(url,3),0 if row["p0"] else 1)
    return sorted(refs,key=lambda u:(ranks.get(u,2),not any(r["external_id"] in priority for r in refs[u]),Path(urlsplit(u).path).suffix.lower()==".pdf",u))


def requested_order(out):
    p=out/"priority-queue.json"
    if not p.exists():
        return []
    if p.is_symlink():
        raise ValueError("unsafe priority queue path")
    d=json.loads(p.read_text())
    if d.get("schema")!="sibur_source_bound_acquisition_priority_v1" or not isinstance(d.get("rows"),list) or len(d["rows"])>20000:
        raise ValueError("invalid priority queue")
    return d["rows"]


def archive_gap(runtime_root, refs):
    """Use the frozen V86 gap only for URL/ID pairs confirmed by imported pages."""
    path=runtime_root/"sibur-sales-map-20261115/sibur-acquisition-gap-v86.json"
    raw=path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=GAP_SHA:
        raise ValueError("V86 gap manifest changed")
    requested=[]; wanted=set()
    for row in json.loads(raw)["rows"]:
        url=row["url"]
        if row["format"] not in COMPRESSED or not row["verified_origin"] or url not in refs:
            continue
        ids=set(row["ids"]) & {r["external_id"] for r in refs[url]}
        if not ids:continue
        requested.append({"url":url,"ids":sorted(ids),"p0":row["p0"]})
        wanted.add(url)
    return requested,wanted


def adopt_pilot(pilot,out,refs,wanted):
    """Reuse verified pilot bytes; canonical refs are reconstructed from committed pages."""
    for path in sorted(pilot.glob("*.json")):
        if len(path.stem)!=64:continue
        r=json.loads(path.read_text());url=r["url"]
        if url not in wanted or r["status"]!="captured":continue
        identity=hashlib.sha256(url.encode()).hexdigest()
        if path.stem!=identity:raise ValueError("pilot receipt identity mismatch")
        receipt=out/(identity+".json")
        if receipt.exists():continue
        if not any(x in refs[url] for x in r["references"]):
            raise ValueError("pilot reference mismatch")
        source=pilot/r["file"]
        if source.parent!=pilot or source.is_symlink() or source.stem!=r["sha256"] or source.stat().st_size!=r["bytes"]:
            raise ValueError("pilot original identity mismatch")
        raw=source.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=r["sha256"] or not type_matches(raw,source.suffix):
            raise ValueError("pilot original integrity mismatch")
        target=out/source.name
        if target.is_symlink():raise ValueError("pilot target symlink")
        if not target.exists():
            with target.open("xb") as f:
                f.write(raw);f.flush();os.fsync(f.fileno())
        if hashlib.sha256(target.read_bytes()).hexdigest()!=r["sha256"]:
            raise ValueError("pilot target integrity mismatch")
        atomic(receipt,{**r,"references":refs[url],"observed_at":r.get("observed_at",stamp()),"pilot_receipt_sha256":hashlib.sha256(path.read_bytes()).hexdigest()})


def acquire(out, refs, priority, limit, allowed=ALLOWED, requested=None, wanted=None):
    if not 1<=limit<=ARCHIVE_BATCH_MAX:
        raise ValueError("bounded archive batch")
    opener=build_opener(ProxyHandler({}),NoRedirect(),HTTPSHandler(context=archive_tls_context()))
    done=[]
    candidates=acquisition_order(refs,priority,requested_order(out) if requested is None else requested)
    for url in candidates:
        ext=Path(urlsplit(url).path).suffix.lower()
        if ext not in allowed or (wanted is not None and url not in wanted):
            continue
        receipt=out/(hashlib.sha256(url.encode()).hexdigest()+".json")
        if receipt.exists():
            old=json.loads(receipt.read_text())
            if old["url"]!=url:
                raise ValueError("receipt URL mismatch")
            if old["status"]=="captured":
                file=out/old["file"]
                if file.is_symlink() or file.parent!=out or hashlib.sha256(file.read_bytes()).hexdigest()!=old["sha256"]:
                    raise ValueError("captured original mismatch")
                if any(r not in refs[url] for r in old["references"]):
                    raise ValueError("previous source reference missing")
                if old["references"]!=refs[url]:
                    atomic(receipt,{**old,"references":refs[url]})
            continue
        if (out/"STOP").exists():
            break
        if len(done)>=limit:
            continue
        rc={"url":url,"references":refs[url],"observed_at":stamp()}
        try:
            raw,mime=fetch(opener,url)
            if not type_matches(raw,ext):
                raise ValueError("signature mismatch")
            sha=hashlib.sha256(raw).hexdigest()
            file=out/(sha+ext)
            if not file.exists():
                with file.open("xb") as f:
                    f.write(raw)
                    f.flush()
                    os.fsync(f.fileno())
            if file.is_symlink() or hashlib.sha256(file.read_bytes()).hexdigest()!=sha:
                raise ValueError("original SHA mismatch")
            rc.update(status="captured",sha256=sha,bytes=len(raw),mime=mime,file=file.name)
        except (ValueError,OSError) as exc:
            rc.update(status="review",error=type(exc).__name__,http_status=getattr(exc,"code",None))
        atomic(receipt,rc)
        done.append(rc)
        if rc.get("http_status") in RESTRICTED:
            raise ValueError("public source access restricted")
        time.sleep(1.5)
    return len(done)


def captures(out,refs):
    rows=[]
    for f in sorted(out.glob("*.json")):
        if len(f.stem)!=64:
            continue
        r=json.loads(f.read_text())
        if r["status"]!="captured":
            continue
        if r["references"]!=refs[r["url"]]:
            raise ValueError("archive reference mismatch")
        path=out/r["file"]
        if (path.is_symlink() or path.parent!=out or path.stem!=r["sha256"]
                or path.stat().st_size!=r["bytes"] or hashlib.sha256(path.read_bytes()).hexdigest()!=r["sha256"]):
            raise ValueError("archive original mismatch")
        rows.append(r)
    return rows


@contextmanager
def linkage_lock(runtime, out, wait):
    """Try once while capture can continue; otherwise wait interruptibly."""
    with (runtime/"mutation.lock").open("a") as lock:
        while not (out/"STOP").exists():
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                if not wait:
                    yield False
                    return
                time.sleep(1)
            else:
                try:
                    yield True
                finally:
                    fcntl.flock(lock,fcntl.LOCK_UN)
                return
        yield False


def document_link_code(repo):
    folder = repo / "scripts/research"
    source = (folder / "reconciled_sibur_index.py").read_text()
    # Use the shared validator definition from this candidate, not from the
    # deployed container. Only these pure definitions cross the boundary.
    import ast
    tree = ast.parse(source)
    functions = {n.name: ast.get_source_segment(source, n) for n in tree.body
                 if isinstance(n, ast.FunctionDef)}
    marker = "from scripts.research.reconciled_sibur_index import valid_dp, verify_dp"
    code = (folder / "link_sibur_document_receipts.py").read_text()
    if code.count(marker) != 1:
        raise ValueError("document-link validator packaging mismatch")
    # COLLECTION is defined by the receiving script before any call.
    code = code.replace(marker, "import re\n\n" + functions["valid_dp"] + "\n\n" + functions["verify_dp"])
    compile(code, "<document linker>", "exec")
    return code


def run(root,runtime,mi,repo,out,state):
    path=out/"state.json"
    def update(**kwargs):
        state.update(kwargs,updated_at=stamp(),pid=os.getpid())
        atomic(path,state)
    if state.get("inflight") or state.get("status")=="blocked":
        update(status="blocked",error="unconfirmed or blocked prior run; reconcile before retry")
        return
    code=document_link_code(repo)
    query='''import os,json
from sqlalchemy import create_engine,text
e=create_engine(os.environ["AI_CORP_DATABASE_URL"])
with e.connect() as c:
 print(json.dumps(dict(c.execute(text("select external_id,content_hash from procurement_tenders where source='sibur_public'")).all())))
'''
    while not (out/"STOP").exists():
        if shutil.disk_usage(out).free < 15*1024**3:
            raise ValueError("disk safety threshold")
        update(status="running",step="replay committed archive pages and DB identity")
        hashes=json.loads(command(["docker","exec",API,"python","-c",query],repo,60))
        refs,priority,n=source_refs(root,hashes)
        digest=hashlib.sha256(json.dumps(refs,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        update(step="acquire archive documents",verified_db_rows=n,document_urls=len(refs),
               supported_urls=sum(Path(urlsplit(u).path).suffix.lower() in ALLOWED for u in refs),
               source_refs_sha256=digest)
        compressed=state.get("format_scope")=="compressed_archive_v86"
        if compressed:
            requested,wanted=archive_gap(runtime.parent,refs)
            adopt_pilot(runtime.parent/"sibur-archive-expansion-v86",out,refs,wanted)
            update(compressed_target_urls=len(wanted),compressed_attempted=sum((out/(hashlib.sha256(u.encode()).hexdigest()+".json")).exists() for u in wanted))
        pending=state.get("pending_batches",0)
        if type(pending) is not int or not 0<=pending<=MAX_PENDING_BATCHES:
            raise ValueError("invalid pending capture batch count")
        update(archive_batch_size=ARCHIVE_BATCH_SIZE,max_pending_batches=MAX_PENDING_BATCHES)
        attempted=0
        pilot_only=compressed and not state.get("compressed_pilot_linked")
        acquisition_skipped=pending>=MAX_PENDING_BATCHES or pilot_only
        if not acquisition_skipped:
            # Reserve before download. A process crash cannot forget a batch
            # of unsynced originals. Capture receipts remain immutable.
            update(pending_batches=pending+1)
            attempted=acquire(out,refs,priority,ARCHIVE_BATCH_SIZE,COMPRESSED,requested,wanted) if compressed else acquire(out,refs,priority,ARCHIVE_BATCH_SIZE)
        if (out/"STOP").exists():
            update(status="stopped",step="operator STOP before linkage")
            return
        rows=captures(out,refs)
        payload=json.dumps({"captures":rows,"indexed":{},"preserve_existing_index":True},ensure_ascii=False).encode()
        sha=hashlib.sha256(payload).hexdigest()
        if rows and state.get("sync_sha")!=sha:
            update(step="wait shared mutation lock",captures=len(rows),pending_sha=sha)
            with linkage_lock(runtime,out,wait=not attempted or state["pending_batches"]>=MAX_PENDING_BATCHES) as locked:
                if not locked:
                    if (out/"STOP").exists():
                        update(status="stopped",step="operator STOP with pending captures")
                        return
                    update(step="deferred linkage; continue bounded capture",deferred_linkages=state.get("deferred_linkages",0)+1)
                    continue
                update(step="fresh MI backup and gate")
                command([MI_PY,"-m","scripts.market_intelligence.backup_pq_postgres"],mi)
                gate=json.loads(command([MI_PY,"-m","scripts.market_intelligence.verify_internal_runtime"],mi))
                if gate.get("status")!="pass" or not gate.get("backup",{}).get("sha256"):
                    raise ValueError("MI acceptance gate failed")
                backup=backup_ta(out)
                update(step="archive document linkage",inflight=True,backup=backup,
                       mi_backup_sha256=gate["backup"]["sha256"])
                args=["docker","exec","-i",API,"python","-c",code]
                result=json.loads(command(args,repo,180,payload))
                repeat=json.loads(command(args,repo,180,payload))
                if repeat["inserted"] or repeat["verified_links"]!=result["verified_links"]:
                    raise ValueError("archive doc replay mismatch")
                atomic(out/f"sync-{sha}.json",{"result":result,"replay":repeat,"backup":backup})
                update(inflight=False,sync_sha=sha,links=result,committed_captures=len(rows),pending_batches=0)
        update(captures=len(rows),cycles=state.get("cycles",0)+1,pending_batches=0,committed_captures=len(rows))
        if pilot_only:
            if not any(x.get("pilot_receipt_sha256") for x in rows):
                raise ValueError("V86 pilot unavailable for verified linkage")
            update(compressed_pilot_linked=True,step="V86 pilot linkage accepted")
            continue
        if acquisition_skipped:
            # A full spool is backpressure, not proof of a drained source.
            continue
        if not attempted:
            if json.loads((root/"import/state.json").read_text())["status"] in {"finished","blocked","stopped"}:
                update(status="finished",step="compressed archive gap queue drained" if compressed else "supported archive originals queue drained")
                return
            update(status="waiting",step="await archive imports")
            time.sleep(45)
        else:
            time.sleep(4)
    update(status="stopped")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","runtime","mi","repo"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--compressed-archives",action="store_true")
    a=p.parse_args();os.umask(0o077)
    out=a.root/"documents"
    out.mkdir(mode=0o700,exist_ok=True)
    with (out/"executor.lock").open("a") as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            print("archive document executor already running")
            return
        path=out/"state.json"
        s=json.loads(path.read_text()) if path.exists() else {"status":"new"}
        if a.compressed_archives:
            if s.get("inflight") or s.get("status") not in {"finished","waiting","new","stopped","running"}:
                raise ValueError("unreconciled archive collector")
            s["format_scope"]="compressed_archive_v86"
            atomic(path,s)
        try:
            run(a.root,a.runtime,a.mi,a.repo,out,s)
        except Exception as exc:
            s.update(status="blocked",error_type=type(exc).__name__,error=str(exc)[:300],updated_at=stamp())
            atomic(path,s)
            raise


if __name__=="__main__":
    main()
