"""Versioned lexical projection and fresh replay for opt-in offline reports."""
import json

from scripts.research.technical_document_evidence import matches, read_verified_bytes

from . import admission, launcher
from . import receipt as rc

SCHEMA="technical_document_evidence_v2"
FORMATS=frozenset(("pdf","doc","xls","docx","xlsx","pptx","zip","rar","7z"))

def request(path,sha):
    raw=read_verified_bytes(path,sha)
    fmt=path.suffix.lower().removeprefix(".")
    if fmt not in FORMATS:
        raise ValueError("unsupported format")
    meta={"schema":"arvectum_decoder_request_v1","format":fmt,"source_sha256":sha,"source_bytes":len(raw)}
    return raw,json.dumps(meta,separators=(",",":")).encode()

def projection(result,meta,raw):
    # Recheck schema, text hashes, approved decoder versions and identities
    # on the exact in-memory result; no host archive extraction.
    result=launcher.v.validate_result(meta,raw,rc.canonical(result),launcher.VERSIONS)
    return {
        "schema":SCHEMA,
        "source_sha256":result["source_sha256"],
        "verification":"LEXICAL_HITS_NOT_CONFIRMED_SCOPE_OR_AWARD",
        "decoder_image":launcher.IMAGE,
        "request_format":json.loads(meta)["format"],
        "status":result["status"],
        "parts":[{"member":p["member"],"member_sha256":p["member_sha256"],
                  "part":p["locator"],"text_sha256":p["text_sha256"],
                  "chars":p["chars"],"matches":matches(p["text"])}
                 for p in result["parts"]],
        "review":result["review"],
    }

def checked_projection(result,receipt,meta,raw):
    checked=projection(result,meta,raw)
    # Launcher sends canonical compact request in the same schema key order.
    header=json.dumps(launcher.v.validate_request(meta,raw),separators=(",",":")).encode()
    rc.check(receipt,meta,header,raw,result,launcher.IMAGE,launcher.LIMITS)
    return checked

def extract(path,sha):
    raw,meta=request(path,sha)
    result,receipt=admission.launch(meta,raw)
    p=checked_projection(result,receipt,meta,raw)
    if read_verified_bytes(path,sha)!=raw:
        raise ValueError("source changed")
    return {"schema":SCHEMA,"evidence":p,"receipt":receipt}

def compare_saved(saved,result,fresh_receipt,meta,raw):
    if type(saved) is not dict or set(saved)!={"schema","evidence","receipt"} or saved["schema"]!=SCHEMA:
        raise ValueError("versioned artifact required")
    p=checked_projection(result,fresh_receipt,meta,raw)
    # Historical receipt is bound to freshly reconstructed exact worker
    # result, not to a stored claim. Run IDs/elapsed may legitimately differ.
    historical=checked_projection(result,saved["receipt"],meta,raw)
    if rc.canonical(saved["evidence"])!=rc.canonical(p) or rc.canonical(historical)!=rc.canonical(p):
        raise ValueError("versioned evidence replay mismatch")
    return p

def replay(path,sha,saved):
    if type(saved) is not dict or saved.get("schema")!=SCHEMA:
        raise ValueError("versioned artifact required; no native fallback")
    raw,meta=request(path,sha)
    result,fresh_receipt=admission.launch(meta,raw)
    checked=compare_saved(saved,result,fresh_receipt,meta,raw)
    if read_verified_bytes(path,sha)!=raw:
        raise ValueError("source changed")
    return checked


def read_saved(path):
    import os
    import stat

    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        if not stat.S_ISREG(st.st_mode) or not 0 < st.st_size <= launcher.v.MAX_WIRE:
            raise ValueError("versioned evidence size")
        raw = stream.read(launcher.v.MAX_WIRE + 1)
    return launcher.v.strict_json(raw, launcher.v.MAX_WIRE)


def save_new(path, saved):
    """Publish a new immutable artifact, never overwrite existing evidence."""
    import os
    import tempfile

    wire = rc.canonical(saved)
    if not 0 < len(wire) <= launcher.v.MAX_WIRE:
        raise ValueError("versioned evidence size")
    fd, tmp = tempfile.mkstemp(prefix=".evidence-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(wire)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(tmp, path, follow_symlinks=False)
        launcher.journal.fsync_dir(path.parent)
    finally:
        os.unlink(tmp)
