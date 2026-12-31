"""Opt-in test for independently admitted empty synthetic PG19 only, no DSN fallback."""

import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from unittest.mock import patch

import catalog_service_fixture as fixture
import pytest
import test_eis_pilot_admission as pilot
from fastapi import HTTPException
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from src.tender_research.eis_observation_intake import (
    FIELDS,
    PRIOR_CREATE_FILE,
    RECEIPT_FILE,
    SCHEMA,
    EisIntakePins,
    observe_archived_eis_singleton,
)
from src.tender_research.models import ProcurementTender


def need(ok):
    if not ok:
        raise RuntimeError("synthetic PG proof not established")


def fixture_engine():
    dsn = os.getenv("TA_EIS_SYNTHETIC_PG_URL")
    if not dsn:
        pytest.skip("explicit independently admitted PG fixture required")
    # libpq environment can redirect even when a host is explicit. This
    # deliberately rejects all PG-prefixed environment inputs in the fixture.
    need(not any(key.startswith("PG") for key in os.environ))
    cid = os.getenv("TA_EIS_SYNTHETIC_PG_ID", "")
    label = os.getenv("TA_EIS_SYNTHETIC_PG_LABEL", "")
    image = os.getenv("TA_EIS_SYNTHETIC_PG_IMAGE", "")
    need(re.fullmatch(r"[a-f0-9]{64}", cid))
    need(re.fullmatch(r"ta-eis-pg-[a-f0-9]{16}", label))
    need(re.fullmatch(r"sha256:[a-f0-9]{64}", image))
    url = make_url(dsn)
    need(
        url.drivername == "postgresql+psycopg"
        and url.host == "127.0.0.1"
        and url.port
        and 1024 < url.port < 65536
        and url.database == url.username == "ta_eis_" + label.rsplit("-", 1)[1]
        and url.password
        and not url.query
    )
    need(not os.getenv("DOCKER_HOST") and not os.getenv("DOCKER_CONTEXT"))
    endpoint = (
        subprocess.run(
            ["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            capture_output=True,
            check=True,
            timeout=10,
        )
        .stdout.decode()
        .strip()
    )
    need(endpoint.startswith("unix:///") and "\n" not in endpoint)
    # Read non-secret fixture metadata only. Caller must independently admit
    # actual isolation first; this test never creates or removes a container.
    fmt = "{{json .Id}} {{json .Image}} {{json .Config.Labels}} {{json .State.Running}} {{json .NetworkSettings.Ports}} {{json .Mounts}} {{json .HostConfig.Tmpfs}}"
    raw = (
        subprocess.run(
            ["docker", "inspect", "--format", fmt, cid],
            capture_output=True,
            check=True,
            timeout=10,
        )
        .stdout.decode()
        .strip()
    )
    decoder = json.JSONDecoder()
    items = []
    for _ in range(7):
        val, end = decoder.raw_decode(raw)
        items.append(val)
        raw = raw[end:].lstrip()
    need(
        not raw
        and items[:5]
        == [
            cid,
            image,
            items[2],
            True,
            {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(url.port)}]},
        ]
        and items[2].get("org.arvectum.ta-eis-test") == label
        and isinstance(items[5], list)
        and all(
            m.get("Type") == "tmpfs" and m.get("Destination") == "/var/lib/postgresql"
            for m in items[5]
        )
        and isinstance(items[6], dict)
        and set(items[6]) == {"/var/lib/postgresql"}
        and type(items[6]["/var/lib/postgresql"]) is str
    )
    engine = create_engine(
        url,
        connect_args={
            "hostaddr": "127.0.0.1",
            "connect_timeout": 5,
            "options": "-c statement_timeout=15000",
        },
    )
    try:
        with engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT current_database(),current_user,current_setting('server_version_num')"
                )
            ).one()
            need(
                tuple(row[:2]) == (url.database, url.username)
                and 190000 <= int(row[2]) < 200000
            )
            need(not inspect(conn).get_table_names(schema="public"))
            need(not inspect(conn).get_view_names(schema="public"))
    except BaseException:
        engine.dispose()
        raise
    return engine


@pytest.mark.postgres
def test_exact_create_once_postgres_lifecycle_and_race():
    engine = fixture_engine()
    case = pilot.Cases()
    try:
        with (
            patch.object(fixture, "create_engine", return_value=engine),
            patch.object(
                fixture.CatalogServiceFixture, "_foreign_keys", lambda *_: None
            ),
        ):
            case.setUp()
        with Session(engine) as session:
            session.delete(session.get(ProcurementTender, fixture.PUBLIC))
            session.commit()
        receipt = {k: v for k, v in case.receipt.items() if k in FIELDS}
        receipt.update(
            schema=SCHEMA, operation="CREATE_ONCE", prior_create_grant_sha256=None
        )
        grant = case.grant / RECEIPT_FILE
        pin = pilot.write_json(grant, receipt)
        pins = EisIntakePins(case.grant, pin, case.held)
        barrier = Barrier(2, timeout=10)
        writes = []

        def before_flush(session, *_):
            if any(isinstance(row, ProcurementTender) for row in session.new):
                barrier.wait()

        def record_write(conn, cursor, statement, *_):
            if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
                writes.append(statement)

        event.listen(engine, "before_cursor_execute", record_write)

        def attempt():
            with Session(engine) as session:
                event.listen(session, "before_flush", before_flush)
                try:
                    return observe_archived_eis_singleton(
                        session, fixture.ALPHA_TOKEN, pins, create_once=True
                    )
                except HTTPException as exc:
                    return exc.status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(attempt) for _ in range(2)]
            outcomes = [f.result(timeout=25) for f in futures]
        created = [r for r in outcomes if getattr(r, "state", None) == "CREATED"]
        need(len(created) == 1 and 409 in outcomes)
        uuid = created[0].canonical_uuid
        with Session(engine) as session:
            replay = observe_archived_eis_singleton(
                session, fixture.ALPHA_TOKEN, pins, create_once=True
            )
        need(replay.state == "EXACT_EXISTING" and replay.canonical_uuid == uuid)
        prior = pilot.write(case.grant / PRIOR_CREATE_FILE, grant.read_bytes())
        lookup = dict(receipt, operation="LOOKUP", prior_create_grant_sha256=prior)
        lookup_pin = pilot.write_json(grant, lookup)
        with Session(engine) as session:
            result = observe_archived_eis_singleton(
                session,
                fixture.ALPHA_TOKEN,
                EisIntakePins(case.grant, lookup_pin, case.held),
            )
        need(result.state == "EXACT_EXISTING" and result.canonical_uuid == uuid)
        with Session(engine) as session:
            rows = session.scalars(
                select(ProcurementTender).where(
                    ProcurementTender.registry_number == pilot.NUMBER
                )
            ).all()
            need(len(rows) == 1 and rows[0].id == uuid)
            row = rows[0]
            need(row.application_deadline == datetime(2026, 12, 20, 5, 30, tzinfo=UTC))
            need(row.publication_date == datetime(2026, 12, 6, 7, 0, tzinfo=UTC))
            need(row.raw_payload["current_live_status_verified"] is False)
            need(row.raw_payload["intake_grant_sha256"] == pin)
        need(
            len(writes) == 2
            and all(
                s.lstrip().upper().startswith("INSERT INTO PROCUREMENT_TENDERS")
                for s in writes
            )
        )
        old = pilot.read(case.grant / PRIOR_CREATE_FILE)
        bad = pilot.write_json(
            case.grant / PRIOR_CREATE_FILE, dict(old, notice_version=True)
        )
        bad_pin = pilot.write_json(grant, dict(lookup, prior_create_grant_sha256=bad))
        with Session(engine) as session, pytest.raises(HTTPException) as err:
            observe_archived_eis_singleton(
                session,
                fixture.ALPHA_TOKEN,
                EisIntakePins(case.grant, bad_pin, case.held),
            )
        need(err.value.status_code == 503 and len(writes) == 2)
    finally:
        case.doCleanups()
        engine.dispose()


def test_no_default_database_url_is_inherited(monkeypatch):
    monkeypatch.delenv("TA_EIS_SYNTHETIC_PG_URL", raising=False)
    monkeypatch.setenv(
        "AI_CORP_DATABASE_URL", "postgresql+psycopg://unused@127.0.0.1/unused"
    )
    with (
        patch(
            __name__ + ".create_engine",
            side_effect=AssertionError("unexpected connection"),
        ),
        pytest.raises(pytest.skip.Exception),
    ):
        fixture_engine()


def test_invalid_fixture_identity_refuses_before_engine(monkeypatch):
    monkeypatch.setenv(
        "TA_EIS_SYNTHETIC_PG_URL", "postgresql+psycopg://unused@127.0.0.1/unused"
    )
    monkeypatch.setenv("TA_EIS_SYNTHETIC_PG_ID", "not-exact")
    with (
        patch(
            __name__ + ".create_engine",
            side_effect=AssertionError("unexpected connection"),
        ),
        pytest.raises(RuntimeError, match="synthetic PG proof"),
    ):
        fixture_engine()


@pytest.mark.parametrize("variable", ["PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE"])
def test_libpq_environment_redirect_denied_before_docker_or_db(monkeypatch, variable):
    monkeypatch.setenv(
        "TA_EIS_SYNTHETIC_PG_URL", "postgresql+psycopg://unused@127.0.0.1/unused"
    )
    monkeypatch.setenv(variable, "fixture-invalid")
    with (
        patch(
            __name__ + ".create_engine",
            side_effect=AssertionError("unexpected connection"),
        ),
        patch(
            __name__ + ".subprocess.run",
            side_effect=AssertionError("unexpected Docker"),
        ),
        pytest.raises(RuntimeError, match="synthetic PG proof"),
    ):
        fixture_engine()


@pytest.mark.parametrize(
    "mounts,tmpfs",
    [
        ([], {}),
        (
            [{"Type": "volume", "Destination": "/var/lib/postgresql"}],
            {"/var/lib/postgresql": ""},
        ),
        ([], {"/tmp": ""}),
    ],
)
def test_empty_or_wrong_db_mount_denied_before_engine(monkeypatch, mounts, tmpfs):
    from types import SimpleNamespace

    for key in os.environ.copy():
        if key.startswith("PG") or key in ("DOCKER_HOST", "DOCKER_CONTEXT"):
            monkeypatch.delenv(key)
    suffix = "1" * 16
    label = "ta-eis-pg-" + suffix
    username = "ta_eis_" + suffix
    cid = "a" * 64
    image = "sha256:" + "b" * 64
    monkeypatch.setenv(
        "TA_EIS_SYNTHETIC_PG_URL",
        f"postgresql+psycopg://{username}:synthetic@127.0.0.1:15432/{username}",
    )
    monkeypatch.setenv("TA_EIS_SYNTHETIC_PG_ID", cid)
    monkeypatch.setenv("TA_EIS_SYNTHETIC_PG_IMAGE", image)
    monkeypatch.setenv("TA_EIS_SYNTHETIC_PG_LABEL", label)
    items = [
        cid,
        image,
        {"org.arvectum.ta-eis-test": label},
        True,
        {"5432/tcp": [{"HostIp": "127.0.0.1", "HostPort": "15432"}]},
        mounts,
        tmpfs,
    ]
    response = " ".join(json.dumps(item) for item in items).encode()
    with (
        patch(
            __name__ + ".subprocess.run",
            side_effect=[
                SimpleNamespace(stdout=b"unix:///synthetic/socket\n"),
                SimpleNamespace(stdout=response),
            ],
        ),
        patch(
            __name__ + ".create_engine",
            side_effect=AssertionError("unexpected connection"),
        ),
        pytest.raises(RuntimeError, match="synthetic PG proof"),
    ):
        fixture_engine()
