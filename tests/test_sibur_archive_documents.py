from scripts.research.run_sibur_archive_documents import ALLOWED, captures


def test_supported_archive_formats():
    assert {".docx",".xlsx",".pdf",".pptx"} <= ALLOWED
    assert ".exe" not in ALLOWED and ".rar" not in ALLOWED


def test_review_receipt_excluded(tmp_path):
    import json

    (tmp_path/("a"*64+".json")).write_text(json.dumps({"status":"review"}))
    assert captures(tmp_path,{})==[]


def test_requested_priority_must_match_committed_source_pair():
    from scripts.research.run_sibur_archive_documents import acquisition_order
    a='https://www.sibur.ru/a.xlsx';b='https://www.sibur.ru/b.pdf';c='https://www.sibur.ru/c.docx';bad='https://unverified.example/a.xlsx'
    refs={a:[{'external_id':'A'}],b:[{'external_id':'B'}],c:[{'external_id':'C'}]}
    request=[{'url':b,'ids':['B'],'p0':True},{'url':c,'ids':['WRONG'],'p0':True},{'url':bad,'ids':['A'],'p0':True}]
    assert acquisition_order(refs,{'A'},request)==[b,a,c]


def test_larger_archive_batch_remains_bounded_and_sequential(tmp_path, monkeypatch):
    import pytest
    from scripts.research import run_sibur_archive_documents as m
    assert m.ARCHIVE_BATCH_SIZE == m.ARCHIVE_BATCH_MAX == 100
    calls = []
    monkeypatch.setattr(m, "fetch", lambda opener, url: (calls.append(url) or b"fake", "application/pdf"))
    monkeypatch.setattr(m, "type_matches", lambda *a: True)
    delays = []
    monkeypatch.setattr(m.time, "sleep", delays.append)
    refs = {f"https://www.sibur.ru/{i}.pdf": [{"external_id": str(i)}] for i in range(101)}
    assert m.acquire(tmp_path, refs, set(), 100) == 100
    assert len(calls) == len(set(calls)) == 100
    assert delays == [1.5] * 100
    assert m.acquire(tmp_path, refs, set(), 100) == 1
    with pytest.raises(ValueError, match="bounded"):
        m.acquire(tmp_path, refs, set(), 101)
    (tmp_path / "STOP").touch()
    assert m.acquire(tmp_path, {**refs, "https://www.sibur.ru/new.pdf": [{"external_id": "new"}]}, set(), 100) == 0
