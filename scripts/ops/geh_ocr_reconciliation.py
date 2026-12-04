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
                        page: int, capture_sha: str, prior_sha: str, research_sha: str,
                        _retired: bool = False, _claimed: bool = False) -> dict:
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
    inventory={'inflight.json'}
    if _retired:
        inventory.add('retirement.json')
    if _claimed and _retired:
        inventory.add('retry-claim.json')
    if {p.name for p in stage.iterdir()}!=inventory:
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


def canonical_sha(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()


def retire_unpublished(root: Path, *, proposal_sha: str, decision: dict, **identity) -> dict:
    """Append one retirement receipt, retaining the old marker forever.

    The operator must independently authorize this exact decision before calling.
    Decision digests bind evidence; they are not credentials or authentication.
    This operation never authorizes a retry or an index write.
    """
    import tempfile
    from contextlib import ExitStack

    if (not isinstance(decision,dict) or set(decision)!={'schema','proposal_sha256','decision','approval_ref_sha256'}
            or decision.get('schema')!='geh_ocr_retirement_decision_v1'
            or decision.get('decision')!='retire_unpublished_preserve_marker'
            or decision.get('proposal_sha256')!=proposal_sha
            or not re.fullmatch(r'[a-f0-9]{64}',proposal_sha)
            or not isinstance(decision.get('approval_ref_sha256'),str)
            or not re.fullmatch(r'[a-f0-9]{64}',decision['approval_ref_sha256'])):
        raise ValueError('exact external retirement decision required')
    host.preflight(host.ROOT,host.RESOURCE,host.DAILY_ROOT,host.DEPLOY)
    with ExitStack() as stack:
        paths=(*host.cooperation_paths(host.ROOT,host.RESOURCE,host.DAILY_ROOT),host.worker_dir(host.ROOT)/'executor.lock')
        for path in paths:
            stack.enter_context(host.existing_lease(path))
        host.preflight(host.ROOT,host.RESOURCE,host.DAILY_ROOT,host.DEPLOY)
        proposal=prepare_unpublished(root,**identity)
        if canonical_sha(proposal)!=proposal_sha:
            raise ValueError('proposal digest mismatch')
        stage=root/proposal['stage_id'];target=stage/'retirement.json'
        receipt={'schema':'geh_ocr_retirement_receipt_v1','proposal':proposal,'proposal_sha256':proposal_sha,
                 'decision':decision,'decision_sha256':canonical_sha(decision),'status':'retired_unpublished',
                 'historical_exit_verified':False,'marker_preserved':True,'retry_authorized':False,
                 'index_authorized':False,'production_authorized':False}
        raw=json.dumps(receipt,sort_keys=True).encode()
        # Atomic publication without replacement; a crash leaving a temp file
        # blocks future attempts instead of treating an incomplete record as success.
        with tempfile.NamedTemporaryFile(dir=stage,prefix='.retire-',delete=False) as stream:
            tmp=Path(stream.name)
            try:
                stream.write(raw);stream.flush();os.fsync(stream.fileno())
            except BaseException:
                tmp.unlink(missing_ok=True);raise
        try:
            os.link(tmp,target,follow_symlinks=False)
        finally:
            tmp.unlink(missing_ok=True)
        directory=os.open(stage,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(directory)
        finally:os.close(directory)
        if host._json(target,65536)!=receipt or hashlib.sha256(host._read_pinned(stage/'inflight.json',65536)).hexdigest()!=proposal['marker_sha256']:
            raise ValueError('retirement readback mismatch; stop for reconciliation')
        return receipt


def _validate_retry_claim(root: Path, *, decision: dict, sha: str, page: int,
                          capture_sha: str, prior_sha: str, research_sha: str, stage_id: str, consumed: bool) -> dict:
    """Called under all cooperative leases; exact external approval still required."""
    if (not isinstance(stage_id,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',stage_id)
            or type(page) is not int or not 1<=page<=20
            or any(not isinstance(x,str) or not re.fullmatch(r'[a-f0-9]{64}',x) for x in (sha,capture_sha,prior_sha))):
        raise ValueError('invalid retry identity')
    fields={'schema','decision','old_stage_id','retirement_sha256','new_stage_id',
            'source_sha256','page','capture_receipt_sha256','prior_evidence_sha256',
            'research_sha','approval_ref_sha256'}
    if (not isinstance(decision,dict) or set(decision)!=fields
            or decision['schema']!='geh_ocr_retry_decision_v1' or decision['decision']!='one_review_attempt'
            or not isinstance(decision['old_stage_id'],str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}',decision['old_stage_id'])
            or decision['old_stage_id']==stage_id or decision['new_stage_id']!=stage_id
            or any(not isinstance(decision[k],str) or not re.fullmatch(r'[a-f0-9]{64}',decision[k])
                   for k in ('retirement_sha256','approval_ref_sha256'))
            or decision['source_sha256']!=sha or type(decision['page']) is not int or decision['page']!=page
            or decision['capture_receipt_sha256']!=capture_sha or decision['prior_evidence_sha256']!=prior_sha
            or decision['research_sha']!=research_sha):
        raise ValueError('exact separate retry decision required')
    old=root/decision['old_stage_id'];target=old/'retirement.json'
    host._trusted_file(target,limit=65536)
    if target.stat().st_mode&0o077:
        raise ValueError('unsafe retirement receipt')
    receipt,digest=host._json_digest(target,65536)
    if digest!=decision['retirement_sha256']:
        raise ValueError('retirement digest mismatch')
    proposal=receipt.get('proposal',{});prior_decision=receipt.get('decision',{})
    expected=prepare_unpublished(root,stage_id=old.name,marker_sha=proposal.get('marker_sha256',''),
          source_sha=sha,page=page,capture_sha=capture_sha,prior_sha=prior_sha,
          research_sha=proposal.get('research_sha',''),_retired=True,_claimed=consumed)
    expected_decision={'schema':'geh_ocr_retirement_decision_v1','proposal_sha256':canonical_sha(expected),
                       'decision':'retire_unpublished_preserve_marker','approval_ref_sha256':prior_decision.get('approval_ref_sha256')}
    if (prior_decision!=expected_decision or not isinstance(prior_decision.get('approval_ref_sha256'),str)
            or not re.fullmatch(r'[a-f0-9]{64}',prior_decision['approval_ref_sha256'])
            or prior_decision['approval_ref_sha256']==decision['approval_ref_sha256']):
        raise ValueError('separate retirement and retry approval references required')
    expected_receipt={'schema':'geh_ocr_retirement_receipt_v1','proposal':expected,'proposal_sha256':canonical_sha(expected),
                      'decision':expected_decision,'decision_sha256':canonical_sha(expected_decision),
                      'status':'retired_unpublished','historical_exit_verified':False,'marker_preserved':True,
                      'retry_authorized':False,'index_authorized':False,'production_authorized':False}
    if canonical_sha(receipt)!=canonical_sha(expected_receipt):
        raise ValueError('retirement receipt identity mismatch')
    return {'schema':'geh_ocr_retry_claim_v1','decision':decision,'decision_sha256':canonical_sha(decision),
            'status':'attempt_reserved','production_authorized':False,'index_authorized':False}

def verify_retry_decision(root: Path, *, decision: dict, sha: str, page: int,
                          capture_sha: str, prior_sha: str, research_sha: str, stage_id: str) -> dict:
    """Only an unconsumed retirement may authorize a separately approved retry."""
    return _validate_retry_claim(root,decision=decision,sha=sha,page=page,capture_sha=capture_sha,
                                 prior_sha=prior_sha,research_sha=research_sha,stage_id=stage_id,consumed=False)


def read_consumed_claim(root: Path, stage: Path, *, research_sha: str) -> dict:
    """Read-only history validation; never grants another attempt."""
    target=stage/'retry-claim.json'
    host._trusted_file(target,limit=65536)
    if target.stat().st_mode&0o077:
        raise ValueError('unsafe retry claim')
    claim=host._json(target,65536)
    d=claim.get('decision',{})
    if d.get('old_stage_id')!=stage.name:
        raise ValueError('retry history stage mismatch')
    expected=_validate_retry_claim(root,decision=d,sha=d.get('source_sha256'),page=d.get('page'),
        capture_sha=d.get('capture_receipt_sha256'),prior_sha=d.get('prior_evidence_sha256'),
        research_sha=research_sha,stage_id=d.get('new_stage_id'),consumed=True)
    if canonical_sha(claim)!=canonical_sha(expected):
        raise ValueError('consumed retry claim mismatch')
    return claim
