import hashlib
import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from src.modules.daily_tender_run.soap_discovery.active_shortlist import (
    owner_candidate,
    registry_url,
)
from src.modules.daily_tender_run.soap_discovery.full_screen import export_screened
from src.modules.daily_tender_run.soap_discovery.soap_catalog import SliceKey
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    BASE44,
    TYPES223,
)

from .test_soap_projection import run, xml44, xml223

NOW = datetime(2026, 12, 12, 12, tzinfo=UTC)
PROFILE = "arvectum-it"


def approved_row(**values):
    return SimpleNamespace(
        **({"screening": "IN", "cancellation_evidence": ()} | values)
    )


def buyer44(raw, *buyers):
    terms = "".join(
        f'<customerRequirementInfo><customer><fullName xmlns="{BASE44}">{b}</fullName>'
        "</customer></customerRequirementInfo>"
        for b in buyers
    )
    return raw.replace(
        b"<procedureInfo>",
        f"<customerRequirementsInfo>{terms}</customerRequirementsInfo><procedureInfo>".encode(),
    )


def buyer223(raw):
    return raw.replace(
        b"<name>",
        (
            f'<customer><mainInfo xmlns="{TYPES223}"><fullName>Buyer 223</fullName>'
            "</mainInfo></customer><name>"
        ).encode(),
    )


def test_actual_buyer_not_responsible_organization():
    given = buyer44(xml44(), "Buyer 44")
    a = run(given)
    assert a.buyer == "Buyer 44"
    assert '"buyer"' not in a.title
    assert run(buyer44(xml44(), "Buyer 1", "Buyer 2")).buyer is None
    assert run(xml44()).buyer is None
    assert run(given.replace(BASE44.encode(), b"urn:wrong", 1)).buyer is None
    assert run(buyer223(xml223()), "223fz").buyer == "Buyer 223"


def test_naive_223_remains_a_candidate_for_review():
    n = run(buyer223(xml223()), "223fz")
    r = owner_candidate(n, approved_row(), profile_id="arvectum-it-223", now=NOW)
    assert r["state"] == "NEEDS_REVIEW"
    assert r["deadline_utc"] is None
    assert r["review_reasons"] == [
        "METHOD_UNCONFIRMED",
        "PUBLICATION_UNCONFIRMED",
        "DEADLINE_UNCONFIRMED",
    ]
    assert r["official_url"].endswith("regNumber=32612345678")
    assert r["official_live_status"] == r["eligibility"] == "UNVERIFIED"


def test_expired_excluded_exactly_at_deadline_and_known_cancellation():
    n = run(buyer44(xml44(), "Buyer"))
    assert (
        owner_candidate(n, approved_row(), profile_id=PROFILE, now=n.deadline_utc)
        is None
    )
    assert (
        owner_candidate(
            n,
            approved_row(cancellation_evidence=("verified_notice",)),
            profile_id=PROFILE,
            now=NOW,
        )
        is None
    )
    assert (
        owner_candidate(n, approved_row(screening="OUT"), profile_id=PROFILE, now=NOW)
        is None
    )


def test_links_bound_to_document_type():
    n = run(buyer44(xml44(), "Buyer"))
    assert "/ea20/" in registry_url(n)
    assert "/zk20/" in registry_url(replace(n, document_type="epNotificationEZK2020"))
    assert "/ok20/" in registry_url(replace(n, document_type="epNotificationEOK2020"))
    assert registry_url(replace(n, registry="https://example.test")) is None
    assert registry_url(replace(n, document_type="purchaseNotice")) is None


class FixtureQueue:
    def __init__(self, root, by_key):
        self.root = root
        self.by_key = by_key

    def status(self, key):
        return {"status": "VERIFIED" if key in self.by_key else "MISSING"}

    def iter_documents(self, key, **kwargs):
        yield from self.by_key.get(key, ())


def test_old_notice_survives_late_partial_collection_until_deadline(tmp_path):
    n = run(buyer44(xml44(), "Buyer"))
    early = SliceKey("PRIZ", "77", date(2026, 12, 6))
    recent = SliceKey("PRIZ", "77", date(2026, 12, 11))
    q = FixtureQueue(tmp_path / "queue", {early: (n,)})
    out = tmp_path.resolve() / "out"
    report = export_screened(q, (early, recent), (PROFILE,), now=NOW, output=out)
    raw = (out / "active-shortlist.jsonl").read_bytes()
    active = json.loads(raw)
    assert active["buyer"] == "Buyer" and active["state"] == "OBSERVED_CANDIDATE"
    assert (
        active["published_utc"] < "2026-12-08"
        and active["deadline_utc"] > NOW.isoformat()
    )
    assert report["active_shortlist"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert report["profile_coverage"]["profiles"][PROFILE]["counts"] is None
    assert report["active_shortlist"]["observed_counts"][PROFILE]["observed"] == 1
    assert report["active_shortlist"]["current_market_complete"] is False


def test_new_revision_closes_prior_open_instead_of_resurrecting(tmp_path):
    n = run(buyer44(xml44(), "Buyer"))
    early = SliceKey("PRIZ", "77", date(2026, 12, 6))
    recent = SliceKey("PRIZ", "77", date(2026, 12, 9))
    latest = run(
        buyer44(xml44(2, published="2026-12-09T10:00:00+03:00"), "Buyer").replace(
            b"2026-12-20", b"2026-12-11"
        )
    )
    q = FixtureQueue(tmp_path / "queue", {early: (n,), recent: (latest,)})
    out = tmp_path.resolve() / "out"
    report = export_screened(q, (early, recent), (PROFILE,), now=NOW, output=out)
    assert (out / "active-shortlist.jsonl").read_bytes() == b""
    assert report["active_shortlist"]["observed_counts"][PROFILE]["observed"] == 0


def test_revision_conflict_is_not_actionable(tmp_path):
    n = run(buyer44(xml44(), "Buyer"))
    k = SliceKey("PRIZ", "77", date(2026, 12, 6))
    q = FixtureQueue(tmp_path / "queue", {k: (n, replace(n, xml_sha256="b" * 64))})
    out = tmp_path.resolve() / "out"
    report = export_screened(q, (k,), (PROFILE,), now=NOW, output=out)
    assert (out / "active-shortlist.jsonl").read_bytes() == b""
    assert report["profile_coverage"]["profiles"][PROFILE]["counts"] is None


def test_223_procurement_method_is_not_guessed_from_title():
    n = run(buyer223(xml223()), "223fz")
    for method in (
        "Закупка у единственного поставщика",
        "Неконкурентная закупка в электронной форме",
        "Открытые маркетинговые исследования",
        "Запрос ценовой информации",
    ):
        patched = replace(n, purchase_method=method)
        assert (
            owner_candidate(
                patched, approved_row(), profile_id="arvectum-it-223", now=NOW
            )
            is None
        )
    raw = buyer223(xml223()).replace(
        b"<status>",
        "<purchaseCodeName>Запрос котировок в электронной форме</purchaseCodeName><status>".encode(),
    )
    documented = run(raw, "223fz")
    r = owner_candidate(
        documented, approved_row(), profile_id="arvectum-it-223", now=NOW
    )
    assert r["procedure_type_state"] == "COMPETITIVE"
    assert r["review_reasons"] == ["PUBLICATION_UNCONFIRMED", "DEADLINE_UNCONFIRMED"]


def test_owner_timeline_scalar_and_established_223_locator():
    n = run(buyer44(xml44(), "Buyer"))

    def view(q):
        return owner_candidate(q, approved_row(), profile_id=PROFILE, now=NOW)

    assert view(replace(n, published_utc=NOW + timedelta(seconds=1))) is None
    assert view(replace(n, title="x\u202e")) is None
    assert view(replace(n, title="Ж" * 1025)) is None
    assert view(replace(n, title="Ж" * 1024))["title"] == "Ж" * 1024
    missing = view(replace(n, published_utc=None, price_rub=Decimal(0)))
    assert missing["state"] == "NEEDS_REVIEW" and missing["price_rub"] is None
    assert missing["review_reasons"] == ["PUBLICATION_UNCONFIRMED", "PRICE_UNCONFIRMED"]
    later = view(replace(n, published_utc=NOW, deadline_utc=NOW + timedelta(seconds=1)))
    assert later["state"] == "OBSERVED_CANDIDATE"
    invalid = view(
        replace(n, published_utc=NOW, deadline_utc=NOW - timedelta(seconds=1))
    )
    assert invalid is None
    n223 = run(buyer223(xml223()), "223fz")
    assert (
        "/223/purchase/public/purchase/info/common-info.html?regNumber=32612345678"
        in registry_url(n223)
    )


def test_arvectum_owner_ceiling_applies_to_each_law_and_uses_exact_decimal():
    a44 = run(buyer44(xml44(), "Buyer 44"))
    a223 = run(buyer223(xml223()), "223fz")
    for n, profile in ((a44, "arvectum-it"), (a223, "arvectum-it-223")):
        edge = replace(n, price_rub=Decimal("2000000.00"))
        above = replace(n, price_rub=Decimal("2000000.01"))
        missing = replace(n, price_rub=None)
        assert owner_candidate(edge, approved_row(), profile_id=profile, now=NOW)
        assert (
            owner_candidate(above, approved_row(), profile_id=profile, now=NOW) is None
        )
        item = owner_candidate(missing, approved_row(), profile_id=profile, now=NOW)
        assert item["state"] == "NEEDS_REVIEW" and item["price_rub"] is None
        assert "PRICE_UNCONFIRMED" in item["review_reasons"]
