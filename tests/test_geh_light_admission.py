from datetime import UTC, datetime, timedelta

import pytest

from scripts.ops.geh_light_admission import evaluate

NOW=datetime(2026,11,28,19,43,tzinfo=UTC)


def health(mode='reduced',reason='memory_pressure',pressure=2,**sample):
    return {'schema':1,'status':'pass','mode':mode,'batch_limit':{'normal':10,'reduced':3,'paused':0}[mode],
            'checked_at_utc':NOW.isoformat(),'reasons':[reason] if reason else [],
            'sample':{'pressure':pressure,'thermal':0,'memory_free':50,'cpu_busy':20,'gpu_busy':1,'disk_free_gib':150,**sample}}


def run(h,operation='metadata',objects=1,size=1000):
    return evaluate(h,operation=operation,objects=objects,input_bytes=size,now=NOW)


def test_memory_pressure_read_only_not_extraction():
    h=health();assert run(h)['admitted'];assert not run(h,'small_archive')['admitted']
    assert not run(h,'ocr')['admitted'];assert not run(h,objects=2)['admitted']


def test_clean_hysteresis_candidate_single_archive():
    h=health(reason='recovery_hysteresis',pressure=1);assert run(h,'small_archive')['admitted']
    assert not run(h,'small_archive',objects=2)['admitted'];assert not run(h,'small_archive',size=1024**2+1)['admitted']
    assert run(h,'small_archive')['production_authorized'] is False


@pytest.mark.parametrize('h',[health(mode='paused'),health(reason='cpu_high'),health(thermal=1),health(memory_free=44),health(cpu_busy=51),health(gpu_busy=81),health(disk_free_gib=15),health(pressure=True),health(gpu_busy=None),health(cpu_busy=float('nan'))])
def test_fail_closed(h):
    assert not run(h)['admitted'];assert not run(h,'small_archive')['admitted']


@pytest.mark.parametrize('stamp',[NOW-timedelta(seconds=101),NOW+timedelta(seconds=1),NOW.replace(tzinfo=None)])
def test_invalid_timestamp(stamp):
    h=health();h['checked_at_utc']=stamp.isoformat();assert not run(h)['admitted']
