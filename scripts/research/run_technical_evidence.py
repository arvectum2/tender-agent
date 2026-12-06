"""Independent bounded technical capture and offline evidence scan.

No DB writes; all findings are lexical review candidates. Original archive protocol
worker owns protocol links exclusively, this lane owns other attachments only.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

from scripts.research.acquire_gpb_documents import capture, references
from scripts.research.capture_gpb_history_partitions import atomic
from scripts.research.technical_document_evidence import extract, read_verified_bytes

SUPPORTED={".doc",".xls",".rar",".7z",".zip",".docx",".xlsx",".pptx",".pdf"}
GPB_SUPPORTED={".doc",".xls",".rar",".7z",".zip",".docx",".xlsx",".pdf"}


def read(p):
    return json.loads(p.read_text())


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def review_extract(original,sha):
    try:
        return extract(original,sha)
    except (ValueError,KeyError,OSError,ET.ParseError,zipfile.BadZipFile,subprocess.SubprocessError,NotImplementedError) as exc:
        return {"schema":"technical_document_evidence_v1","source_sha256":sha,"status":"review",
                "parts":[],"review":[{"reason":type(exc).__name__+": "+str(exc)[:150]}]}


def gpb_tasks(details):
    refs=references(details)
    selected=[r for r in refs if r.get("document_role")!="published_protocol"
              and Path(r["original_filename"]).suffix.lower() in GPB_SUPPORTED]
    # Direct office files, then source package names; no repeated URL per procedure.
    unique={(r["external_id"],r["document_url"]):r for r in selected}
    return sorted(unique.values(),key=lambda r:(Path(r["original_filename"]).suffix.lower() in {".zip",".rar",".7z"},
                                                r["external_id"],r["document_url"])),len(refs)


def reconcile_gpb_receipt(originals, task_keys, row):
    key=(row["external_id"],row["document_url"])
    if key not in task_keys or any(row[k]!=v for k,v in task_keys[key].items()):
        raise ValueError("technical source reference mismatch")
    p=originals/row["file"]
    if p.is_symlink() or p.parent!=originals or not re.fullmatch(r"[a-f0-9]{64}",row["sha256"]):
        raise ValueError("technical original mismatch")
    read_verified_bytes(p,row["sha256"])
    return p


def gpb(root,out,limit,*,report_after_sha=None):
    details=root/"parallel-sources/geh-deadline-archive/detail-lane/details"
    originals=out/"originals"
    originals.mkdir(mode=0o700,exist_ok=True)
    tasks,refs=gpb_tasks(details)
    manifest=out/"capture-receipts.json"
    rows=read(manifest) if manifest.exists() else []
    seen={(r["external_id"],r["document_url"]) for r in rows}
    task_keys={(r["external_id"],r["document_url"]):r for r in tasks}
    verified={}
    recovered=0
    state=out/"state.json"
    atomic(state,{"status":"running","stage":"recover_extraction"})
    # Capture receipts and extraction completion have independent queues.
    for rc in rows:
        if rc["capture_status"]!="captured":
            continue
        path=reconcile_gpb_receipt(originals,task_keys,rc)
        sha=rc["sha256"]
        dest=out/(sha+".evidence.json")
        if dest.exists():
            continue
        if (out/"STOP").exists() or shutil.disk_usage(out).free<15*1024**3:
            atomic(state,{"status":"stopped","attempted":len(rows)})
            return
        if recovered>=limit:
            break
        evidence=review_extract(path,sha)
        atomic(dest,evidence)
        verified[sha]=evidence
        recovered+=1
    chosen=[r for r in tasks if (r["external_id"],r["document_url"]) not in seen][:limit-recovered]
    atomic(state,{"status":"running","selected":len(chosen),"detail_links":refs,"eligible":len(tasks)})
    for r in chosen:
        if (out/"STOP").exists() or shutil.disk_usage(out).free<15*1024**3:
            atomic(state,{"status":"stopped","attempted":len(rows)})
            return
        try:
            rc=capture(out,r)
        except (OSError,ValueError) as exc:
            rc={**r,"capture_status":"review","error":type(exc).__name__,"http_status":getattr(exc,"code",None)}
        rows.append(rc)
        atomic(manifest,rows)
        if rc.get("http_status") in {401,402,403,429,503}:
            atomic(state,{"status":"blocked","attempted":len(rows),"http_status":rc["http_status"]})
            return
        if (out/"STOP").exists() or shutil.disk_usage(out).free<15*1024**3:
            atomic(state,{"status":"stopped","attempted":len(rows)})
            return
        if rc["capture_status"]=="captured":
            path=reconcile_gpb_receipt(originals,task_keys,rc)
            sha=rc["sha256"]
            dest=out/(sha+".evidence.json")
            if not dest.exists():
                evidence=review_extract(path,sha)
                atomic(dest,evidence)
                verified[sha]=evidence
        time.sleep(1.5)
    # Reconcile exact original bytes and the immutable detail-link evidence.
    links=[]
    pinned={}
    for r in rows:
        if r["capture_status"]!="captured":
            continue
        p=reconcile_gpb_receipt(originals,task_keys,r)
        pinned[r["sha256"]]=p
        links.append({"source_sha256":r["sha256"],"external_id":r["external_id"],
                      "source_url":r["document_url"],"detail_sha256":r["detail_sha256"],"filename":r["original_filename"]})
    try:
        report=summary(out,links,originals=pinned,verified=verified,report_after_sha=report_after_sha)
    except ReportStopped:
        atomic(state,{"status":"stopped","attempted":len(rows)})
        return
    atomic(out/"report.json",report)
    atomic(state,{"status":"finished" if report["report_complete"] and len(seen|{(r["external_id"],r["document_url"]) for r in rows})==len(tasks) else "pending_extraction_or_report","attempted":len(rows),"captured":len(links),"eligible":len(tasks),
                  "report":{k:v for k,v in report.items() if k!="findings"}})
    print(read(state),flush=True)


def sibur(root,out,limit,*,report_after_sha=None):
    source=root/"sibur-archive-discovery/categories/documents"
    # Verify references against committed TA document captures; only read-only DB access.
    code="""import json,os
from sqlalchemy import create_engine,text
with create_engine(os.environ['AI_CORP_DATABASE_URL']).connect() as c:
 rows=c.execute(text("select t.external_id,d.sha256,d.raw_meta from procurement_tender_documents d join procurement_tenders t on t.id=d.tender_id where t.source='sibur_public'")).mappings()
 print(json.dumps([dict(r) for r in rows],ensure_ascii=False))
"""
    db=json.loads(subprocess.check_output(["docker","exec","arvectum-local-e2e-api-1","python","-c",code],timeout=60))
    known={(r["external_id"],r["sha256"]):r["raw_meta"] for r in db}
    links=[];originals={}
    for f in sorted(source.glob("*.json")):
        if len(f.stem)!=64:
            continue
        r=read(f)
        if r.get("status")!="captured":
            continue
        p=source/r["file"]
        sha=r["sha256"]
        if p.is_symlink() or p.parent!=source or checksum(p)!=sha:
            raise ValueError("SIBUR original mismatch")
        if p.suffix.lower() not in SUPPORTED:
            continue
        for ref in r["references"]:
            meta=known.get((ref["external_id"],sha),{})
            if not any(x["url"]==r["url"] and x["reference"]==ref for x in meta.get("capture_receipts",[])):
                continue
            links.append({"source_sha256":sha,"external_id":ref["external_id"],"source_url":r["url"],
                          "source_row":ref["source_row"],"list_sha256":ref["source_sha256"]})
            originals[sha]=p
    state=out/"state.json"
    count=0
    verified={}
    for sha,p in sorted(originals.items()):
        dest=out/(sha+".evidence.json")
        if dest.exists():
            continue
        if (out/"STOP").exists() or shutil.disk_usage(out).free<15*1024**3 or count>=limit:
            break
        evidence=review_extract(p,sha)
        atomic(dest,evidence)
        verified[sha]=evidence
        count+=1
        if count%20==0:
            atomic(state,{"status":"running","processed_new":count,"eligible":len(originals)})
    try:
        report=summary(out,links,originals=originals,verified=verified,report_after_sha=report_after_sha)
    except ReportStopped:
        atomic(state,{"status":"stopped","processed_new":count})
        return
    atomic(out/"report.json",report)
    atomic(state,{"status":"finished" if report["report_complete"] else "pending_extraction_or_report","processed_new":count,"eligible":len(originals),
                  "report":{k:v for k,v in report.items() if k!="findings"}})
    print(read(state),flush=True)


class ReportStopped(ValueError):
    pass


def summary(out,links,*,originals=None,verified=None,replay_limit=300,report_after_sha=None,isolated=False):
    by={}
    for r in links:
        by.setdefault(r["source_sha256"],[]).append(r)
    # Derived JSON is not an authority; verify against pinned originals.
    originals={} if originals is None else originals
    verified={} if verified is None else verified
    if isolated:
        from scripts.research.document_decoder import seam
        if verified:
            raise ValueError("isolated report requires fresh replay")
    def stopped():
        return (out/"STOP").exists() or (isolated and (out.parent/"STOP").exists())
    if type(replay_limit) is not int or not 1<=replay_limit<=300:
        raise ValueError("invalid extraction report budget")
    if report_after_sha is not None and report_after_sha not in by:
        raise ValueError("invalid extraction report cursor")
    if stopped():
        raise ReportStopped("extraction report stopped")
    ordered=sorted(by)
    start=ordered.index(report_after_sha)+1 if report_after_sha is not None else 0
    window=ordered[start:start+replay_limit]
    statuses=Counter();categories=Counter();proc={};findings=[]
    visited=[]
    deadline=time.monotonic()+90
    for sha in window:
        if stopped():
            raise ReportStopped("extraction report stopped")
        if time.monotonic()>=deadline:
            break
        if not re.fullmatch(r"[a-f0-9]{64}",sha):
            raise ValueError("invalid extraction identity")
        visited.append(sha)
        refs=by[sha]
        p=out/(sha+".evidence.json")
        if not p.exists():
            continue
        if p.is_symlink() or sha not in originals:
            raise ValueError("extraction original binding missing")
        if isolated:
            if shutil.disk_usage(out).free<15*1024**3:
                raise ReportStopped("extraction report stopped: insufficient disk space")
            # Do not begin a new full decoder run near the report deadline.
            if deadline-time.monotonic()<45:
                visited.pop()
                break
            e=seam.replay(originals[sha],sha,seam.read_saved(p))
        else:
            e=read(p)
            if (not isinstance(e,dict) or e.get("schema")!="technical_document_evidence_v1"
                    or e.get("source_sha256")!=sha
                    or e.get("status") not in {"extracted","empty","review","partial_review"}):
                raise ValueError("extraction identity or schema mismatch")
            if sha in verified:
                expected=verified[sha]
            else:
                if shutil.disk_usage(out).free<15*1024**3:
                    raise ReportStopped("extraction report stopped: insufficient disk space")
                expected=review_extract(originals[sha],sha)
            if json.dumps(e,sort_keys=True)!=json.dumps(expected,sort_keys=True):
                raise ValueError("extraction replay mismatch")
        statuses[e["status"]]+=1
        tags={k for part in e["parts"] for k in part["matches"]}
        categories.update(tags)
        for k in tags:
            proc.setdefault(k,set()).update(r["external_id"] for r in refs)
        if tags:
            findings.append({"source_sha256":sha,"refs":refs,"evidence":e})
    if stopped():
        raise ReportStopped("extraction report stopped")
    processed=sum(statuses.values())
    next_after=visited[-1] if visited and start+len(visited)<len(ordered) else None
    return {"schema":"technical_evidence_report_v2" if isolated else "technical_evidence_report_v1","linked_originals":len(by),"source_links":len(links),
            "report_complete":start==0 and processed==len(by),
            "report_after_sha":report_after_sha,"next_report_after_sha":next_after,
            "report_scope_originals":len(visited),"unverified_originals":len(by)-processed,
            "processed_originals":processed,"statuses":dict(statuses),
            "document_categories":dict(categories),"candidate_procedures_by_category":{k:len(v) for k,v in proc.items()},
            "findings":findings}


def gpb_isolated_offline(root,base,limit,*,report_after_sha=None):
    """Read existing GPB receipts only; no capture or legacy parser fallback."""
    from scripts.research.document_decoder import journal, seam

    if type(limit) is not int or not 1<=limit<=300:
        raise ValueError("bounded batch required")
    if (base/"STOP").exists():
        return
    journal.private_dir(base)
    out=base/"isolated-v2"
    out.mkdir(mode=0o700,exist_ok=True)
    journal.private_dir(out)
    fd=os.open(out/"executor.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    active=False
    try:
        import stat
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:
            raise ValueError("unsafe isolated executor lock")
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        def stopped():
            return (base/"STOP").exists() or (out/"STOP").exists()
        if stopped():
            return
        # A previous report is historical until this invocation finishes.
        atomic(out/"state.json",{"status":"running","schema":"technical_evidence_report_v2"})
        active=True
        tasks,_=gpb_tasks(root/"parallel-sources/geh-deadline-archive/detail-lane/details")
        task_keys={(r["external_id"],r["document_url"]):r for r in tasks}
        rows=read(base/"capture-receipts.json")
        originals={};links=[]
        for row in rows:
            if stopped():
                atomic(out/"state.json",{"status":"stopped"})
                return
            if row["capture_status"]!="captured":
                continue
            path=reconcile_gpb_receipt(base/"originals",task_keys,row)
            sha=row["sha256"]
            if sha in originals and originals[sha].suffix.lower()!=path.suffix.lower():
                raise ValueError("conflicting extraction format for source SHA")
            originals[sha]=path
            links.append({"source_sha256":sha,"external_id":row["external_id"],
                          "source_url":row["document_url"],"detail_sha256":row["detail_sha256"],
                          "filename":row["original_filename"]})
        count=0
        deadline=time.monotonic()+90
        for sha,path in sorted(originals.items()):
            if stopped():
                atomic(out/"state.json",{"status":"stopped"})
                return
            dest=out/(sha+".evidence.json")
            if dest.exists() or dest.is_symlink():
                continue
            if count>=limit or deadline-time.monotonic()<45 or shutil.disk_usage(out).free<15*1024**3:
                break
            saved=seam.extract(path,sha)
            if stopped():
                atomic(out/"state.json",{"status":"stopped"})
                return
            seam.save_new(dest,saved)
            count+=1
        try:
            report=summary(out,links,originals=originals,report_after_sha=report_after_sha,isolated=True)
        except ReportStopped:
            atomic(out/"state.json",{"status":"stopped"})
            return
        if stopped():
            atomic(out/"state.json",{"status":"stopped"})
            return
        atomic(out/"report.json",report)
        atomic(out/"state.json",{"status":"finished" if report["report_complete"] else "pending_extraction_or_report",
                                 "schema":report["schema"],"processed_originals":report["processed_originals"]})
        return report
    except Exception as exc:  # Leave the old report historical; record blocked state.
        if active:
            atomic(out/"state.json",{"status":"blocked","error":type(exc).__name__})
        raise
    finally:
        os.close(fd)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--mode",choices=["gpb","sibur","gpb-isolated-offline"],required=True)
    p.add_argument("--limit",type=int,default=100)
    p.add_argument("--report-after-sha",help="Explicit next report slice; never a cumulative verification claim")
    a=p.parse_args();os.umask(0o077)
    if not 1<=a.limit<=300:
        raise ValueError("bounded batch required")
    if a.mode=="gpb-isolated-offline":
        gpb_isolated_offline(a.root,a.root/"technical-evidence"/"gpb",a.limit,
                             report_after_sha=a.report_after_sha)
        return
    out=a.root/"technical-evidence"/a.mode
    out.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (out/"executor.lock").open("a") as l:
        fcntl.flock(l,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if (out/"STOP").exists():
            return
        try:
            (gpb if a.mode=="gpb" else sibur)(a.root,out,a.limit,report_after_sha=a.report_after_sha)
        except Exception as exc:
            atomic(out/"state.json",{"status":"blocked","error":type(exc).__name__,"reason":str(exc)[:150]})
            raise


if __name__=="__main__":
    main()
