import pytest

from scripts.research.import_sibur_public_snapshot import build_rows


def observation():
    return {
        "external_id": "1234567/1", "title": "Test", "subject": "Spec",
        "method": "Request", "published_raw": "14.11.2026", "deadline_raw": "19.11.2026 09:00",
        "organizer": "Buyer", "status_raw": "Open", "category": "Equipment",
        "documentation_label": "Doc", "source": "sibur_public",
        "source_url": "https://www.sibur.ru/ru/procurement/buy/?PAGEN_1=1",
        "source_sha256": "a" * 64, "verification": "PUBLIC_SNAPSHOT_ONLY",
        "source_row": "1", "documentation_urls": [], "unverified_document_links": 0,
    }


def test_import_preserves_source_and_observations():
    first = observation()
    second = {**first, "source_row": "2", "documentation_label": "Other doc"}
    groups = [{"external_id": first["external_id"], "observations": [first, second]}]
    a, b = build_rows(groups)[0], build_rows(groups)[0]
    assert a["source"] == "sibur_public"
    assert a["external_id"] == "1234567/1"
    assert len(a["raw_payload"]["observations"]) == 2
    assert a["content_hash"] == b["content_hash"]
    assert a["application_deadline"] is None
    assert not a["raw_payload"]["deadline_timezone_verified"]


@pytest.mark.parametrize("change", [{"source": "eis"}, {"contact": "x"}, {"external_id": "other"}])
def test_import_rejects_cross_source_or_unknown_fields(change):
    row = {**observation(), **change}
    with pytest.raises(ValueError):
        build_rows([{"external_id": "1234567/1", "observations": [row]}])


def test_archive_scope_explicit_and_default_unchanged(tmp_path):
    from scripts.research.run_sibur_archive_import import prepare_with_originals
    from tests.test_sibur_archive_parser import archive_source_fixture

    folder = tmp_path / "107"
    folder.mkdir()
    archive_source_fixture(folder)
    payload, originals = prepare_with_originals(tmp_path, "107", [1])
    g = payload["groups"]
    with pytest.raises(ValueError):
        build_rows(g)
    result = build_rows(g, archive=True, archive_payload=payload, originals=originals)[0]
    assert result["raw_payload"]["platform_scope"].endswith("award and signed contract not verified")
    g[0]["observations"][0]["source_url"] = g[0]["observations"][0]["source_url"].replace("catNMK=107", "catNMK=999_08")
    with pytest.raises(ValueError):
        build_rows(g, archive=True, archive_payload=payload, originals=originals)


def test_archive_preserves_existing_rows():
    from scripts.research.import_sibur_archive import separate

    rows=[{"external_id":"a","content_hash":"new"},{"external_id":"b","content_hash":"old"},
          {"external_id":"c","content_hash":"fresh"}]
    new,exact,changed=separate(rows,{"a":"old","b":"old"})
    assert new==[rows[2]]
    assert exact==["b"]
    assert changed==[{"external_id":"a","prior_hash":"old","incoming_hash":"new"}]


@pytest.mark.parametrize("change", [
    {"source_sha256": "g" * 64},
    {"source_sha256": True},
    {"source_url": "https://other.invalid/ru/procurement/buy/archive/?PAGEN_1=1&count=12&catMTR=1&catNMK=107"},
    {"source_url": "https://www.sibur.ru/ru/procurement/buy/archive/?PAGEN_1=1&count=12&catMTR=1&catNMK=107&catNMK=107"},
])
def test_archive_projection_keeps_strict_sha_and_source_shape(change):
    row = observation()
    row["source_url"] = "https://www.sibur.ru/ru/procurement/buy/archive/?PAGEN_1=1&count=12&catMTR=1&catNMK=107"
    row.update(change)
    with pytest.raises(ValueError):
        build_rows([{"external_id": row["external_id"], "observations": [row]}], archive=True)
