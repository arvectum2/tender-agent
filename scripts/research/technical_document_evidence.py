"""Bounded offline technical text extraction. No macros, external links, or OCR."""
from __future__ import annotations

import hashlib
import io
import os
import re
import select
import signal
import stat
import subprocess
import tempfile
import time
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.parsers import expat

MAX_TEXT=1_000_000
MAX_XML=20_000_000
MAX_ARCHIVE=100_000_000
MAX_ORIGINAL=25*1024**2
MAX_ARCHIVE_SECONDS=90
MAX_PARTS=3000
OFFICE={".docx",".xlsx",".pptx"}
DOCUMENTS=OFFICE|{".pdf",".doc",".xls"}
PATTERNS={
    "pq_equipment":r"\b(?:УКРМ|STATCOM|СТАТКОМ|SVC|SVG|АФГ|активн\w+\s+фильтр\w+\s+гармоник|статическ\w+\s+компенсатор\w*|тиристорн\w+\s+компенсатор\w*)\b|установк\w+\s+компенсаци\w*\s+реактивн\w+\s+мощност\w*|фильтр\w*\s+(?:высш\w+\s+)?гармоник\w*|конденсаторн\w+\s+установк\w*",
    "pq_requirement":r"компенсаци\w*\s+реактивн\w+\s+мощност\w*|реактивн\w+\s+мощност\w*|качество\s+электр(?:оэнерги\w*|ическ\w+\s+энерги\w*)|коэффициент\w*\s+мощност\w*|коэффициент\w*\s+гармоническ\w+|\b(?:THD|cos\s*φ|cos\s*phi)\b|несинусоидальност\w*",
    "electrical":r"\b(?:КРУ|КТП|РЗА)\b|трансформатор\w*|электропривод\w*|частотн\w+\s+преобразовател\w*",
    "automation":r"\b(?:АСУ\s*ТП|КИПиА|КИП|ПТК)\b|телемеханик\w*|контроллер\w*",
    "engineering":r"проектирован\w*|пусконаладочн\w*|модернизац\w*|техническ\w+\s+перевооруж\w*"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_verified_bytes(path, expected_sha):
    """Read a pinned regular file, at most its initial size plus one."""
    def identity(st):
        return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    before = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_ORIGINAL:
        raise ValueError("original bounds")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb", buffering=0) as reader:
        if identity(os.fstat(reader.fileno())) != identity(before):
            raise ValueError("original identity changed")
        raw = bytearray()
        while len(raw) <= before.st_size:
            chunk = reader.read(min(65536, before.st_size + 1 - len(raw)))
            if not chunk:
                break
            raw.extend(chunk)
        if (len(raw) != before.st_size
                or identity(os.fstat(reader.fileno())) != identity(before)
                or identity(path.stat(follow_symlinks=False)) != identity(before)):
            raise ValueError("original identity changed")
    if digest(raw) != expected_sha:
        raise ValueError("original SHA mismatch")
    return bytes(raw)


class BudgetExceeded(ValueError):
    """An aggregate limit stops the entire extraction, not just a member."""


def remaining(deadline, cap=25):
    budget = min(cap, deadline - time.monotonic())
    if budget <= 0:
        raise BudgetExceeded("archive deadline exhausted")
    return budget


def safe_zip(raw, *, office_ext=None):
    if not 0 < len(raw) <= MAX_ORIGINAL:
        raise ValueError("compressed archive bounds")
    z=zipfile.ZipFile(io.BytesIO(raw))
    infos=z.infolist()
    if (len(infos)>3000 or sum(i.file_size for i in infos)>MAX_ARCHIVE
            or sum(i.file_size for i in infos)>len(raw)*200
            or any(i.flag_bits&1 for i in infos)
            or len({i.filename for i in infos})!=len(infos)):
        z.close()
        raise ValueError("archive bounds or encryption")
    try:
        # OOXML has one mandatory literal bracketed root name. Admit it
        # only in an explicitly selected Office package with its payload
        # part present. Generic ZIPs and external archive names stay strict.
        office_part = {
            ".docx": r"word/document\.xml",
            ".xlsx": r"xl/worksheets/sheet[0-9]+\.xml",
            ".pptx": r"ppt/slides/slide[0-9]+\.xml",
        }.get(office_ext)
        manifest_allowed = office_part is not None and any(
            not i.is_dir() and re.fullmatch(office_part, i.orig_filename) for i in infos
        )
        seen = set()
        for info in infos:
            name = info.orig_filename
            key = unicodedata.normalize("NFC", name.rstrip("/")).casefold()
            kind = stat.S_IFMT(info.external_attr >> 16) if info.create_system == 3 else 0
            canonical_manifest = manifest_allowed and name == "[Content_Types].xml" and not info.is_dir()
            if ((not safe_archive_name(name) and not canonical_manifest) or key in seen
                    or kind not in (0, stat.S_IFDIR if info.is_dir() else stat.S_IFREG)
                    or (info.external_attr & 0x400)):
                raise ValueError("unsafe or duplicate archive member")
            seen.add(key)
    except BaseException:
        z.close()
        raise
    return z


def xml_part(z,name):
    info=z.getinfo(name)
    if info.file_size>MAX_XML:
        raise ValueError("XML size bound")
    with z.open(info) as reader:
        raw = reader.read(info.file_size + 1)
    if len(raw) != info.file_size:
        raise ValueError("XML size mismatch")
    # Reject declarations at the parser level, including UTF-16 input,
    # before ElementTree is allowed to construct the document.
    def reject(*_args):
        raise ValueError("XML declaration rejected")

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = reject
    parser.EntityDeclHandler = reject
    parser.ExternalEntityRefHandler = reject
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise ValueError("invalid XML") from exc
    return ET.fromstring(raw)


def local(tag):
    return tag.rsplit("}",1)[-1]


def bounded(text):
    if len(text)>MAX_TEXT:
        raise ValueError("text limit; no complete extraction claim")
    return text


def office_parts(raw,ext):
    with safe_zip(raw, office_ext=ext) as z:
        names=set(z.namelist())
        if ext==".docx":
            root=xml_part(z,"word/document.xml")
            text="\n".join("".join(t.text or "" for t in p.iter() if local(t.tag)=="t")
                           for p in root.iter() if local(p.tag)=="p")
            yield "word/document.xml",bounded(text)
        elif ext==".xlsx":
            shared=[]
            if "xl/sharedStrings.xml" in names:
                root=xml_part(z,"xl/sharedStrings.xml")
                shared=["".join(t.text or "" for t in si.iter() if local(t.tag)=="t") for si in root if local(si.tag)=="si"]
            for name in sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml",n)):
                root=xml_part(z,name)
                lines=[]
                expanded_chars = 0
                for row in root.iter():
                    if local(row.tag)!="row":
                        continue
                    cells=[]
                    for c in row:
                        if local(c.tag)!="c":
                            continue
                        val=next((v.text or "" for v in c if local(v.tag)=="v"),"")
                        if c.get("t")=="s":
                            if not val.isdecimal() or int(val)>=len(shared):
                                raise ValueError("invalid shared string reference")
                            val=shared[int(val)]
                        elif c.get("t")=="inlineStr":
                            val="".join(t.text or "" for t in c.iter() if local(t.tag)=="t")
                        expanded_chars += len(val) + bool(cells)
                        if expanded_chars + bool(lines) > MAX_TEXT:
                            raise ValueError("text limit; no complete extraction claim")
                        cells.append(val)
                    expanded_chars += bool(lines)
                    if expanded_chars > MAX_TEXT:
                        raise ValueError("text limit; no complete extraction claim")
                    lines.append("\t".join(cells))
                yield name,bounded("\n".join(lines))
        elif ext==".pptx":
            for name in sorted(n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml",n)):
                root=xml_part(z,name)
                yield name,bounded("\n".join("".join(t.text or "" for t in p.iter() if local(t.tag)=="t")
                                             for p in root.iter() if local(p.tag)=="p"))
        else:
            raise ValueError("unsupported office format")


def matches(text):
    result={}
    for category,pattern in PATTERNS.items():
        hits=[]
        for m in re.finditer(pattern,text,re.IGNORECASE):
            a,b=max(0,m.start()-90),min(len(text),m.end()+90)
            hits.append({"start":m.start(),"end":m.end(),"match":m.group(),"excerpt_start":a,"excerpt_end":b,"excerpt":text[a:b]})
            if len(hits)>=30:
                break
        if hits:
            result[category]=hits
    return result


def archive_stream(args, limit, timeout=25, *, source_bytes=None):
    # Bounded stdout; RAR input uses a genuinely non-seekable pipe so libarchive
    # cannot select the embedded ZIP at the end of a stored Office member.
    if timeout <= 0 or limit < 0:
        raise ValueError("archive deadline or size budget exhausted")
    if source_bytes is not None:
        if not 0 < len(source_bytes) <= MAX_ORIGINAL or args[0] != "/usr/bin/bsdtar":
            raise ValueError("archive input bounds")
        args = [*args[:2], "-", *args[3:]]
    env=dict(os.environ, LC_ALL="en_US.UTF-8")
    proc=subprocess.Popen(args, stdin=subprocess.PIPE if source_bytes is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, close_fds=True,
                          start_new_session=True)
    out=bytearray(); deadline=time.monotonic()+timeout
    offset = 0
    try:
        if proc.stdin is not None:
            os.set_blocking(proc.stdin.fileno(), False)
        while True:
            wait=deadline-time.monotonic()
            if wait <= 0:
                raise ValueError("archive read timeout")
            pending = [proc.stdin] if proc.stdin is not None and not proc.stdin.closed else []
            readable, writable, _ = select.select([proc.stdout], pending, [], wait)
            if not readable and not writable:
                raise ValueError("archive read timeout")
            if writable:
                try:
                    offset += os.write(proc.stdin.fileno(), memoryview(source_bytes)[offset:offset+65536])
                except BlockingIOError:
                    pass
                except BrokenPipeError:
                    proc.stdin.close()
                if offset == len(source_bytes) and not proc.stdin.closed:
                    proc.stdin.close()
            if readable:
                chunk=os.read(proc.stdout.fileno(),min(65536,limit-len(out)+1))
                if not chunk:break
                out.extend(chunk)
                if len(out)>limit:raise ValueError("archive stream size bound")
        if proc.stdin is not None and not proc.stdin.closed:
            proc.stdin.close()
        if proc.wait(timeout=remaining(deadline)):
            raise ValueError("archive read failed")
        return bytes(out)
    finally:
        # On interrupted reads the leader has not been reaped yet.
        # Terminate its whole session's initial process group, not just
        # the leader. Do not signal a potentially reused ID after wait().
        if proc.returncode is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            finally:
                proc.wait(timeout=5)
        if proc.stdin is not None and not proc.stdin.closed:
            proc.stdin.close()
        proc.stdout.close()


def safe_archive_name(name):
    return (bool(name) and len(name)<=1024 and not name.startswith(("/","-"))
            and not any(ord(c)<32 or c in "\\:*?[]" for c in name)
            and all(p not in ("",".","..") for p in name.rstrip("/").split("/")))


def external_archive_members(path, raw, ext, *, deadline=None):
    if deadline is None:
        deadline = time.monotonic() + MAX_ARCHIVE_SECONDS
    if not 0 < len(raw) <= MAX_ORIGINAL:
        raise ValueError("compressed archive bounds")
    if ext==".rar" and not raw.startswith((b"Rar!\x1a\x07\x00",b"Rar!\x1a\x07\x01\x00")):
        raise ValueError("RAR signature mismatch")
    if ext==".7z" and not raw.startswith(b"7z\xbc\xaf\x27\x1c"):
        raise ValueError("7z signature mismatch")
    # Use a private read-only snapshot of the verified bytes, not the original path.
    with tempfile.TemporaryDirectory(prefix="ta-archive-snapshot-") as tmp:
        snapshot = Path(tmp)/("verified"+ext)
        with snapshot.open("xb") as writer:
            writer.write(raw)
        snapshot.chmod(0o400)
        yield from _snapshot_members(snapshot, raw, deadline)
        read_verified_bytes(snapshot, digest(raw))


def _snapshot_members(path, raw, deadline):
    tool="/usr/bin/bsdtar"
    expected = digest(raw)

    def stream(args, limit, timeout):
        try:
            read_verified_bytes(path, expected)
            if path.suffix == ".rar":
                result = archive_stream(args, limit, timeout, source_bytes=raw)
            else:
                result = archive_stream(args, limit, timeout)
        finally:
            try:
                read_verified_bytes(path, expected)
            except (ValueError, OSError) as exc:
                raise BudgetExceeded("verified snapshot changed") from exc
        return result

    names=stream([tool,"-tf",str(path)],256000,remaining(deadline)).decode("utf-8").splitlines()
    verbose=stream([tool,"-tvvf",str(path)],512000,remaining(deadline)).decode("utf-8").splitlines()
    expected_format = "7-Zip" if path.suffix == ".7z" else (
        "RAR5" if raw.startswith(b"Rar!\x1a\x07\x01\x00") else "RAR")
    if not verbose or not re.fullmatch(r"Archive Format: " + re.escape(expected_format)
                                       + r",\s+Compression: none", verbose[-1]):
        raise ValueError("archive listing format identity mismatch")
    verbose.pop()
    if not names or len(names)!=len(verbose) or len(names)>3000:
        raise ValueError("archive listing mismatch")
    entries=[];seen=set();total=0
    for name,line in zip(names,verbose,strict=True):
        key=unicodedata.normalize("NFC",name.rstrip("/")).casefold()
        if not safe_archive_name(name) or key in seen:raise ValueError("unsafe or duplicate archive member")
        seen.add(key)
        fields=line.split(maxsplit=5)
        if not line.startswith(("-", "d")) or len(fields)<6 or not fields[4].isdigit():
            raise ValueError("special member or unknown size")
        metadata = fields[5].split(maxsplit=3)
        if (len(metadata)!=4 or metadata[3]!=name
                or " -> " in name or " link to " in name):
            raise ValueError("archive listing identity mismatch")
        if line.startswith("d"):
            if not name.endswith("/") or int(fields[4])!=0:
                raise ValueError("archive directory listing mismatch")
            continue
        if name.endswith("/"):
            raise ValueError("special member type mismatch")
        size=int(fields[4]);total+=size
        if total>MAX_ARCHIVE or total>len(raw)*200:raise ValueError("archive expansion bound")
        entries.append((name,size))
    for name,size in entries:
        budget = remaining(deadline)
        suffix=Path(name).suffix.lower()
        if suffix not in DOCUMENTS or size>25*1024**2:
            yield name,None,"unsupported or oversized member";continue
        try:
            data=stream([tool,"-xOf",str(path),"--",name],size,budget)
            remaining(deadline)
            if len(data)!=size:raise ValueError("archive member size mismatch")
            yield name,data,None
        except BudgetExceeded:
            raise
        except (ValueError,OSError,subprocess.SubprocessError) as exc:
            yield name,None,str(exc)[:130]


def document_parts(raw,ext,*,deadline=None):
    if deadline is None:
        deadline = time.monotonic()+MAX_ARCHIVE_SECONDS
    remaining(deadline)
    if ext in OFFICE:
        yield from office_parts(raw,ext);return
    if ext==".pdf" and not (raw.startswith(b"%PDF-") and b"%%EOF" in raw[-4096:]):
        raise ValueError("invalid PDF")
    if ext in {".doc",".xls"} and not raw.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
        # Office files sometimes have the wrong extension; only exact OOXML structure is accepted.
        if raw.startswith(b"PK\x03\x04"):
            yield from office_parts(raw,{".doc":".docx",".xls":".xlsx"}[ext]);return
        raise ValueError("legacy Office signature mismatch")
    # CFB requires a complete 512-byte header. A magic prefix alone is
    # not a legacy Word document. Force textutil to use its DOC decoder,
    # never its generic text auto-detection fallback.
    if ext==".doc" and len(raw)<512:
        raise ValueError("truncated legacy DOC header")
    with tempfile.TemporaryDirectory(prefix="ta-technical-") as tmp:
        p=Path(tmp)/("document"+ext)
        with p.open("xb") as writer:
            writer.write(raw)
        p.chmod(0o400)
        if ext==".pdf":
            text=archive_stream(["/opt/homebrew/bin/pdftotext","-layout",str(p),"-"],MAX_TEXT*4,remaining(deadline)).decode("utf8")
            part="pdf_text_layout"
        elif ext==".doc":
            text=archive_stream(["/usr/bin/textutil","-format","doc","-convert","txt","-stdout",str(p)],MAX_TEXT*4,remaining(deadline)).decode("utf8")
            part="legacy_doc_text"
        elif ext==".xls":
            py=Path.home()/"ArvectumSafe/venvs/ta-technical-xls-20261127/bin/python"
            if not py.is_file():raise ValueError("isolated XLS interpreter unavailable")
            code="""import sys,xlrd
assert xlrd.__version__=='2.0.2'
b=xlrd.open_workbook(sys.argv[1],on_demand=True)
for s in b.sheets():
 print(s.name)
 for i in range(s.nrows): print('\\t'.join(str(v) for v in s.row_values(i)))
b.release_resources()"""
            text=archive_stream([str(py),"-I","-c",code,str(p)],MAX_TEXT*4,remaining(deadline)).decode("utf8")
            part="legacy_xls_cells"
        else:raise ValueError("unsupported document format")
        read_verified_bytes(p, digest(raw))
        remaining(deadline)
        if not text.strip():raise ValueError("no text layer or empty document")
        yield part,bounded(text)


def extract(path,expected_sha):
    deadline = time.monotonic()+MAX_ARCHIVE_SECONDS
    raw = read_verified_bytes(path, expected_sha)
    ext=path.suffix.lower()
    parts=[];review=[]
    total_chars = 0
    def add(member,member_sha,part,text):
        nonlocal total_chars
        remaining(deadline)
        total_chars += len(text)
        if total_chars > MAX_TEXT or len(parts)>=MAX_PARTS:
            raise BudgetExceeded("aggregate text limit")
        parts.append({"member":member,"member_sha256":member_sha,"part":part,"text_sha256":digest(text.encode()),
                      "chars":len(text),"matches":matches(text)})
    if ext in DOCUMENTS and ext!=".pdf":
        for part,text in document_parts(raw,ext,deadline=deadline):
            add(None,expected_sha,part,text)
    elif ext==".zip":
        with safe_zip(raw) as z:
            for info in z.infolist():
                remaining(deadline)
                suffix=Path(info.filename).suffix.lower()
                if info.is_dir():
                    continue
                if suffix not in DOCUMENTS or info.file_size>25*1024**2:
                    review.append({"member":info.filename,"reason":"unsupported or oversized member"})
                    continue
                try:
                    with z.open(info) as reader:
                        data=reader.read(info.file_size+1)
                    if len(data)!=info.file_size:
                        raise ValueError("archive member size mismatch")
                    for part,text in document_parts(data,suffix,deadline=deadline):
                        add(info.filename,digest(data),part,text)
                except BudgetExceeded:
                    raise
                except NotImplementedError:
                    # A single unsupported compression method must not poison the
                    # entire batch or masquerade as an extracted document.
                    review.append({"member":info.filename,"reason":"unsupported ZIP compression or member feature",
                                   "compression_method":info.compress_type})
                except (ValueError,KeyError,OSError,subprocess.SubprocessError,ET.ParseError,zipfile.BadZipFile) as exc:
                    review.append({"member":info.filename,"reason":str(exc)[:130]})
    elif ext in {".rar",".7z"}:
        for name,data,error in external_archive_members(path,raw,ext,deadline=deadline):
            if error:
                review.append({"member":name,"reason":error});continue
            try:
                for part,text in document_parts(data,Path(name).suffix.lower(),deadline=deadline):
                    add(name,digest(data),part,text)
            except BudgetExceeded:
                raise
            except (ValueError,KeyError,OSError,subprocess.SubprocessError,ET.ParseError,zipfile.BadZipFile,NotImplementedError) as exc:
                review.append({"member":name,"reason":str(exc)[:130]})
    elif ext==".pdf":
        if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-4096:]:
            raise ValueError("invalid PDF")
        try:
            for part,text in document_parts(raw,ext,deadline=deadline):
                add(None,expected_sha,part,text)
        except ValueError as exc:
            if str(exc)!="no text layer or empty document":
                raise
            review.append({"member":None,"reason":"no text layer"})
    else:
        review.append({"member":None,"reason":"unsupported container or legacy format"})
    remaining(deadline)
    return {"schema":"technical_document_evidence_v1","source_sha256":expected_sha,
            "verification":"LEXICAL_HITS_NOT_CONFIRMED_SCOPE_OR_AWARD",
            "parts":parts,"review":review,"status":"partial_review" if review else ("extracted" if parts else "empty")}
