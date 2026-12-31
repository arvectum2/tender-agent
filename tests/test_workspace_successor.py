from datetime import UTC, datetime
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.modules.procurement_portfolio import workspace_successor as s
from src.modules.procurement_portfolio.workspace_reference_endpoint import PATH, install_workspace_reference
from scripts.runtime import verify_macmini_backend as verifier


@pytest.fixture
def fixture(tmp_path):
    token = "a" * 64
    now = datetime(2027, 1, 1, tzinfo=UTC)
    old = dict(schema=s.LEGACY_SCHEMA, draft_blob=s.LEGACY_DRAFT, binding_id="fixture",
               source_release="b"*40, database_binding="c"*64,
               deal_ids=[f"DL-synthetic-{i}" for i in range(12)],
               starts_at="2026-12-01T00:00:00+00:00", expires_at="2026-12-16T00:00:00+00:00",
               token_sha256=s.digest(token.encode()))
    new = dict(old, schema=s.SCHEMA, draft_blob="d"*40, source_release="e"*40,
               starts_at="2026-12-10T00:00:00+00:00", expires_at=None,
               admission_mode="standing_revocable")
    def write(name, doc):
        path = tmp_path / name
        path.write_text(json.dumps(doc))
        path.chmod(0o600)
        return str(path), s.digest(path.read_bytes())
    oldpath, oldpin = write("old.json", old)
    path, pin = write("new.json", new)
    receipt = dict(schema=s.RECEIPT, decision="SYNTHETIC-ONLY-001",
                   producer_release=new["source_release"], producer_contract_blob=new["draft_blob"],
                   producer_policy_sha256=pin, consumer_policy_sha256="f"*64,
                   legacy_manifest_sha256=oldpin, admitted_count=12, excluded_count=9,
                   admission_mode="standing_revocable", expires_at=None)
    rp, rh = write("receipt.json", receipt)
    selected = dict(contract_blob=new["draft_blob"], receipt_sha256=rh,
                    legacy_manifest_sha256=oldpin, consumer_policy_sha256="f"*64,
                    decision=receipt["decision"], receipt_path=rp, legacy_path=oldpath)
    exports = {s.PREFIX+k:selected[v] for k,v in s.SELECTION_NAMES.items()}
    calls = []
    def client(reader=None, ex=exports, p=path, digest=pin, release=new["source_release"]):
        app = FastAPI()
        def read(engine, scope, authorize, clock):
            calls.append(scope)
            return {"schema":"arvectum.tender.internal-procurement-reference/1"}
        install_workspace_reference(app, engine=None, path=p, pin=digest, release=release,
                                    reader=reader or read, clock=lambda:now, successor_exports=ex)
        return TestClient(app, base_url="http://127.0.0.1:8001", client=("127.0.0.1",1234))
    headers = {"Authorization":"Bearer "+token,s.HEADER:s.wire(new["source_release"],pin,selected)}
    return locals()


def test_standing_after_deadline_and_wire(fixture):
    f=fixture
    with f["client"]() as c:
        r=c.get(PATH,headers=f["headers"])
    assert r.status_code==200
    assert r.headers[s.HEADER]==f["headers"][s.HEADER]
    assert r.json()["schema"].endswith("/1")
    scope,=f["calls"]
    assert scope.expires_at is None and scope.admission_mode=="standing_revocable"
    assert scope.deal_ids==frozenset(f["old"]["deal_ids"])


@pytest.mark.parametrize("mutation",["missing_header","wrong_header","wrong_token","missing_receipt",
                                    "changed_receipt","changed_manifest","changed_old","partial_selection",
                                    "legacy_selection","wrong_release"])
def test_denial_before_read(fixture,mutation):
    from pathlib import Path
    f=fixture
    h=dict(f["headers"]); ex=dict(f["exports"]); release=f["new"]["source_release"]
    if mutation=="missing_header": h.pop(s.HEADER)
    elif mutation=="wrong_header": h[s.HEADER]+="x"
    elif mutation=="wrong_token": h["Authorization"]="Bearer "+"b"*64
    elif mutation=="missing_receipt": Path(f["rp"]).unlink()
    elif mutation=="changed_receipt": Path(f["rp"]).write_text("{}")
    elif mutation=="changed_manifest": Path(f["path"]).write_text("{}")
    elif mutation=="changed_old": Path(f["oldpath"]).write_text("{}")
    elif mutation=="partial_selection": ex.pop(s.PREFIX+"DECISION")
    elif mutation=="legacy_selection": ex={}
    elif mutation=="wrong_release": release="1"*40
    with f["client"](ex=ex,release=release) as c:
        assert c.get(PATH,headers=h).status_code==403
    assert not f["calls"]


@pytest.mark.parametrize("key",["rp","path","oldpath"])
def test_revocation_during_read(fixture,key):
    from pathlib import Path
    f=fixture
    def read(*args):
        Path(f[key]).unlink()
        return {"items":[]}
    with f["client"](reader=read) as c:
        assert c.get(PATH,headers=f["headers"]).status_code==403


def test_runtime_verifier(fixture,monkeypatch,tmp_path):
    f=fixture; ex=dict(f["exports"])
    prefix=s.PREFIX
    ex.update({prefix+"MANIFEST":f["path"],prefix+"MANIFEST_SHA256":f["pin"],prefix+"SOURCE_RELEASE":"$SHA"})
    launcher=tmp_path/"launcher"
    launcher.write_text("".join(f'export {k}="{v}"\n' for k,v in ex.items()))
    monkeypatch.setattr(verifier,"RELEASE_LAUNCHER",str(launcher))
    monkeypatch.setattr(verifier,"anonymous_reference_status",lambda:403)
    pins={k:v for k,v in f["selected"].items() if not k.endswith("_path")}
    pins.update(producer_policy_sha256=f["pin"],producer_release=f["new"]["source_release"])
    marker=dict(workspace_admitted=True,workspace_successor=pins)
    assert verifier.workspace_state_matches(marker,f["new"]["source_release"])
    assert not verifier.workspace_state_matches({"workspace_admitted":True},f["new"]["source_release"])
    pins["consumer_policy_sha256"]="0"*64
    assert not verifier.workspace_state_matches(marker,f["new"]["source_release"])


@pytest.mark.parametrize("field,value",[("expires_at","2100-01-01T00:00:00+00:00"),
                                        ("admission_mode","finite"),("starts_at","2100-01-01T00:00:00+00:00"),
                                        ("deal_ids",["DL-other"]*12),("token_sha256","0"*64),
                                        ("database_binding","0"*64),("binding_id","other")])
def test_resealed_scope_change(fixture,field,value):
    f=fixture
    new=dict(f["new"],**{field:value})
    path,pin=f["write"]("new2.json",new)
    receipt=dict(f["receipt"],producer_policy_sha256=pin)
    rp,rh=f["write"]("receipt2.json",receipt)
    selected=dict(f["selected"],receipt_path=rp,receipt_sha256=rh)
    exports={s.PREFIX+k:selected[v] for k,v in s.SELECTION_NAMES.items()}
    headers=dict(f["headers"]);headers[s.HEADER]=s.wire(new["source_release"],pin,selected)
    with f["client"](ex=exports,p=path,digest=pin) as c:
        assert c.get(PATH,headers=headers).status_code==403
    assert not f["calls"]


def test_legacy_finite_unchanged(fixture):
    f=fixture
    with f["client"](ex={},p=f["oldpath"],digest=f["oldpin"],release=f["old"]["source_release"]) as c:
        assert c.get(PATH,headers={"Authorization":"Bearer "+f["token"]}).status_code==403
        assert c.get(PATH,headers=f["headers"]).status_code==403
    assert not f["calls"]


def test_actual_os_projection(fixture):
    from workspace_app.wsf_manual_context import ManualContextError
    from workspace_app.wsf_procurement_reference import validate_source
    f=fixture
    receipt=f["receipt"]
    policy=dict(f["new"],project_id="PRJ-synthetic")
    def read(engine,scope,authorize,clock):
        assert authorize()==scope
        stamp=clock().isoformat()
        return dict(schema="arvectum.tender.internal-procurement-reference/1",
                    binding_id=scope.binding_id,source_release=scope.source_release,
                    database_binding=scope.database_binding,observed_at=stamp,
                    coverage="admitted-identity-set-only",canonical_authority=False,
                    items=[dict(deal_id=i,procurement_number=None,workflow_status="NEW",
                                updated_at=stamp,recorded_decision=None,recommendation=None,
                                submission=None,outcome=None,current_legal_status="unknown")
                           for i in sorted(scope.deal_ids)])
    handshake = ":".join((
        "2", receipt["producer_release"], receipt["producer_contract_blob"],
        receipt["producer_policy_sha256"], receipt["consumer_policy_sha256"],
    ))
    with f["client"](reader=read) as c:
        r=c.get(PATH,headers={"Authorization":"Bearer "+f["token"],s.HEADER:handshake})
        assert r.status_code==200 and r.headers[s.HEADER]==handshake
        result=validate_source(r.content,policy,f["now"],f["now"])
        assert len(result["items"])==12 and result["canonical_authority"] is False
        mismatch = dict(policy, database_binding=s.digest(b"synthetic other database"))
        with pytest.raises(ManualContextError, match="source result rejected") as rejected:
            validate_source(r.content, mismatch, f["now"], f["now"])
        assert str(rejected.value.__cause__) == "source identity mismatch"
        # Unmodified OS B-R1 fetch_source still sends only bearer.
        assert c.get(PATH,headers={"Authorization":"Bearer "+f["token"]}).status_code==403
