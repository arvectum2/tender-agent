"""Narrow regression of independent F01/F02; synthetic files only."""
import pytest
from scripts.runtime import verify_macmini_backend as v
from src.modules.procurement_portfolio import workspace_successor as s
from test_workspace_successor import fixture
from pathlib import Path

@pytest.mark.parametrize("field,value",[
    ("admitted_count",12.0),("excluded_count",9.0),
    ("admitted_count",True),("excluded_count",False),
    ("admitted_count","12"),("excluded_count","9"),
])
def test_receipt_exact_json_integer(fixture,field,value):
    f=fixture
    receipt=dict(f["receipt"],**{field:value})
    rp,rh=f["write"]("r1-receipt.json",receipt)
    selected=dict(f["selected"],receipt_path=rp,receipt_sha256=rh)
    ex={s.PREFIX+k:selected[v] for k,v in s.SELECTION_NAMES.items()}
    from src.modules.procurement_portfolio.workspace_reference_endpoint import PATH
    with f["client"](ex=ex) as c:
        assert c.get(PATH,headers=f["headers"]).status_code==403
    assert not f["calls"]

P=s.PREFIX
K=P+"CONSUMER_POLICY_SHA256"
V="f"*64
CANON=f'export {K}="{V}"'
@pytest.mark.parametrize("extra",[
    CANON, f'export {K}="{ "0"*64 }"', f'export {K}={V}',
    f"export {K}='{V}'",f'{K}="{V}"',f'  {CANON}',
    f'{CANON}; true',f'export {K}="{V}" # comment',
    f'unset {K}',f'printf -v {K} %s x',f'export {K}="$OTHER"',
    f'export {K}="`echo x`"',f'export {K}="a\\b"',
    f'export {K}="x',f'export {K}',f'export {K}+=x',
    'export '+P+'SOURCE_RELEASE="${SHA}"',
    "echo foo"+chr(92),
])
def test_reject_noncanonical_or_duplicate(extra):
    with pytest.raises(ValueError):
        v.procurement_exports(CANON+"\n"+extra+"\n")

def test_canonical_and_comments():
    assert v.procurement_exports("# "+K+"\n"+CANON+"\n"+f'export {P}SOURCE_RELEASE="$SHA"\n')=={
        K:V,P+"SOURCE_RELEASE":"$SHA"}

def test_expansion_rejected_without_duplicate():
    with pytest.raises(ValueError):
        v.procurement_exports(f'export {K}="$(echo x)"')
