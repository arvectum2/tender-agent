import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from scripts.research.capture_gpb_history_partitions import Count, bounds, source_url


def test_month_bounds_and_exact_query():
    a,b = bounds("2024-02")
    assert a.day == 1 and b.day == 29
    q = parse_qs(urlsplit(source_url("2024-02",2)).query)
    assert q["procedure[accepted_from]"] == ["01.02.2024"]
    assert q["procedure[accepted_to]"] == ["29.02.2024"]
    assert q["procedure[section][0]"] == ["geh_group"]


def test_reported_count():
    p=Count()
    p.feed("<div>1 234 предложения</div>")
    assert p.values == {1234}


def test_explicit_auction_date_is_separate(monkeypatch):
    from scripts.research.capture_gpb_history_partitions import archive_rows

    original = "12 января 2024, 15:00 Z Дата торгов 26 января 2024, 07:00 Z"
    monkeypatch.setattr("scripts.research.capture_gpb_history_partitions.parse_list",
                        lambda raw, url: [{"deadline_raw": original}])
    r = archive_rows(b"", "test")[0]
    assert r["deadline_raw"] == "12 января 2024, 15:00 Z"
    assert r["auction_date_raw"] == "26 января 2024, 07:00 Z"
    assert r["deadline_raw_original"] == original


def test_filter_day_is_moscow_calendar_not_utc():
    from scripts.research.capture_gpb_history_partitions import deadline_calendar_date

    assert str(deadline_calendar_date("31 января 2024, 20:59 Z")) == "2024-01-31"
    assert str(deadline_calendar_date("31 января 2024, 21:00 Z")) == "2024-02-01"


@pytest.mark.parametrize("page,size,last", [(1, 1, 2), (2, 20, 2), (1, 20, 3)])
def test_month_rejects_inconsistent_page_shape(monkeypatch, page, size, last):
    from scripts.research import capture_gpb_history_partitions as capture

    monkeypatch.setattr(capture, "archive_rows", lambda *args: [
        {"external_id": str(i), "deadline_raw": "15 января 2024, 12:00 Z"}
        for i in range(size)
    ])
    monkeypatch.setattr(capture, "page_markers", lambda raw: (page, last))
    with pytest.raises(ValueError, match="pagination"):
        capture.inspect("21 предложение".encode(), "2024-01", page)


@pytest.mark.parametrize("page,size", [(1, 20), (2, 1)])
def test_month_accepts_exact_page_shape(monkeypatch, page, size):
    from scripts.research import capture_gpb_history_partitions as capture

    monkeypatch.setattr(capture, "archive_rows", lambda *args: [
        {"external_id": str(i), "deadline_raw": "15 января 2024, 12:00 Z"}
        for i in range(size)
    ])
    monkeypatch.setattr(capture, "page_markers", lambda raw: (page, 2))
    assert len(capture.inspect("21 предложение".encode(), "2024-01", page)["ids"]) == size


def _month_fixture(root, monkeypatch):
    from scripts.research import prepare_gpb_history_import as replay
    from scripts.research import repair_gpb_month as repair

    month = "2024-01"

    def scope(raw, month, page):
        return {"reported_total": 21, "exposed_pages": 2, "expected_pages": 2,
                "ids": json.loads(raw)}

    def write(folder, page, ids, invalid_url=False):
        folder.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(ids).encode()
        digest = hashlib.sha256(raw).hexdigest()
        name = f"p{page:04d}-{digest}.html"
        (folder / name).write_bytes(raw)
        receipt = {"month": month, "page": page,
                   "url": "https://invalid.example/" if invalid_url else source_url(month, page),
                   "file": name, "sha256": digest, "observed_at": "2026-01-01T00:00:00+00:00",
                   "scope": scope(raw, month, page)}
        (folder / f"p{page:04d}.json").write_text(json.dumps(receipt))
        return receipt

    write(root / month, 1, [str(i) for i in range(20)])
    write(root / month, 2, ["19"])
    (root / "state.json").write_text(json.dumps({month: {
        "status": "review", "expected_pages": 2, "pages": 2, "source_count": 21}}))
    monkeypatch.setattr(repair, "inspect", scope)
    monkeypatch.setattr(replay, "inspect", scope)
    monkeypatch.setattr(replay, "archive_rows", lambda raw, url: [
        {"external_id": i} for i in json.loads(raw)])
    monkeypatch.setattr(replay, "normalize", lambda entry: entry["observation"])
    return repair, replay, write


def test_month_repair_rejects_wrong_receipt_before_complete(tmp_path, monkeypatch):
    repair, _, write = _month_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(repair, "capture", lambda folder, month, page: write(
        folder, page, [str(i) for i in range(20)] if page == 1 else ["20"],
        invalid_url=page == 1))
    with pytest.raises(ValueError):
        repair.repair(tmp_path, "2024-01", "v1")
    state = tmp_path / "repair-2024-01-complete-v1" / "state.json"
    assert not state.exists() or json.loads(state.read_text())["2024-01"]["status"] != "verified_complete"


def test_month_repair_publishes_complete_only_after_replay(tmp_path, monkeypatch):
    repair, replay, write = _month_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(repair, "capture", lambda folder, month, page: write(
        folder, page, [str(i) for i in range(20)] if page == 1 else ["20"]))

    def broken_rows(raw, url):
        raise ValueError("late replay failure")

    monkeypatch.setattr(replay, "archive_rows", broken_rows)
    with pytest.raises(ValueError, match="late replay failure"):
        repair.repair(tmp_path, "2024-01", "v1")
    state = tmp_path / "repair-2024-01-complete-v1" / "state.json"
    assert not state.exists() or json.loads(state.read_text())["2024-01"]["status"] != "verified_complete"


def test_month_repair_valid_replay(tmp_path, monkeypatch):
    repair, replay, write = _month_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(repair, "capture", lambda folder, month, page: write(
        folder, page, [str(i) for i in range(20)] if page == 1 else ["20"]))
    output = repair.repair(tmp_path, "2024-01", "v1")
    assert json.loads((output / "state.json").read_text())["2024-01"]["status"] == "verified_complete"
    assert len(replay.prepare(output, ["2024-01"])["accepted"]) == 21
