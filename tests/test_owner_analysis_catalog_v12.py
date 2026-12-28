"""Source-only compatibility and migration replay, using synthetic in-memory rows."""

import importlib

import pytest
import sqlalchemy as sa

from src.modules.owner_manual_register import analysis_prefill as prefill
from src.modules.owner_manual_register.analysis_catalog import (
    CATALOG_PATH,
    CATALOG_V12_PATH,
    load_catalog,
    load_catalog_by_sha,
    load_catalog_version,
)
from src.modules.owner_manual_register.analysis_catalog_contract import (
    V11_SHA,
    V12_SHA,
    catalog_compatible_predecessor,
    verify_append_only,
)
from src.modules.owner_manual_register.analysis_prefill_batch import command_payloads
from src.modules.owner_manual_register.analysis_schemas import FactValue

m = importlib.import_module("migrations.versions.131_owner_analysis_catalog_v12")
OLD = CATALOG_PATH.read_bytes()
NEW = CATALOG_V12_PATH.read_bytes()


def test_exact_catalog_evolution():
    old, new = load_catalog(), load_catalog_version("1.2.0")
    assert (old.sha256, len(old.fields), new.sha256, len(new.fields)) == (
        V11_SHA,
        145,
        V12_SHA,
        175,
    )
    assert list(new.fields)[:145] == list(old.fields)
    assert all(new.fields[k] == v for k, v in old.fields.items())
    assert verify_append_only(OLD, NEW)
    assert m.OLD_CANONICAL_FIELDS == {
        key for key, spec in old.fields.items() if spec.canonical_projection
    }
    assert m.OLD_FIELDS == {
        k: (v.kind, v.group is not None) for k, v in old.fields.items()
    }
    assert load_catalog_by_sha(V12_SHA) == new
    assert catalog_compatible_predecessor(V12_SHA, V11_SHA)
    assert not catalog_compatible_predecessor(V11_SHA, V12_SHA)
    assert not catalog_compatible_predecessor(V12_SHA, "f" * 64)
    with pytest.raises(ValueError):
        load_catalog(NEW + b" ")
    with pytest.raises(ValueError):
        load_catalog_by_sha("f" * 64)


def fact(value):
    return FactValue(state="KNOWN", value=value)


def test_signed_and_rank_units_only():
    cat = load_catalog_version("1.2.0")
    cat.fields["economics.profit_estimate"].validate(
        fact({"minor": -17, "currency": "RUB"})
    )
    cat.fields["economics.profit_margin_pct"].validate(fact("-120.25"))
    cat.fields["economics.return_on_cost_pct"].validate(fact("135.5"))
    cat.fields["decision.owner_place"].validate(fact(3))
    for field, value in [
        ("decision.owner_place", 0),
        ("decision.owner_place", True),
        ("economics.tax_model_rate", "-1"),
        ("economics.tax_model_rate", "101"),
        ("economics.recommended_offer", {"minor": -1, "currency": "RUB"}),
    ]:
        with pytest.raises(ValueError):
            cat.fields[field].validate(fact(value))


def test_prefill_explicit_identity():
    args = {
        "report": {},
        "source_revision": "a" * 64,
        "observed_at_utc": "2026-12-28T00:00:00Z",
        "held_source_refs": {},
        "validate_value": lambda f, v: v,
    }
    a = prefill.project(catalog_raw=OLD, **args)
    b = prefill.project(catalog_raw=NEW, **args)
    assert (
        a["catalog_version"],
        a["catalog_sha256"],
        b["catalog_version"],
        b["catalog_sha256"],
    ) == ("1.1.0", V11_SHA, "1.2.0", V12_SHA)
    assert set(a["unresolved_scalar_fields"]) < set(b["unresolved_scalar_fields"])
    assert not b["extraction_candidates"] and not b["canonical_observations"]
    kw = {
        "organization_id": "fixture",
        "deal_id": "d1",
        "batch_id": "test-batch",
        "expected_revision": 0,
    }
    assert command_payloads(b, catalog_raw=NEW, **kw) == []
    with pytest.raises(ValueError):
        command_payloads(a, catalog_raw=NEW, **kw)


@pytest.fixture
def conn():
    eng = sa.create_engine("sqlite+pysqlite:///:memory:")
    md = sa.MetaData()
    for t in (m.HEADER, m.FIELD, m.EVENT):
        extras = {
            "owner_tender_analyses": [sa.Column("updated_at", sa.String())],
            "owner_tender_analysis_fields": [
                sa.Column("extracted", sa.JSON()),
                sa.Column("owner_override", sa.JSON()),
            ],
            "owner_tender_analysis_events": [
                sa.Column("request_sha256", sa.String()),
                sa.Column("request", sa.JSON()),
            ],
        }[t.name]
        sa.Table(t.name, md, *[sa.Column(c.name, c.type) for c in t.c], *extras)
    with eng.begin() as db:
        md.create_all(db)
        h, f, e = (md.tables[t.name] for t in (m.HEADER, m.FIELD, m.EVENT))
        db.execute(
            h.insert(),
            {
                "organization_id": "o",
                "deal_id": "d",
                "revision": 1,
                "catalog_sha256": V11_SHA,
                "updated_at": "unchanged",
            },
        )
        db.execute(
            f.insert(),
            {
                "organization_id": "o",
                "deal_id": "d",
                "field_id": "hosting.required",
                "item_id": "",
                "kind": "BOOLEAN",
                "updated_revision": 1,
                "extracted": [{"value": False}],
                "owner_override": {"value": True},
            },
        )
        db.execute(
            e.insert(),
            {
                "organization_id": "o",
                "deal_id": "d",
                "revision": 1,
                "result": {"catalog_sha256": V11_SHA, "event_id": "same"},
                "request_sha256": "b" * 64,
                "request": {"original": 1},
            },
        )
        yield db, h, f, e


def snapshot(db, *tables):
    return [db.execute(sa.select(t)).mappings().all() for t in tables]


def test_rebind_preserves_every_other_byte_value(conn):
    db, h, f, e = conn
    old = snapshot(db, h, f, e)
    m._rebind(db, forward=True)
    new = snapshot(db, h, f, e)
    assert dict(new[0][0]) == {**old[0][0], "catalog_sha256": V12_SHA}
    assert new[1:] == old[1:]
    m._rebind(db, forward=False)
    assert snapshot(db, h, f, e) == old


@pytest.mark.parametrize(
    "table,values",
    [
        ("h", {"catalog_sha256": "f" * 64}),
        ("f", {"field_id": "decision.owner_place"}),
        ("f", {"kind": "TEXT"}),
        ("f", {"item_id": "unexpected"}),
        ("f", {"updated_revision": 2}),
        ("f", {"field_id": "procedure.title", "kind": "TEXT"}),
        ("h", {"revision": 2}),
        ("e", {"result": {"catalog_sha256": V12_SHA}}),
        ("e", {"result": {}}),
    ],
)
def test_bad_preimage_rejected_without_mutation(conn, table, values):
    db, h, f, e = conn
    db.execute({"h": h, "f": f, "e": e}[table].update().values(**values))
    old = snapshot(db, h, f, e)
    with pytest.raises(RuntimeError):
        m._rebind(db, forward=True)
    assert snapshot(db, h, f, e) == old


def test_downgrade_after_new_event_on_old_field_is_blocked(conn):
    db, h, f, e = conn
    m._rebind(db, forward=True)
    db.execute(e.update().values(result={"catalog_sha256": V12_SHA}))
    old = snapshot(db, h, f, e)
    with pytest.raises(RuntimeError):
        m._rebind(db, forward=False)
    assert snapshot(db, h, f, e) == old


def test_missing_event_chain_rejected(conn):
    db, h, f, e = conn
    db.execute(e.delete())
    old = snapshot(db, h, f, e)
    with pytest.raises(RuntimeError):
        m._rebind(db, forward=True)
    assert snapshot(db, h, f, e) == old
