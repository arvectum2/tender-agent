"""Archive projections cannot establish their own provenance."""
from copy import deepcopy

import pytest

from scripts.research.import_sibur_archive import apply
from scripts.research.import_sibur_public_snapshot import build_rows
from scripts.research.run_sibur_archive_import import prepare
from tests.test_sibur_archive_parser import archive_source_fixture


@pytest.fixture
def retained(tmp_path):
    folder = tmp_path / "107"
    folder.mkdir()
    original, _ = archive_source_fixture(folder)
    return tmp_path, original, prepare(tmp_path, "107", [1])


@pytest.mark.parametrize("change", [
    {"title": "altered title"},
    {"source_sha256": "b" * 64},
    {"documentation_urls": ["https://www.sibur.ru/upload/tmp/example/other.pdf"]},
    {"source_row": "9"},
])
def test_archive_projection_without_proof_rejected(retained, change):
    _, _, payload = retained
    groups = deepcopy(payload["groups"])
    groups[0]["observations"][0].update(change)
    with pytest.raises(ValueError):
        build_rows(groups, archive=True)


def test_apply_refuses_projection_without_originals_before_db(retained):
    _, _, payload = retained
    with pytest.raises(ValueError):
        apply(None, payload)


@pytest.mark.parametrize("change", [
    {"title": "altered title"},
    {"source_sha256": "b" * 64},
    {"documentation_urls": ["https://www.sibur.ru/upload/tmp/example/other.pdf"]},
    {"source_row": "9"},
    {"unverified_document_links": False},
])
def test_tampering_with_originals_present_still_rejected(retained, change):
    from scripts.research.run_sibur_archive_import import prepare_with_originals

    root, _, _ = retained
    payload, originals = prepare_with_originals(root, "107", [1])
    payload["groups"][0]["observations"][0].update(change)
    with pytest.raises(ValueError, match="projection"):
        apply(None, payload, originals)


def test_legacy_projection_and_delivered_parser_match(retained, monkeypatch):
    import io
    import sys
    import types
    from pathlib import Path

    from scripts.research.run_sibur_archive_import import (
        db_code,
        import_wire,
        prepare_with_originals,
    )

    root, _, legacy = retained
    payload, originals = prepare_with_originals(root, "107", [1])
    assert payload == legacy
    rows = build_rows(payload["groups"], archive=True, archive_payload=payload, originals=originals)
    assert len(rows) == 1 and "PRIVATE" not in str(rows)
    module = types.ModuleType("synthetic_archive_importer")
    monkeypatch.setitem(sys.modules, module.__name__, module)
    exec(compile(db_code(Path.cwd()), "<candidate>", "exec"), module.__dict__)  # noqa: S102 - local code, no main execution
    envelope = module.read_archive_import_wire(io.BytesIO(import_wire(payload, originals)))
    assert module.verify_archive_projection(payload=envelope["projection"], originals=envelope["originals"]) == payload
    delivered = module.build_rows(payload["groups"], archive=True, archive_payload=payload, originals=originals)
    assert delivered[0]["content_hash"] == rows[0]["content_hash"]
    envelope["projection"]["older_rows"] = False
    with pytest.raises(ValueError, match="projection"):
        module.apply(None, envelope["projection"], envelope["originals"])


@pytest.mark.parametrize("damage", ["raw", "duplicate_page", "missing_group", "older_bool", "receipt_count"])
def test_complete_batch_and_byte_identity(retained, damage):
    import base64

    from scripts.research.run_sibur_archive_import import prepare_with_originals

    root, _, _ = retained
    payload, originals = prepare_with_originals(root, "107", [1])
    if damage == "raw":
        originals[0]["raw_b64"] = base64.b64encode(base64.b64decode(originals[0]["raw_b64"]) + b" ").decode()
    elif damage == "duplicate_page":
        originals.append(deepcopy(originals[0]))
    elif damage == "missing_group":
        payload["groups"].clear()
    elif damage == "older_bool":
        payload["older_rows"] = False
    else:
        originals[0]["receipt"]["rows"] = True
    with pytest.raises(ValueError):
        apply(None, payload, originals)


def test_wire_limits_and_duplicate_keys(monkeypatch):
    import io

    from src.modules.tender_connectors.sibur import archive_parser as m

    monkeypatch.setattr(m, "MAX_IMPORT_WIRE", 80)
    with pytest.raises(ValueError, match="wire bounds"):
        m.read_archive_import_wire(io.BytesIO(b"x" * 81))
    with pytest.raises(ValueError, match="duplicate"):
        m.read_archive_import_wire(io.BytesIO(b'{"projection":{},"projection":{},"originals":[]}'))


def test_raw_batch_limit(retained, monkeypatch):
    from scripts.research.run_sibur_archive_import import prepare_with_originals
    from src.modules.tender_connectors.sibur import archive_parser as m

    root, _, _ = retained
    payload, originals = prepare_with_originals(root, "107", [1])
    monkeypatch.setattr(m, "MAX_IMPORT_RAW", 1)
    with pytest.raises(ValueError, match="batch bounds"):
        apply(None, payload, originals)
