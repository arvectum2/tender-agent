"""Synthetic transport and resource-boundary tests, without live websites."""
import sys
from urllib.request import HTTPRedirectHandler

import pytest

from scripts.acceptance import discover_workspace_original_it_20261018 as discover
from scripts.acceptance import refresh_workspace_llc_originals as refresh
from scripts.acceptance.b2b_source_safety import (
    NoRedirect,
    bounded_browser_stdout,
    read_bounded_json,
)


@pytest.mark.parametrize("module", [discover,refresh])
def test_no_default_redirect_handler_before_any_request(monkeypatch,module):
    original = module.build_opener
    class StopProbe(Exception):
        pass
    def probe(*args,**kwargs):
        op = original(*args,**kwargs)
        handlers = [h for h in op.handlers if isinstance(h,HTTPRedirectHandler)]
        assert len(handlers)==1 and type(handlers[0]) is NoRedirect
        with pytest.raises(ValueError,match="redirect"):
            handlers[0].redirect_request(None,None,302,"Found",{},"https://example.invalid/")
        raise StopProbe
    monkeypatch.setattr(module,"build_opener",probe)
    with pytest.raises(StopProbe):
        if module is refresh:
            module.collect()
        else:
            module._get("https://workspace.ru/tenders/test-19043/",max_bytes=1024)


def test_unapproved_discover_path_refused_before_opener(monkeypatch):
    monkeypatch.setattr(discover,"build_opener",lambda *a: pytest.fail("unexpected opener"))
    with pytest.raises(ValueError,match="unapproved"):
        discover._get("https://workspace.ru/private/",max_bytes=1024)


def test_bounded_json_regular_and_oversize(tmp_path):
    path = tmp_path/"source.json"
    path.write_bytes(b'{"x":1}')
    assert read_bounded_json(path,limit=8)=={"x":1}
    with pytest.raises(ValueError,match="bounded"):
        read_bounded_json(path,limit=3)


def test_bounded_browser_stream_success_and_oversize():
    assert bounded_browser_stdout([sys.executable,"-c","print('ok')"],timeout=5,limit=8)=="ok\n"
    with pytest.raises(ValueError,match="limit"):
        bounded_browser_stdout([sys.executable,"-c","print('x'*65536)"],timeout=5,limit=32)


def test_bounded_browser_stream_deadline():
    with pytest.raises(ValueError,match="deadline"):
        bounded_browser_stdout([sys.executable,"-c","import time; time.sleep(10)"],timeout=0.2,limit=32)
