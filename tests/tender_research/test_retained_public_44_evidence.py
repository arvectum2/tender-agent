"""Synthetic pipeline regressions for immutable 44-FZ source evidence."""
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.modules.daily_tender_run.eis_archived_deadline import verify_archived_deadline
from src.shared.db.base import Base
from src.tender_research.config import TenderResearchConfig
from src.tender_research.models import ProcurementRawArtifact
from src.tender_research.pipeline import TenderResearchPipeline
from src.tender_research.repository import TenderRepository

REG = "0000000000000000001"
URL = f"https://zakupki.gov.ru/epz/order/notice/zk20/view/common-info.html?regNumber={REG}"
KIND = "public_detail_common_info"


def page(clock):
    return (
        f"<html><div>Извещение №{REG}</div>"
        '<span class="section__title">Дата и время окончания срока подачи заявок</span>'
        f'<span class="section__info">30.11.2026 {clock} '
        "<span class='timeZoneName'>(МСК)</span></span></html>"
    )


@pytest.fixture
def archive(tmp_path):
    with Session(create_engine("sqlite+pysqlite:///:memory:")) as session:
        Base.metadata.create_all(session.get_bind())
        repo = TenderRepository(session)
        tender = repo.upsert_tender({"source": "eis", "external_id": REG,
                                     "registry_number": REG, "title": "Synthetic 44", "law_type": "44fz"})
        pipe = TenderResearchPipeline(session, config=TenderResearchConfig(data_dir=str(tmp_path)))
        detail = SimpleNamespace(law_type="44fz", registry_number=REG, card_url=URL, source_url=URL,
                                 common_info_html=page("09:00"), documents_html="<html>edition one</html>")
        yield session, repo, tender, pipe, detail, tmp_path / "tenders" / "eis"


def test_distinct_44_editions_and_retry_preserve_all_raw_bytes(archive):
    session, _, tender, pipe, detail, root = archive
    pipe._save_public_detail_artifacts(tender, detail)
    first = {a.artifact_type: (a.sha256, Path(a.local_path), Path(a.local_path).read_bytes())
             for a in session.scalars(select(ProcurementRawArtifact)).all()}
    detail.common_info_html, detail.documents_html = page("10:00"), "<html>edition two</html>"
    pipe._save_public_detail_artifacts(tender, detail)
    pipe._save_public_detail_artifacts(tender, detail)
    all_rows = session.scalars(select(ProcurementRawArtifact)).all()
    assert len(all_rows) == 4
    assert len({a.local_path for a in all_rows}) == 4
    assert all(p.read_bytes() == b and sha256(b).hexdigest() == h for h,p,b in first.values())
    deadlines = set()
    for a in all_rows:
        assert Path(a.local_path).name == f"{a.artifact_type}-{a.sha256}.html"
        assert sha256(Path(a.local_path).read_bytes()).hexdigest() == a.sha256
        if a.artifact_type == KIND:
            row = {k: getattr(a, k) for k in ("artifact_type", "source", "sha256",
                                               "size_bytes", "local_path", "raw_meta")}
            row.update(registry_number=REG, law_type="44fz",
                       created_at=datetime(2026, 11, 24, 11, tzinfo=UTC))
            info = verify_archived_deadline(root, REG, row, now=datetime(2026, 11, 24, 13, tzinfo=UTC))
            assert info.current_revision_verified is False
            deadlines.add(info.archived_deadline_utc.hour)
    assert deadlines == {6, 7}
    assert not (root / REG / "raw" / (KIND + ".html")).exists()


@pytest.mark.parametrize("damage", [False, True])
def test_old_44_fixed_filename_verified_or_refused_but_never_rewritten(archive, damage):
    session, repo, tender, pipe, detail, root = archive
    detail.documents_html = None
    old = root / REG / "raw" / (KIND + ".html")
    old.parent.mkdir(parents=True)
    expected = detail.common_info_html.encode()
    content = b"historic mismatch" if damage else expected
    old.write_bytes(content)
    meta = {"registry_number": REG, "source_url": URL, "card_url": URL}
    repo.upsert_artifact({"tender_id": tender.id, "artifact_type": KIND,
                          "source": "external_public_44fz", "local_path": str(old),
                          "sha256": sha256(expected).hexdigest(), "size_bytes": len(expected),
                          "content_type":"text/html", "raw_meta": meta})
    if damage:
        with pytest.raises(ValueError, match="evidence changed"):
            pipe._save_public_detail_artifacts(tender, detail)
    else:
        pipe._save_public_detail_artifacts(tender, detail)
    assert old.read_bytes() == content
    assert set(old.parent.iterdir()) == {old}
    detail.common_info_html = page("10:00")
    pipe._save_public_detail_artifacts(tender, detail)
    assert old.read_bytes() == content
    assert len(session.scalars(select(ProcurementRawArtifact)).all()) == 2
