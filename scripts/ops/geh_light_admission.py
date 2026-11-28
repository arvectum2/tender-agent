"""Candidate light-work policy; no automatic caller, no change to live governor.

Only pure bounded reads and small archive review during recovery hysteresis
are candidates. Real memory pressure never admits extraction or OCR.
"""
from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.ops import geh_technical_recurrence as host


def evaluate(health: dict, *, operation: str, objects: int, input_bytes: int, now: datetime) -> dict:
    def deny(reason):
        return {'admitted':False,'reason':reason,'production_authorized':False}
    if (not isinstance(health,dict) or type(health.get('schema')) is not int or health['schema']!=1
            or health.get('status')!='pass' or operation not in {'metadata','small_archive'}
            or type(objects) is not int or type(input_bytes) is not int or not 1<=objects<=3 or input_bytes<=0):
        return deny('invalid_contract')
    try:
        stamp=datetime.fromisoformat(health['checked_at_utc'])
        if stamp.tzinfo is None or now.tzinfo is None or not timedelta(0)<=now-stamp<=timedelta(seconds=100):
            return deny('stale_telemetry')
    except (KeyError,TypeError,ValueError):
        return deny('invalid_timestamp')
    mode=health.get('mode');limit=health.get('batch_limit');reasons=health.get('reasons');s=health.get('sample')
    if (mode not in ('normal','reduced') or type(limit) is not int or limit!={'normal':10,'reduced':3}[mode]
            or not isinstance(reasons,list) or not all(isinstance(x,str) for x in reasons)
            or not isinstance(s,dict)):
        return deny('invalid_or_paused_policy')
    if set(s)!={'cpu_busy','memory_free','pressure','thermal','gpu_busy','disk_free_gib'}:
        return deny('invalid_sample')
    for k,maximum in (('cpu_busy',100),('memory_free',100),('gpu_busy',100),('disk_free_gib',1e9)):
        v=s[k]
        if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=maximum:
            return deny('invalid_sample')
    if (type(s['pressure']) is not int or s['pressure'] not in (1,2) or type(s['thermal']) is not int
            or s['thermal']!=0 or s['disk_free_gib']<16 or s['cpu_busy']>50 or s['gpu_busy']>80
            or s['memory_free']<45):
        return deny('insufficient_headroom')
    if operation=='metadata':
        if input_bytes>1024**2 or objects!=1:
            return deny('metadata_budget')
        if (mode=='normal' and reasons==[] and s['pressure']==1) or (mode=='reduced' and
                ((reasons==['memory_pressure'] and s['pressure']==2) or
                 (reasons==['recovery_hysteresis'] and s['pressure']==1))):
            return {'admitted':True,'reason':'bounded_read_only_metadata','production_authorized':False}
        return deny('unexpected_reasons')
    # No actual memory pressure: only a short recovery hysteresis window.
    if objects!=1 or input_bytes>1024**2:
        return deny('archive_budget')
    if s['pressure']!=1 or not ((mode=='normal' and reasons==[]) or
                                    (mode=='reduced' and reasons==['recovery_hysteresis'])):
        return deny('archive_requires_clean_sample')
    return {'admitted':True,'reason':'candidate_single_small_archive','production_authorized':False}


def inspect(path: Path, *, operation: str, objects: int, input_bytes: int, now=None):
    """Evaluate trusted existing health only, never write or acquire a lease."""
    return evaluate(host._json(path,4096),operation=operation,objects=objects,input_bytes=input_bytes,now=now or datetime.now(UTC))
