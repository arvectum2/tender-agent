import json
import subprocess
import sys
from types import SimpleNamespace

import pytest

from src.tender_research.providers import public_223_archive_fetch as fetch

URL = 'https://zakupki.gov.ru/223/purchase/public/download/download.html?id=123'
RAW = fetch.SIGNATURE + b'synthetic'


def test_worker_request_uses_stdin_and_exact_timeout(monkeypatch):
    def run(args, **kw):
        assert URL not in ' '.join(args)
        assert json.loads(kw['input']) == {'url':URL,'max_bytes':1024}
        assert kw['timeout'] == fetch.FETCH_TIMEOUT_SECONDS
        assert kw['stderr'] == subprocess.DEVNULL
        return SimpleNamespace(returncode=0, stdout=RAW)
    monkeypatch.setattr(fetch.subprocess,'run',run)
    assert fetch.fetch_review_archive(URL,1024) == RAW


@pytest.mark.parametrize('code,raw', [(2,RAW),(0,b''),(0,b'<html>'),(0,RAW+b'x'*1024)])
def test_failed_or_invalid_worker_output_not_accepted(monkeypatch,code,raw):
    monkeypatch.setattr(fetch.subprocess,'run',lambda *a,**kw: SimpleNamespace(returncode=code,stdout=raw))
    with pytest.raises(ValueError,match='fetch failed'):
        fetch.fetch_review_archive(URL,1024)


def test_actual_subprocess_deadline_stops_synthetic_hanging_worker(monkeypatch):
    real_run = subprocess.run
    def run(args, **kw):
        return real_run([sys.executable,'-c','import time; time.sleep(20)'], **kw)
    monkeypatch.setattr(fetch.subprocess,'run',run)
    monkeypatch.setattr(fetch,'FETCH_TIMEOUT_SECONDS',0.25)
    with pytest.raises(ValueError,match='deadline exhausted'):
        fetch.fetch_review_archive(URL,1024)


@pytest.mark.parametrize('url,budget', [('http://zakupki.gov.ru/file',1024),(URL,True),(URL,0)])
def test_invalid_request_rejected_before_worker(monkeypatch,url,budget):
    monkeypatch.setattr(fetch.subprocess,'run',lambda *a,**kw: pytest.fail('must not spawn'))
    with pytest.raises(ValueError):
        fetch.fetch_review_archive(url,budget)
