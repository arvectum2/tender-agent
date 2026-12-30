#!/usr/bin/env bash
# Disposable PG19 migration smoke. Never connects to a host DB or network.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
image=sha256:59233cf1c3caff6d0d2439a502175a687b91d9fe770416b2aaaf142dc58937d0
docker run --rm --pull=never --network=none --read-only --tmpfs /tmp:rw,nosuid,nodev,size=384m -i \
  --mount "type=bind,source=$root/migrations/versions/134_document_edition_links.py,destination=/edition-migration.py,readonly" "$image" sh -s <<'CONTAINER'
set -eu
export PYTHONDONTWRITEBYTECODE=1
pg=/usr/lib/postgresql/19/bin
mkdir /tmp/a2sock
"$pg/initdb" -D /tmp/a2db --no-locale --encoding=UTF8 -A trust >/tmp/init.log
"$pg/pg_ctl" -D /tmp/a2db -l /tmp/pg.log -o "-h '' -k /tmp/a2sock -p 55437" -w start
trap '"$pg/pg_ctl" -D /tmp/a2db -m fast -w stop' EXIT
python - <<'PY'
import importlib.util
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
engine = create_engine("postgresql+psycopg://postgres@/postgres?host=/tmp/a2sock&port=55437")
spec = importlib.util.spec_from_file_location("migration134", "/edition-migration.py")
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

def run(conn, fn):
    with Operations.context(MigrationContext.configure(conn)):
        fn()

with engine.begin() as conn:
    version = conn.exec_driver_sql("SHOW server_version").scalar_one()
    print("native PostgreSQL", version)
    assert 190000 <= int(conn.exec_driver_sql("SHOW server_version_num").scalar_one()) < 200000
    conn.exec_driver_sql("CREATE TABLE procurement_tender_documents (id varchar(36) PRIMARY KEY, tender_id varchar(36), sha256 varchar(64), UNIQUE(tender_id,sha256))")
    conn.exec_driver_sql("CREATE TABLE procurement_raw_artifacts (sha256 varchar(64) UNIQUE NOT NULL)")
    conn.exec_driver_sql("INSERT INTO procurement_tender_documents VALUES ('id1','t1','original'), ('id2','t2','original')")
    conn.exec_driver_sql("INSERT INTO procurement_raw_artifacts VALUES ('page')")
    before = conn.exec_driver_sql("SELECT * FROM procurement_tender_documents ORDER BY id").all()
    run(conn, migration.upgrade)
    assert "procurement_document_edition_links" in inspect(conn).get_table_names()
    assert conn.exec_driver_sql("SELECT * FROM procurement_tender_documents ORDER BY id").all() == before
    run(conn, migration.downgrade)
    assert "procurement_document_edition_links" not in inspect(conn).get_table_names()
    assert conn.exec_driver_sql("SELECT * FROM procurement_tender_documents ORDER BY id").all() == before
    run(conn, migration.upgrade)
    statement = text("INSERT INTO procurement_document_edition_links VALUES (:id,:tender,:edition,:uid,'original',10,'page','receipt','manifest','{}','2026-12-30T12:00:00Z')")
    row = {"id":"l1","tender":"t1","edition":"rev1","uid":"u"}
    conn.execute(statement, row)
    conn.execute(statement, row | {"id":"l2","edition":"rev2"})
    for stmt, args in (
        (statement, row | {"id":"duplicate"}),
        (statement, row | {"id":"cross","tender":"t3"}),
        (text("DELETE FROM procurement_tender_documents WHERE id='id1'"), {}),
        (text("DELETE FROM procurement_raw_artifacts WHERE sha256='page'"), {}),
    ):
        try:
            with conn.begin_nested():
                conn.execute(stmt, args)
        except IntegrityError:
            pass
        else:
            raise AssertionError("constraint not enforced")
    try:
        run(conn, migration.downgrade)
    except RuntimeError as e:
        assert "preserve" in str(e)
    else:
        raise AssertionError("nonempty rollback not blocked")
    assert conn.exec_driver_sql("SELECT COUNT(*) FROM procurement_document_edition_links").scalar_one() == 2
    assert conn.exec_driver_sql("SELECT * FROM procurement_tender_documents ORDER BY id").all() == before
print("PG19 isolated representative predecessor upgrade/full constraints/empty downgrade/nonempty refusal PASS")
engine.dispose()
PY
CONTAINER
