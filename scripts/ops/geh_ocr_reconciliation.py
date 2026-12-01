"""Read-only proposal for retirement of one unpublished OCR attempt. No retry authority."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from pathlib import Path

from scripts.ops import geh_technical_recurrence as host


def prepare_unpublished(root: Path, *, stage_id: str, marker_sha: str, source_sha: str,
                        page: int, capture_sha: str, prior_sha: str, research_sha: str) -> dict:
    """Validate exact old identity and absent publication, not historical engine exit."""
    if (not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',stage_id)
            or any(not re.fullmatch(r'[a-f0-9]{64}',x) for x in (marker_sha,source_sha,capture_sha,prior_sha))
            or not re.fullmatch(r'[a-f0-9]{40}',research_sha) or type(page) is not int or not 1<=page<=20):
        raise ValueError('exact old attempt identity required')
    stage=root/stage_id
    for directory in (root,stage):
        st=directory.lstat()
        if (not stat.S_ISDIR(st.st_mode) or directory.resolve()!=directory
                or st.st_uid!=os.getuid() or st.st_mode&0o077):
            raise ValueError('unsafe private stage directory')
    if {p.name for p in stage.iterdir()}!={'inflight.json'}:
        raise ValueError('unpublished attempt requires exact marker-only inventory')
    path=stage/'inflight.json';host._trusted_file(path,limit=65536)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        st=os.fstat(stream.fileno())
        if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_nlink!=1
                or st.st_mode&0o077 or not 0<st.st_size<=65536):
            raise ValueError('unsafe private marker')
        raw=stream.read(65537)
    if len(raw)>65536 or hashlib.sha256(raw).hexdigest()!=marker_sha:
        raise ValueError('old marker digest mismatch')
    d=json.loads(raw)
    expected={'source_sha256':source_sha,'page':page,'capture_receipt_sha256':capture_sha,
              'prior_evidence_sha256':prior_sha,'research_sha':research_sha,'production_authorized':False}
    if d!=expected or type(d.get('page')) is not int or d.get('production_authorized') is not False:
        raise ValueError('old marker identity mismatch')
    return {'schema':'geh_ocr_unpublished_reconciliation_proposal_v1','stage_id':stage_id,
            'marker_sha256':marker_sha,**expected,'status':'retirement_decision_required',
            'historical_exit_verified':False,'retry_authorized':False,'index_authorized':False,'marker_preserved':True}
