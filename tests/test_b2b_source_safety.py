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

@pytest.mark.parametrize("wrapper", ["template", "noscript", "title"])
def test_identity_must_be_direct_head_metadata(wrapper):
    from scripts.acceptance.b2b_source_safety import verify_workspace_identity
    url="https://workspace.ru/tenders/test-19043/"
    link=f'<link rel="canonical" href="{url}">'
    with pytest.raises(ValueError, match="identity"):
        verify_workspace_identity(f"<html><head><{wrapper}>{link}</{wrapper}></head><body></body></html>",url)
    verify_workspace_identity(f"<html><head><title>Card</title>{link}</head><body></body></html>",url)

@pytest.mark.parametrize("name",[
    "audit_b2b_llc_platform_rules_20261018",
    "audit_b2b_urgent_zero_spend_20261018",
    "audit_fl_original_ai_crosspost_20261018",
    "audit_free_first_real_customer_20261018",
    "audit_moscow_supplier_entry_20261018",
    "audit_workspace_19030_attachment_gate",
    "audit_workspace_19032_wordpress",
    "audit_workspace_19042_19043_qualification",
])
def test_retained_original_collectors_refuse_redirect_before_request(monkeypatch,name):
    import importlib
    m=importlib.import_module("scripts.acceptance."+name)
    original=m.build_opener
    class StopProbe(Exception):
        pass
    def probe(*args,**kwargs):
        opener=original(*args,**kwargs)
        handlers=[h for h in opener.handlers if isinstance(h,HTTPRedirectHandler)]
        assert len(handlers)==1 and type(handlers[0]) is NoRedirect
        for code in (301,302,303,307,308):
            with pytest.raises(ValueError,match="redirect"):
                handlers[0].redirect_request(None,None,code,"redirect",{},"https://example.invalid/")
        raise StopProbe
    monkeypatch.setattr(m,"build_opener",probe)
    with pytest.raises(StopProbe):
        if name=="audit_b2b_llc_platform_rules_20261018":
            m._source_get(next(iter(m.ORIGINALS.values())))
        elif name=="audit_b2b_urgent_zero_spend_20261018":
            m._source_get(m.PRICING_URL)
        elif name=="audit_fl_original_ai_crosspost_20261018":
            m.get_original(m.INDEX,1024)
        elif name=="audit_free_first_real_customer_20261018":
            provider,url=next(iter(m.INDEXES.items()))
            m._first_party_get(url,provider)
        elif name=="audit_moscow_supplier_entry_20261018":
            source,url=next(iter(m.OFFICIAL_PAGES.items()))
            m._read_exact(source,url)
        else:
            m.collect()

@pytest.mark.parametrize("ambiguous", [
    '<link rel="canonical" rel="stylesheet" href="https://example.invalid/">',
    '<meta property="og:url" property="og:title" content="https://example.invalid/">',
    '<link rel="canonical" href="https://example.invalid/" href="https://workspace.ru/tenders/test-19043/">',
])
def test_identity_duplicate_attributes_cannot_hide_conflict(ambiguous):
    from scripts.acceptance.b2b_source_safety import verify_workspace_identity
    url="https://workspace.ru/tenders/test-19043/"
    with pytest.raises(ValueError,match="identity"):
        verify_workspace_identity(f'<head>{ambiguous}<link rel="canonical" href="{url}"></head>',url)

@pytest.mark.parametrize("wrapper", ["template","body","noscript","div"])
def test_head_itself_requires_document_context(wrapper):
    from scripts.acceptance.b2b_source_safety import verify_workspace_identity
    url="https://workspace.ru/tenders/test-19043/"
    head=f'<head><link rel="canonical" href="{url}"></head>'
    with pytest.raises(ValueError,match="identity|head"):
        verify_workspace_identity(f"<html><{wrapper}>{head}</{wrapper}></html>",url)
    verify_workspace_identity(f"<!doctype html><html>{head}<body></body></html>",url)
    verify_workspace_identity(head,url)


@pytest.mark.parametrize("name", [
    "audit_workspace_19030_attachment_gate",
    "audit_workspace_19032_wordpress",
    "audit_workspace_19042_19043_qualification",
])
def test_standalone_audit_bootstrap_without_pythonpath(tmp_path,name):
    import subprocess
    from pathlib import Path

    path=Path(__file__).resolve().parents[1]/"scripts"/"acceptance"/(name+".py")
    probe="import runpy,sys; m=runpy.run_path(sys.argv[1],run_name='isolated_probe'); assert m['NoRedirect'].__name__=='NoRedirect'; print('BOOTSTRAP_OK')"
    result=subprocess.run([sys.executable,"-I","-B","-c",probe,str(path)],cwd=tmp_path,
                          capture_output=True,text=True,timeout=20,check=False)
    assert result.returncode==0,result.stderr
    assert result.stdout.strip()=="BOOTSTRAP_OK"

@pytest.mark.parametrize("prefix", [
    "<div></div>", "not metadata", '<img src="synthetic">',
    "<html></html>", "<template></template>", "<html><div></div>",
    "<html/>", "</head>", "<html>text", "<html><html></html>",
])
def test_head_admission_phase_never_reopens(prefix):
    from scripts.acceptance.b2b_source_safety import verify_workspace_identity
    url="https://workspace.ru/tenders/example-99999/"
    head=f'<head><link rel="canonical" href="{url}"></head>'
    with pytest.raises(ValueError, match="identity|head"):
        verify_workspace_identity(prefix+head,url)


@pytest.mark.parametrize("prefix", ["", "  ", "<html>", "<!doctype html><!--note--><html>"])
def test_head_admission_valid_prefix(prefix):
    from scripts.acceptance.b2b_source_safety import verify_workspace_identity
    url="https://workspace.ru/tenders/example-99999/"
    verify_workspace_identity(prefix+f'<head><link rel="canonical" href="{url}"></head>',url)

@pytest.mark.parametrize("prefix", [
    "</html>", "not metadata", "<div></div>",
    "<img>", "</body>", "</div>", "<html>", "<p>text</p>",
])
def test_head_identity_cannot_resume_after_content(prefix):
    from scripts.acceptance.b2b_source_safety import verify_workspace_identity
    url="https://workspace.ru/tenders/example-99999/"
    link=f'<link rel="canonical" href="{url}">'
    with pytest.raises(ValueError,match="identity|head"):
        verify_workspace_identity(f"<html><head>{prefix}{link}</head>",url)


@pytest.mark.parametrize("prefix", [
    " \n", "<!--comment-->", "<title>Card</title>",
    "<script>let x = 1;</script>", "<style>p {color:red}</style>",
    "<template><div>Text</div></template>",
    "<noscript><div>Text</div></noscript>",
    '<meta charset="utf-8">', '<link rel="stylesheet" href="/style.css">',
])
def test_supported_head_metadata_preserved(prefix):
    from scripts.acceptance.b2b_source_safety import verify_workspace_identity
    url="https://workspace.ru/tenders/example-99999/"
    verify_workspace_identity(f'<html><head>{prefix}<link rel="canonical" href="{url}"></head></html>',url)
