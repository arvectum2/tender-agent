"""Synthetic transport-stop regressions for the retained research capture paths."""
import hashlib
import json
import sys
from urllib.error import HTTPError

import pytest

CODES = [401, 402, 403, 429, 503, 404]


def failed(code):
    return HTTPError("https://synthetic.invalid", code, "synthetic response", {}, None)


@pytest.mark.parametrize("code", CODES)
def test_document_batch_retains_receipt_and_stops(tmp_path, monkeypatch, code):
    from scripts.research import acquire_gpb_documents as m

    rows = [{"external_id": f"etp:{i}", "document_url": f"https://synthetic.invalid/{i}",
             "original_filename": "test.pdf"} for i in (1, 2, 3)]
    monkeypatch.setattr(sys, "argv", ["test", "--root", str(tmp_path)])
    monkeypatch.setattr(m, "references", lambda _: rows)
    monkeypatch.setattr(m.time, "sleep", lambda _: None)
    calls = []

    def capture(root, row):
        calls.append(row["external_id"])
        if row == rows[1]:
            raise failed(code)
        return row | {"capture_status": "captured"}

    monkeypatch.setattr(m, "capture", capture)
    if code != 404:
        with pytest.raises((HTTPError, RuntimeError)):
            m.main()
    else:
        m.main()
    expected = 3 if code == 404 else 2
    assert len(calls) == expected
    saved = json.loads((tmp_path / "document-pilot-receipts.json").read_text())
    assert len(saved) == expected and saved[0]["capture_status"] == "captured"
    assert saved[1]["capture_status"] == "review" and saved[1]["http_status"] == code


@pytest.mark.parametrize("code", CODES)
def test_detail_batch_retains_review_and_stops(tmp_path, monkeypatch, code):
    from scripts.research import capture_gpb_priority_details as m

    rows = [{"external_id": f"etp:{i}"} for i in (1, 2, 3)]
    (tmp_path / "geh-metadata-priority-history400.json").write_text(json.dumps(
        [r | {"stage": "completed"} for r in rows]))
    (tmp_path / "geh-verified-db-input-history400.json").write_text(json.dumps(
        {"accepted": [{"observation": r} for r in rows]}))
    monkeypatch.setattr(sys, "argv", ["test", "--root", str(tmp_path), "--stage", "completed"])
    calls = []

    def capture(root, row):
        calls.append(row["external_id"])
        if row == rows[1]:
            raise failed(code)
        return row | {"status": 200, "fields": {}, "published_document_links": []}

    monkeypatch.setattr(m, "capture", capture)
    if code != 404:
        with pytest.raises((HTTPError, RuntimeError)):
            m.main()
    else:
        m.main()
    expected = 3 if code == 404 else 2
    assert len(calls) == expected
    out = tmp_path / "historical-priority-details"
    assert len(json.loads((out / "receipts.json").read_text())) == expected - 1
    assert json.loads((out / "detail-review.json").read_text())["etp:2"]["http_status"] == code


def page_receipt(root, page, url, prefix):
    name = f"{prefix}_p{page}"
    raw = (f'<ul class="paginationSwitcher"><li class="active paginationSwitcher__item">'
           f'<span>{page}</span></li><li><span>4</span></li></ul>').encode()
    (root / f"{name}.html").write_bytes(raw)
    return {"name": name, "url": url, "sha256": hashlib.sha256(raw).hexdigest(),
            "rows": 1, "current_page": page, "advertised_last_page": 4}


@pytest.mark.parametrize("code", CODES)
def test_list_batch_retains_review_and_stops(tmp_path, monkeypatch, code):
    from scripts.research import capture_gpb_geh_pages as m
    from scripts.research.run_geh_fresh_cycle import URL

    manifest = tmp_path / "gpb-geh-section-receipts.json"
    manifest.write_text(json.dumps([page_receipt(tmp_path, 1, URL, "geh_active")]))
    monkeypatch.setattr(sys, "argv", ["test", "--output", str(tmp_path),
                                    "--stage", "accepting", "--start", "2", "--end", "4"])
    calls = []

    def capture(root, base, page, prefix):
        calls.append(page)
        if page == 3:
            raise failed(code)
        return page_receipt(root, page, base, prefix)

    monkeypatch.setattr(m, "capture", capture)
    if code != 404:
        with pytest.raises((HTTPError, RuntimeError)):
            m.main()
    else:
        m.main()
    assert calls == ([2, 3, 4] if code == 404 else [2, 3])
    assert len(json.loads(manifest.read_text())) == (3 if code == 404 else 2)
    review = [json.loads(line) for line in (tmp_path / "gpb-geh-capture-review.jsonl").read_text().splitlines()]
    assert review[-1]["page"] == 3 and review[-1]["http_status"] == code


@pytest.mark.parametrize("code", CODES)
def test_mos_detail_batch_retains_review_and_stops(tmp_path, monkeypatch, code):
    from scripts.research import capture_mos_public_auctions as m

    monkeypatch.setattr(sys, "argv", ["test", "--root", str(tmp_path)])
    monkeypatch.setattr(m.time, "sleep", lambda _: None)
    monkeypatch.setattr(m, "list_row", lambda r: {"external_id": str(r["auctionId"]), "state": "finished"})
    monkeypatch.setattr(m, "detail_row", lambda d, r: r | {"items": [], "initial_position_sum_matches": True})
    calls = []

    def fetch(root, url, prefix):
        if prefix == "list":
            return {"items": [{"auctionId": i} for i in (1, 2, 3)]}, {"status": 200}
        calls.append(prefix)
        if prefix == "auction-2":
            raise failed(code)
        return {}, {"status": 200}

    monkeypatch.setattr(m, "fetch", fetch)
    if code != 404:
        with pytest.raises((HTTPError, RuntimeError)):
            m.main()
    else:
        m.main()
    expected = 3 if code == 404 else 2
    assert len(calls) == expected
    assert len((tmp_path / "observations.jsonl").read_text().splitlines()) == expected - 1
    review = json.loads((tmp_path / "review.jsonl").read_text())
    assert review["http_status"] == code


@pytest.mark.parametrize("code", CODES)
def test_fresh_cycle_does_not_admit_or_continue_after_block(tmp_path, monkeypatch, code):
    from scripts.research import run_geh_fresh_cycle as m

    root = tmp_path / "cycle"
    calls = []

    def capture(folder, url, page, prefix):
        calls.append(page)
        if page == 2:
            raise failed(code)
        return page_receipt(folder, page, url, prefix)

    monkeypatch.setattr(m, "capture", capture)
    monkeypatch.setattr(m, "plan_for", lambda _: pytest.fail("incomplete source reached admission"))
    with pytest.raises(ValueError, match="gaps"):
        m.cycle(root, importer=False)
    assert calls == ([1, 2, 3, 4] if code == 404 else [1, 2])
    result = json.loads((root / "capture-status.json").read_text())
    assert not result["complete"] and result["failed"][0]["http_status"] == code
    assert json.loads((root / "cycle-status.json").read_text())["status"] == "blocked"
