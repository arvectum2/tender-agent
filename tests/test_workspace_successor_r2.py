"""LF-only launcher physical grammar; no shell execution."""
import pytest
from scripts.runtime import verify_macmini_backend as v

KEY = "ARVECTUM_WORKSPACE_PROCUREMENT_SOURCE_RELEASE"
LINE = f'export {KEY}="$SHA"'

@pytest.mark.parametrize("sep", ["\r","\v","\f","\x1c","\x1d","\x1e","\x85","\u2028","\u2029"])
def test_physical_separator_rejected(sep):
    for text in (LINE+sep+"\n", "# comment"+sep+"\n"+LINE, LINE+sep):
        with pytest.raises(ValueError):
            v.procurement_exports(text)

@pytest.mark.parametrize("text", [LINE, LINE+"\n", "# comment\n"+LINE+"\n"])
def test_lf_policy(text):
    assert v.procurement_exports(text)=={KEY:"$SHA"}

def test_invalid_utf8_denied(tmp_path, monkeypatch):
    p=tmp_path/"launcher"
    p.write_bytes(b"\xff\n")
    monkeypatch.setattr(v,"RELEASE_LAUNCHER",str(p))
    monkeypatch.setattr(v,"anonymous_reference_status",lambda:503)
    assert not v.workspace_state_matches({"workspace_admitted":False},"a"*40)
