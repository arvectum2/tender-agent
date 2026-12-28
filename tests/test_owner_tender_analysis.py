from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

from src.modules.deal_registry.models import Deal
from src.modules.event_log.models import EventRecord
from src.modules.owner_manual_register.analysis_catalog import load_catalog
from src.modules.owner_manual_register.analysis_models import (
    OwnerTenderAnalysis,
    OwnerTenderAnalysisEvent,
    OwnerTenderAnalysisField,
)
from src.modules.owner_manual_register.analysis_schemas import (
    AnalysisCommand,
    Assertion,
    FilterQuery,
)
from src.modules.owner_manual_register.analysis_service import (
    ExtractionPrincipal,
    apply_analysis_command,
    assertion_admission_digest,
    get_analysis,
    list_analysis_history,
    search_analysis,
)
from src.modules.owner_manual_register.models import (
    OwnerContractHandoff,
    OwnerManualTender,
    OwnerManualTenderEvent,
)
from src.modules.owner_manual_register.schemas import Command
from src.modules.owner_manual_register.service import (
    OwnerPrincipal,
    RegisterConflict,
    apply_owner_command,
)
from src.modules.status_engine.models import DealStatusHistory
from src.shared.db.base import Base

NOW = datetime(2026, 12, 27, 22, tzinfo=UTC)
OBS = "2026-12-27T20:00:00Z"
REV = "a" * 64
OWNER = OwnerPrincipal("arvectum", "owner-test", "owner")
OTHER = OwnerPrincipal("sionika", "other-test", "owner")
CAT = load_catalog()


@pytest.fixture
def db():
    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def fk(conn, _):
        conn.execute("PRAGMA foreign_keys=ON")

    models = (
        Deal,
        DealStatusHistory,
        EventRecord,
        OwnerManualTender,
        OwnerManualTenderEvent,
        OwnerContractHandoff,
        OwnerTenderAnalysis,
        OwnerTenderAnalysisField,
        OwnerTenderAnalysisEvent,
    )
    Base.metadata.create_all(engine, tables=[x.__table__ for x in models])
    with Session(engine) as s:
        yield s
    engine.dispose()


def create(db, key="1", principal=OWNER):
    cmd = Command.model_validate(
        {
            "operation": "CREATE",
            "expected_revision": 0,
            "idempotency_key": key,
            "create": {
                "title": "Fixture " + key,
                "facts": {
                    "identity": {"manual_id": key},
                    "law": "44",
                    "service_kind": "WEB_MAINTENANCE",
                    "nmc_kopecks": 123456,
                },
            },
        }
    )
    with db.begin():
        return apply_owner_command(db, principal, cmd, clock=NOW)["deal_id"]


def command(
    d,
    field,
    value=False,
    rev=0,
    key="test",
    *,
    item=None,
    op="SET_OVERRIDE",
    state="KNOWN",
    assertions=None,
):
    fact = {"state": state, "value": value} if op == "SET_OVERRIDE" else None
    return AnalysisCommand.model_validate(
        {
            "deal_id": d,
            "field_id": field,
            "item_id": item,
            "expected_revision": rev,
            "idempotency_key": key,
            "operation": op,
            "fact": fact,
            "assertions": assertions,
            "reason": "Synthetic reviewed fact",
        }
    )


def apply(db, c, principal=OWNER):
    with db.begin():
        return apply_analysis_command(db, principal, c, catalog=CAT, clock=NOW)


def fields(db, d, principal=OWNER):
    with db.begin():
        a = get_analysis(db, principal, d, catalog=CAT)
        return a, {(x["field_id"], x["item_id"]): x for x in a["fields"]}


def assertion(
    value=True,
    *,
    aid="a1",
    rev=REV,
    clock=OBS,
    origin="DECLARED",
    verification="VERIFIED",
):
    return Assertion.model_validate(
        {
            "assertion_id": aid,
            "origin": origin,
            "state": "KNOWN",
            "value": value,
            "verification": verification,
            "source_revision": rev,
            "observed_at_utc": clock,
            "evidence_refs": [
                {
                    "kind": "SOURCE_DOCUMENT",
                    "ref_id": "doc-" + aid,
                    "artifact_sha256": "b" * 64,
                    "locator": "document/page/2",
                    "source_revision": rev,
                    "observed_at_utc": clock,
                }
            ],
        }
    )


def extract(
    db, d, a, field="backup.required", revision=0, key="extract", principal=None
):
    p = principal or ExtractionPrincipal(
        "arvectum",
        "worker",
        admitted_source_revisions=frozenset([a.source_revision]),
        admitted_verified_assertions=frozenset(
            [
                assertion_admission_digest(
                    a, CAT.fields[field], organization_id="arvectum", deal_id=d
                )
            ]
        ),
    )
    return apply(
        db,
        command(
            d,
            field,
            rev=revision,
            key=key,
            op="REPLACE_EXTRACTION",
            assertions=[a.model_dump()],
        ),
        p,
    )


def test_catalog_and_zero_state(db):
    assert len(CAT.fields) == 145 and CAT.version == "1.1.0"
    d = create(db)
    a, f = fields(db, d)
    assert a["analysis_revision"] == 0
    assert f[("backup.required", None)]["effective"]["state"] == "UNKNOWN"
    assert f[("economics.nmc", None)]["effective"]["value"] == {
        "minor": 123456,
        "currency": "RUB",
    }
    assert f[("procedure.law", None)]["effective"]["value"] == "44"
    with pytest.raises(PermissionError):
        apply(db, command(d, "procedure.law", "223"))
    with pytest.raises(LookupError):
        fields(db, d, OTHER)


def test_override_audit_idempotency_and_clear(db):
    d = create(db)
    c = command(d, "backup.required", False)
    one = apply(db, c)
    assert one["analysis_revision"] == 1 and one["field"]["effective"]["value"] is False
    assert one["field"]["effective"]["evidence_refs"][0]["kind"] == "OWNER_ATTESTATION"
    assert apply(db, c) == one
    with pytest.raises(RegisterConflict):
        apply(db, command(d, "backup.required", True, key="test"))
    with pytest.raises(RegisterConflict):
        apply(db, command(d, "hosting.required", True, key="stale"))
    two = apply(
        db, command(d, "backup.required", rev=1, key="clear", op="CLEAR_OVERRIDE")
    )
    assert two["field"]["effective"]["state"] == "UNKNOWN"
    with db.begin():
        assert db.get(OwnerManualTender, d).revision == 1
        assert db.scalar(select(func.count()).select_from(OwnerContractHandoff)) == 0
        assert len(list_analysis_history(db, OWNER, d)) == 2


def test_source_contradiction_override_and_preservation(db):
    d = create(db)
    v = assertion()
    with pytest.raises(PermissionError):
        extract(db, d, v, principal=ExtractionPrincipal("arvectum", "worker"))
    one = extract(db, d, v)
    assert one["field"]["effective"]["verification"] == "VERIFIED"
    two = extract(db, d, assertion(False, aid="a2"), revision=1, key="conflict")
    assert two["field"]["effective"]["state"] == "CONFLICT"
    three = apply(db, command(d, "backup.required", False, rev=2, key="override"))
    assert (
        three["field"]["effective"]["value"] is False
        and len(three["field"]["extracted"]) == 2
    )
    four = apply(
        db, command(d, "backup.required", rev=3, key="clear", op="CLEAR_OVERRIDE")
    )
    assert four["field"]["effective"]["state"] == "CONFLICT"


def query(db, criteria, principal=OWNER):
    with db.begin():
        return search_analysis(
            db,
            principal,
            FilterQuery.model_validate({"criteria": criteria}),
            catalog=CAT,
        )


def pred(field, op, value, **kw):
    return {"field_id": field, "operator": op, "value": value, **kw}


def test_exact_filters_missing_false_and_tenant(db):
    a = create(db, "a")
    b = create(db, "b")
    c = create(db, "c", OTHER)
    apply(db, command(a, "backup.required", False))
    apply(db, command(c, "backup.required", False), OTHER)
    assert [
        r["deal_id"] for r in query(db, [pred("backup.required", "EQ", False)])["rows"]
    ] == [a]
    assert [
        r["deal_id"]
        for r in query(db, [pred("backup.required", "STATE", "UNKNOWN")])["rows"]
    ] == [b]
    assert [
        r["deal_id"]
        for r in query(db, [pred("backup.required", "EQ", False)], OTHER)["rows"]
    ] == [c]
    assert (
        query(
            db,
            [
                pred(
                    "economics.nmc",
                    "BETWEEN",
                    [
                        {"minor": 123000, "currency": "RUB"},
                        {"minor": 124000, "currency": "RUB"},
                    ],
                )
            ],
        )["matched_count"]
        == 2
    )
    assert (
        query(db, [pred("economics.nmc", "EQ", {"minor": 123456, "currency": "USD"})])[
            "matched_count"
        ]
        == 0
    )
    with pytest.raises(ValueError):
        query(
            db,
            [
                pred(
                    "economics.nmc",
                    "BETWEEN",
                    [{"minor": 1, "currency": "RUB"}, {"minor": 2, "currency": "USD"}],
                )
            ],
        )


def test_repeat_same_item_and_explicit_comparable_unit(db):
    d = create(db)
    a = "manual:11111111-1111-4111-8111-111111111111"
    b = "manual:22222222-2222-4222-8222-222222222222"
    values = [
        ("sla_rule.kind", "RESPONSE_URGENT", a),
        ("sla_rule.duration", 60, a),
        ("sla_rule.unit", "WORKING_MINUTE", a),
        ("sla_rule.kind", "RESPONSE_ORDINARY", b),
        ("sla_rule.duration", 10, b),
        ("sla_rule.unit", "ELAPSED_MINUTE", b),
    ]
    for i, (field, value, item) in enumerate(values):
        apply(db, command(d, field, value, rev=i, key=str(i), item=item))
    assert (
        query(
            db,
            [
                pred("sla_rule.kind", "EQ", "RESPONSE_URGENT"),
                pred("sla_rule.duration", "LE", 15, unit="ELAPSED_MINUTE"),
            ],
        )["matched_count"]
        == 0
    )
    assert (
        query(
            db,
            [
                pred("sla_rule.kind", "EQ", "RESPONSE_URGENT"),
                pred("sla_rule.duration", "LE", 60, unit="WORKING_MINUTE"),
            ],
        )["matched_count"]
        == 1
    )
    with pytest.raises(ValueError):
        query(db, [pred("sla_rule.duration", "LE", 60)])
    with pytest.raises(ValueError):
        apply(db, command(d, "sla_rule.duration", 60, rev=6, key="bad"))
    with pytest.raises(ValueError):
        apply(db, command(d, "sla.reporting_due_day", 32, rev=6, key="invalid-day"))
    with pytest.raises(ValueError):
        apply(db, command(d, "hosting.storage_gib", 10.0, rev=6, key="float"))


def test_inferred_and_bounded_revision_source(db):
    d = create(db)
    a = assertion(True, origin="INFERRED", verification="UNVERIFIED")
    one = extract(db, d, a)
    assert one["field"]["effective"]["origin"] == "INFERRED"
    assert query(db, [pred("backup.required", "EQ", True)])["matched_count"] == 0
    assert (
        query(db, [pred("backup.required", "EQ", True, include_inferred=True)])[
            "matched_count"
        ]
        == 1
    )
    v = assertion(False, aid="v")
    two = extract(db, d, v, revision=1, key="verified")
    assert two["field"]["effective"]["value"] is False
    n = assertion(
        True,
        aid="n",
        rev="c" * 64,
        clock="2026-12-27T21:00:00Z",
        verification="UNVERIFIED",
    )
    three = extract(db, d, n, revision=2, key="pending")
    assert (
        three["field"]["effective"]["value"] is False
        and three["field"]["effective"]["review_required"]
    )
    assert query(db, [pred("backup.required", "EQ", False)])["matched_count"] == 0
    nv = assertion(True, aid="nv", rev="c" * 64, clock="2026-12-27T21:00:00Z")
    with pytest.raises(RegisterConflict):
        extract(db, d, nv, revision=3, key="unproven")
    p = ExtractionPrincipal(
        "arvectum",
        "worker",
        admitted_source_revisions=frozenset([nv.source_revision]),
        admitted_verified_assertions=frozenset(
            [
                assertion_admission_digest(
                    nv,
                    CAT.fields["backup.required"],
                    organization_id="arvectum",
                    deal_id=d,
                )
            ]
        ),
        supersedes_source_revisions=frozenset([(REV, nv.source_revision)]),
    )
    four = extract(db, d, nv, revision=3, key="proved", principal=p)
    assert (
        four["field"]["effective"]["value"] is True
        and not four["field"]["effective"]["review_required"]
    )


def test_same_organization_idempotency_different_deal(db):
    one = create(db, "a")
    two = create(db, "b")
    apply(db, command(one, "backup.required", True))
    with pytest.raises(RegisterConflict):
        apply(db, command(two, "backup.required", True))
    assert fields(db, two)[0]["analysis_revision"] == 0


def test_migration130_additive_preserves_owner_record():
    from importlib import import_module

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect

    e = create_engine("sqlite+pysqlite:///:memory:")
    with e.begin() as conn:
        Deal.__table__.create(conn)
        mod129 = import_module("migrations.versions.129_owner_manual_register")
        with Operations.context(MigrationContext.configure(conn)):
            mod129.upgrade()
        # A canonical owner row is held before applying migration130.
        with Session(bind=conn, join_transaction_mode="rollback_only") as s:
            s.add(
                Deal(
                    deal_id="existing",
                    title="Preserve",
                    initial_source_type="manual_entry",
                    direction_type="OTHER",
                    domain_type="OTHER",
                    current_status="NEW",
                )
            )
            s.flush()
            s.add(
                OwnerManualTender(
                    deal_id="existing",
                    organization_id="arvectum",
                    identity_sha256="d" * 64,
                    revision=1,
                    facts={"identity": {"manual_id": "old"}, "law": "44"},
                    created_at=NOW,
                    updated_at=NOW,
                )
            )
            s.flush()
        mod130 = import_module("migrations.versions.130_owner_tender_analysis")
        with Operations.context(MigrationContext.configure(conn)):
            mod130.upgrade()
        assert {
            "owner_tender_analyses",
            "owner_tender_analysis_fields",
            "owner_tender_analysis_events",
        } <= set(inspect(conn).get_table_names())
        with Session(bind=conn, join_transaction_mode="rollback_only") as s:
            assert s.get(OwnerManualTender, "existing").revision == 1
            assert s.scalar(select(func.count()).select_from(OwnerTenderAnalysis)) == 0
    e.dispose()


def test_no_source_rewrite_of_canonical_owner_fields(db):
    d = create(db)
    a = assertion("new title")
    with pytest.raises(PermissionError):
        extract(db, d, a, field="procedure.title")
    with db.begin():
        assert db.scalar(select(Deal).where(Deal.deal_id == d)).title == "Fixture 1"


def test_explicit_unknown_na_no_and_date_value_normalization(db):
    d = create(db)
    apply(db, command(d, "backup.required", None, state="NOT_APPLICABLE"))
    assert query(db, [pred("backup.required", "EQ", False)])["matched_count"] == 0
    assert (
        query(db, [pred("backup.required", "STATE", "NOT_APPLICABLE")])["matched_count"]
        == 1
    )
    x = apply(
        db,
        command(
            d,
            "procedure.deadline_at",
            "2026-12-28T03:00:00+03:00",
            rev=1,
            key="deadline",
        ),
    )
    assert x["field"]["effective"]["value"] == "2026-12-28T00:00:00Z"
    assert (
        query(db, [pred("procedure.deadline_at", "EQ", "2026-12-28T00:00:00Z")])[
            "matched_count"
        ]
        == 1
    )
    with pytest.raises(ValueError):
        apply(
            db,
            command(
                d,
                "procedure.deadline_at",
                "2026-12-28T00:00:00-00:00",
                rev=2,
                key="unknown-clock",
            ),
        )


def test_verified_admission_binds_org_deal_field_and_occurrence(db):
    d = create(db, "one")
    other = create(db, "two")
    a = assertion()
    p = ExtractionPrincipal(
        "arvectum",
        "worker",
        admitted_source_revisions=frozenset([REV]),
        admitted_verified_assertions=frozenset(
            [
                assertion_admission_digest(
                    a,
                    CAT.fields["backup.required"],
                    organization_id="arvectum",
                    deal_id=d,
                )
            ]
        ),
    )
    with pytest.raises(PermissionError):
        extract(db, d, a, field="hosting.required", principal=p)
    with pytest.raises(PermissionError):
        extract(db, other, a, principal=p)
    assert extract(db, d, a, principal=p)["field"]["effective"]["value"] is True


def test_derivation_parent_admission_binds_child_occurrence(db):
    from src.modules.owner_manual_register.analysis_service import (
        derivation_parent_admission_digest,
    )

    d = create(db, "one")
    other = create(db, "two")
    a = Assertion.model_validate(
        {
            "assertion_id": "child",
            "origin": "INFERRED",
            "state": "KNOWN",
            "value": True,
            "verification": "UNVERIFIED",
            "source_revision": REV,
            "observed_at_utc": OBS,
            "evidence_refs": [
                {
                    "kind": "DERIVATION",
                    "ref_id": "derived",
                    "source_revision": REV,
                    "observed_at_utc": OBS,
                    "derivation_rule": "existing/1",
                    "parent_assertion_ids": ["parent"],
                }
            ],
        }
    )
    p = ExtractionPrincipal(
        "arvectum",
        "worker",
        admitted_derivation_parent_pins=frozenset(
            [
                derivation_parent_admission_digest(
                    organization_id="arvectum",
                    deal_id=d,
                    field_id="backup.required",
                    item_id=None,
                    child_assertion_id="child",
                    parent_assertion_id="parent",
                )
            ]
        ),
    )
    with pytest.raises(PermissionError):
        extract(db, other, a, principal=p)
    with pytest.raises(PermissionError):
        extract(db, d, a, field="hosting.required", principal=p)
    assert extract(db, d, a, principal=p)["field"]["effective"]["origin"] == "INFERRED"


def test_reused_reader_refreshes_current_field_and_denies_future_revision(db):
    d = create(db)
    apply(db, command(d, "backup.required", False))
    with Session(db.bind, expire_on_commit=False) as stale:
        with stale.begin():
            old = stale.get(
                OwnerTenderAnalysisField, ("arvectum", d, "backup.required", "")
            )
            assert old.owner_override["fact"]["value"] is False
        apply(db, command(d, "backup.required", True, rev=1, key="change"))
        current, f = fields(stale, d)
        assert current["analysis_revision"] == 2
        assert f[("backup.required", None)]["effective"]["value"] is True
    # Synthetic storage corruption must fail closed, not appear current.
    with db.begin():
        row = db.get(OwnerTenderAnalysisField, ("arvectum", d, "backup.required", ""))
        row.updated_revision = 99
    with pytest.raises(RegisterConflict):
        fields(db, d)


def test_search_uses_one_query_and_typed_sort_unknown_last(db):
    a = create(db, "a")
    b = create(db, "b")
    c = create(db, "c")
    apply(db, command(a, "hosting.storage_gib", "2"))
    apply(db, command(b, "hosting.storage_gib", "10", key="b-save"))
    calls = []

    def trace(conn, cursor, statement, parameters, context, many):
        if "SELECT" in statement.upper():
            calls.append(statement)

    event.listen(db.bind, "before_cursor_execute", trace)
    try:
        with db.begin():
            result = search_analysis(
                db,
                OWNER,
                FilterQuery.model_validate(
                    {
                        "sort_field_id": "hosting.storage_gib",
                        "sort_descending": True,
                        "limit": 2,
                    }
                ),
                catalog=CAT,
            )
        assert [x["deal_id"] for x in result["rows"]] == [b, a]
        assert result["matched_count"] == 3 and result["next_after_deal_id"] == a
        assert len(calls) == 1
    finally:
        event.remove(db.bind, "before_cursor_execute", trace)
    with db.begin():
        next_page = search_analysis(
            db,
            OWNER,
            FilterQuery.model_validate(
                {
                    "sort_field_id": "hosting.storage_gib",
                    "sort_descending": True,
                    "after_deal_id": a,
                }
            ),
            catalog=CAT,
        )
    assert [x["deal_id"] for x in next_page["rows"]] == [c]
    with pytest.raises(ValueError), db.begin():
        search_analysis(
            db,
            OWNER,
            FilterQuery.model_validate({"sort_field_id": "economics.nmc"}),
            catalog=CAT,
        )
