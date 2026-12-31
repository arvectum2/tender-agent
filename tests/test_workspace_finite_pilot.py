"""Finite exact-one-record pilot: actual guarded ASGI, fake query results only."""

import json
from collections import deque
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.modules.procurement_portfolio import workspace_finite_pilot as finite
from src.modules.procurement_portfolio import workspace_successor as standing
from src.modules.procurement_portfolio.workspace_reference import (
    read_internal_procurement,
)
from src.modules.procurement_portfolio.workspace_reference_endpoint import (
    PATH,
    install_workspace_reference,
)


class Setup:
    def __init__(self, root):
        self.root = root
        self.now = datetime(2027, 1, 2, 0, 30, tzinfo=UTC)
        self.calls = []
        self.queries = []
        self.token = "a" * 64
        self.retired = "b" * 64
        self.release = "c" * 40
        self.contract = "d" * 40
        self.decision = "SYNTHETIC-ONE-RECORD"
        self.original = [f"DL-synthetic-{n:02d}" for n in range(12)]
        self.legacy = {
            "schema": standing.LEGACY_SCHEMA, "draft_blob": standing.LEGACY_DRAFT, "binding_id": "fixture-binding",
            "source_release": "e"*40, "database_binding": "f"*64, "deal_ids": self.original,
            "starts_at": "2026-12-10T09:00:00+00:00","expires_at": "2026-12-16T09:00:00+00:00",
            "token_sha256": standing.digest(self.retired.encode()),
        }
        self.active = dict(
            self.legacy, schema=finite.SCHEMA, draft_blob=self.contract, source_release=self.release,
            admission_mode=finite.PROFILE, deal_ids=[self.original[5]],
            starts_at="2027-01-02T00:00:00Z", expires_at="2027-01-02T01:00:00Z",
            token_sha256=standing.digest(self.token.encode()),
        )
        self.on_read = lambda: None

    def write(self, name, payload):
        path = self.root/name
        b = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        path.write_bytes(b)
        path.chmod(0o600)
        return str(path), standing.digest(b)

    def init(self, *, policy=None, receipt=None, select_mode="finite"):
        oldpath, oldpin = self.write("historic.fixture", self.legacy)
        p = dict(self.active, **(policy or {}))
        path, pin = self.write("policy.fixture", p)
        expected = {
            "schema": finite.RECEIPT, "decision": self.decision, "producer_release": self.release,
            "producer_contract_blob": self.contract, "producer_policy_sha256": pin, "consumer_policy_sha256": "a"*64,
            "legacy_manifest_sha256": oldpin, "admitted_count": 1, "admission_mode": finite.PROFILE,
            "starts_at": p["starts_at"], "expires_at": p["expires_at"],
        }
        self.receipt_path, receipt_pin = self.write("receipt.fixture", dict(expected, **(receipt or {})))
        selected = {
            "contract_blob": self.contract, "receipt_sha256": receipt_pin, "legacy_manifest_sha256": oldpin,
            "consumer_policy_sha256": "a"*64, "decision": self.decision, "receipt_path": self.receipt_path, "legacy_path": oldpath,
        }
        finite_exports = {finite.PREFIX + k: selected[v] for k,v in standing.SELECTION_NAMES.items()}
        finite_exports[finite.PREFIX+"PROFILE"] = finite.PROFILE
        standing_exports = {standing.PREFIX+k:selected[v] for k,v in standing.SELECTION_NAMES.items()}
        if select_mode == "missing":
            finite_exports = None
        elif select_mode == "empty":
            finite_exports = {}
        elif select_mode == "partial":
            del finite_exports[finite.PREFIX+"RECEIPT_SHA256"]
        elif select_mode == "foreign-profile":
            finite_exports[finite.PREFIX+"PROFILE"] = "standing_revocable"
        elif select_mode == "extra":
            finite_exports[finite.PREFIX+"UNKNOWN"] = "fixture"
        app = FastAPI()
        install_workspace_reference(
            app,engine=None,path=path,pin=pin,release=self.release,reader=self.projection,
            clock=lambda:self.now,successor_exports=standing_exports if select_mode=="mixed" else None,
            finite_pilot_exports=finite_exports,
        )
        headers = {"Authorization":"Bearer "+self.token,standing.HEADER:standing.wire(self.release,pin,selected)}
        return TestClient(app,base_url="http://127.0.0.1:8001",client=("127.0.0.1", 1234)),headers

    def projection(self, engine, scope, authorize, clock):
        self.calls.append(scope)
        assert scope.deal_ids == frozenset({self.original[5]})
        feed=deque([[SimpleNamespace(deal_id=self.original[5],procurement_number=None,
                                    current_status="POST_SUBMISSION",updated_at=clock())],[],[],[],[]])

        def execute(statement):
            assert statement.is_select
            self.queries.append(statement)
            return feed.popleft()

        session=SimpleNamespace(new=(),dirty=(),deleted=(),no_autoflush=nullcontext(),execute=execute)
        result=read_internal_procurement(session,scope=scope,authorize=authorize,clock=clock)
        assert not feed
        self.on_read()
        return result


@pytest.fixture
def pilot_case(tmp_path):
    return Setup(tmp_path)


def deny_response(res, case):
    assert res.status_code == 403 and standing.HEADER not in res.headers
    assert res.json() == {"detail":"SOURCE_ACCESS_DENIED"}
    assert (len(case.calls),len(case.queries)) == (0,0)


def test_actual_asgi_one_record_read_remains_v1(pilot_case):
    client,headers = pilot_case.init()
    with client:
        result=client.get(PATH,headers=headers)
    assert result.status_code == 200
    assert result.headers[standing.HEADER] == headers[standing.HEADER]
    assert result.headers["cache-control"] == "no-store"
    assert result.json()["schema"] == "arvectum.tender.internal-procurement-reference/1"
    assert result.json()["canonical_authority"] is False
    assert [i["deal_id"] for i in result.json()["items"]] == [pilot_case.original[5]]
    assert (len(pilot_case.calls),len(pilot_case.queries)) == (1,5)
    assert pilot_case.calls[0].admission_mode == "finite"
    assert pilot_case.calls[0].expires_at == datetime(2027,1,2,1,tzinfo=UTC)


@pytest.mark.parametrize("mode",["missing","empty","partial","mixed","foreign-profile","extra"])
def test_explicit_selection_no_legacy_or_standing_fallback(pilot_case,mode):
    client,headers=pilot_case.init(select_mode=mode)
    with client:
        deny_response(client.get(PATH,headers=headers),pilot_case)


@pytest.mark.parametrize("mutation",["missing-header","duplicate-header","wrong-header","legacy-credential"])
def test_bad_handshake_or_retired_token_denies_before_read(pilot_case,mutation):
    client,headers=pilot_case.init()
    if mutation=="missing-header": del headers[standing.HEADER]
    if mutation=="duplicate-header": headers=[*headers.items(),(standing.HEADER,headers[standing.HEADER])]
    if mutation=="wrong-header": headers[standing.HEADER]+="0"
    if mutation=="legacy-credential": headers["Authorization"]="Bearer "+pilot_case.retired
    with client:
        deny_response(client.get(PATH,headers=headers),pilot_case)


@pytest.mark.parametrize("change",[
    {"expires_at":None}, {"expires_at":"2027-01-02T00:30:00Z"}, {"starts_at":"2027-01-02T00:31:00Z"},
    {"expires_at":"2027-01-02T01:00:01Z"}, {"expires_at":"2027-01-02T02:00:00+01:00"},
    {"starts_at":"2026-12-15T09:00:00Z"}, {"source_release":"0"*40}, {"database_binding":"0"*64},
    {"binding_id":"other-binding"}, {"deal_ids":["DL-unrelated-fixture"]},
    {"deal_ids":["DL-synthetic-01","DL-synthetic-05"]}, {"deal_ids":[]},
])
def test_wrong_scope_or_closed_window_denies_even_with_resealed_receipt(pilot_case,change):
    client,headers=pilot_case.init(policy=change)
    with client:
        deny_response(client.get(PATH,headers=headers),pilot_case)


@pytest.mark.parametrize("change",[
    {"admitted_count":True},{"admitted_count":12},{"excluded_count":9},
    {"expires_at":"2027-01-02T00:59:00Z"},{"producer_contract_blob":"1"*40},
    {"consumer_policy_sha256":"0"*64},{"decision":"OTHER-SYNTHETIC-RECEIPT"},
])
def test_wrong_receipt_denies_even_if_its_bytes_are_pinned(pilot_case,change):
    client,headers=pilot_case.init(receipt=change)
    with client:
        deny_response(client.get(PATH,headers=headers),pilot_case)


@pytest.mark.parametrize("revoke",["receipt","window"])
def test_revoked_or_expired_during_read_never_releases_body(pilot_case,revoke):
    client,headers=pilot_case.init()
    if revoke=="receipt":
        from pathlib import Path
        pilot_case.on_read=lambda:Path(pilot_case.receipt_path).unlink()
    else:
        def expire():
            pilot_case.now=datetime(2027,1,2,1,tzinfo=UTC)
        pilot_case.on_read=expire
    with client:
        response=client.get(PATH,headers=headers)
        assert response.status_code==403 and standing.HEADER not in response.headers
        assert response.json()=={"detail":"SOURCE_ACCESS_DENIED"}
        assert (len(pilot_case.calls),len(pilot_case.queries))==(1,5)
        assert client.get(PATH,headers=headers).status_code==403
        assert (len(pilot_case.calls),len(pilot_case.queries))==(1,5)
