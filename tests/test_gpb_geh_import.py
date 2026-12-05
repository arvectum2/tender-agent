from datetime import UTC, datetime
from decimal import Decimal

import pytest

from scripts.research.import_gpb_geh_snapshots import (
    normalize,
    parse_date,
    price_for,
    stage_for,
)

URL = "https://etpgpb.ru/procedures/?procedure%5Bsection%5D%5B0%5D=geh_group&procedure%5Bstage%5D%5B0%5D=completed"


def test_russian_utc_and_price():
    assert parse_date("13 ноября 2026, 07:00 Z").tzinfo == UTC
    assert price_for("4 080 764,40 ₽") == Decimal("4080764.40")
    assert price_for("Цена не указана") is None
    with pytest.raises(ValueError):
        parse_date("13 ноября 2026, 07:00")


def test_source_stage_scope():
    assert stage_for(URL) == "completed"
    with pytest.raises(ValueError):
        stage_for(URL.replace("geh_group", "other"))


def test_never_treat_future_deadline_as_completed():
    row = {"source_url": URL, "published_raw": "9 ноября 2025, 12:30 Z",
           "deadline_raw": "16 ноября 2026, 05:30 Z"}
    with pytest.raises(ValueError, match="stage/date"):
        normalize({"observation": row, "observed_at": datetime(2025, 11, 14, tzinfo=UTC).isoformat()})


def test_official_single_decimal_rubles_normalize_without_rounding():
    for value, expected in (("301,6 ₽", "301.6"), ("6435,5 ₽", "6435.5"), ("9727,6 ₽", "9727.6")):
        assert price_for(value) == Decimal(expected)
    for value in ("301, ₽", "301,625 ₽", "-301,5 ₽", "1.5 ₽", " ₽"):
        with pytest.raises(ValueError, match="unexpected price"):
            price_for(value)


def _verified_card(number="-"):
    return {"source": "etp_gpb", "external_id": "etp:1123151",
            "number_raw": number,
            "title": "КО №2658/КО - Поставка оборудования для модернизации ПТК АСУ ТП",
            "source_url": URL, "source_sha256": "a" * 64,
            "verification": "PUBLIC_LIST_OBSERVATION_ONLY",
            "published_raw": "27 мая 2025, 14:20 Z",
            "deadline_raw": "04 июня 2025, 07:00 Z",
            "price_raw": "84 182 720,76 ₽",
            "detail_url": "https://etpgpb.ru/procedures/etp/1123151-audited/"}


def test_numberless_etp_preserves_unknown_purchase_number_as_null():
    row = normalize({"observation": _verified_card(),
                     "observed_at": datetime(2026, 11, 23, tzinfo=UTC).isoformat()})
    assert row["external_id"] == "etp:1123151"
    assert row["purchase_number"] is None
    assert row["raw_payload"]["observation"]["number_raw"] == "-"
    assert row["nmck_amount"] == 84182720.76


def test_source_publication_after_deadline_must_remain_review():
    card = _verified_card(number="№ 1123151")
    card["published_raw"] = "21 октября 2026, 04:28 Z"
    card["deadline_raw"] = "15 сентября 2026, 01:00 Z"
    with pytest.raises(ValueError, match="inconsistent source dates"):
        normalize({"observation": card, "observed_at":
                   datetime(2026, 11, 23, tzinfo=UTC).isoformat()})

@pytest.mark.parametrize("change",[
    {"external_id":"etp:43","detail_url":"https://etpgpb.ru/procedures/etp/42-test/"},
    {"detail_url":"https://example.invalid/procedures/etp/1123151-audited/"},
    {"number_raw":"№"},
    {"number_raw":"№   "},
    {"external_id":"price_request:1123151"},
    {"detail_url":"https://etpgpb.ru.example.invalid/procedures/etp/1123151-audited/"},
    {"external_id":"gos:77a2fcac-8193-42e4-b561-f6cc11b680e8","detail_url":"https://gos.etpgpb.ru/front/procedure/view/77a2fcac-8193-42e4-b561-f6cc11b680e8/","number_raw":"-"},
])
def test_normalize_rejects_unverified_detail_identity(change):
    with pytest.raises(ValueError,match="identity|number"):
        normalize({"observation":_verified_card("№ 123")|change,
                   "observed_at":"2026-11-23T00:00:00+00:00"})


@pytest.mark.parametrize("source_id,detail",[
    ("etp:1123151","https://etpgpb.ru/procedures/etp/1123151-audited/"),
    ("price_request:123","https://etpgpb.ru/procedures/price_request/123-test/"),
    ("gos:77a2fcac-8193-42e4-b561-f6cc11b680e8","https://gos.etpgpb.ru/front/procedure/view/77a2fcac-8193-42e4-b561-f6cc11b680e8"),
])
def test_normalize_preserves_supported_identity(source_id,detail):
    row=normalize({"observation":_verified_card("№ 123")|{"external_id":source_id,"detail_url":detail},
                   "observed_at":"2026-11-23T00:00:00+00:00"})
    assert row["external_id"]==source_id and row["purchase_number"]=="123"

@pytest.mark.parametrize("variant",["valid","replayed_page","wrong_url","wrong_last","wrong_name","duplicate","bool_page"])
def test_replay_binds_pagination_to_html(tmp_path,variant):
    import hashlib
    import json

    from scripts.research.import_gpb_geh_snapshots import replay
    from src.modules.tender_connectors.etp_gpb.parser import parse_list
    from tests.test_gpb_public_list_parser import sample

    receipts=[]
    for page in (1,2):
        marker=1 if variant=="replayed_page" and page==2 else page
        def active(n, current=marker):
            return "active " if n==current else ""
        paginator='<ul class="paginationSwitcher">'+ "".join(
            f'<li class="{active(n)}paginationSwitcher__item"><span>{n}</span></li>'
            for n in (1,2))+'</ul>'
        raw=sample().replace(b"123",str(123+page).encode())+paginator.encode()
        url=URL+"&per=20&page="+str(1 if variant=="wrong_url" and page==2 else page)
        name=f"geh_hist_p{page}"
        if variant=="wrong_name" and page==2:
            name="geh_active_p2"
        (tmp_path/(name+".html")).write_bytes(raw)
        receipts.append({"name":name,"url":url,"status":200,
            "sha256":hashlib.sha256(raw).hexdigest(),"rows":1,
            "ids":[r["external_id"] for r in parse_list(raw,url)],
            "advertised_last_page":3 if variant=="wrong_last" and page==2 else 2,
            "current_page":True if variant=="bool_page" and page==1 else page,
            "observed_at":"2026-11-23T00:00:00+00:00"})
    if variant=="duplicate":
        receipts.append(receipts[0])
    (tmp_path/"gpb-geh-section-receipts.json").write_text(json.dumps(receipts))
    if variant=="valid":
        assert len(replay(tmp_path))==2
    else:
        with pytest.raises(ValueError,match="pagination"):
            replay(tmp_path)

@pytest.mark.parametrize("html", [
    '<li class="active paginationSwitcher__item"><span>2</span></li><ul class="paginationSwitcher"><li><span>2</span></li></ul>',
    '<ul class="paginationSwitcher"><li class="active paginationSwitcher__item"><span>1</span></li><li class="active paginationSwitcher__item"><span>2</span></li></ul>',
    '<ul class="paginationSwitcher"><li class="active paginationSwitcher__item"><span>1</span></li></ul><ul class="paginationSwitcher"><li class="active paginationSwitcher__item"><span>2</span></li></ul>',
])
def test_page_markers_require_unique_bound_current(html):
    from scripts.research.capture_gpb_geh_pages import page_markers
    with pytest.raises(ValueError,match="paginat"):
        page_markers(html.encode())


def test_page_markers_valid_unique_current():
    from scripts.research.capture_gpb_geh_pages import page_markers
    raw=b'<ul class="paginationSwitcher"><li><span>1</span></li><li class="active paginationSwitcher__item"><span>2</span></li><li><span>3</span></li></ul>'
    assert page_markers(raw)==(2,3)
