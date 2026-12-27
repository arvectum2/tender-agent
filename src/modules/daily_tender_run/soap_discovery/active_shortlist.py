"""Owner-facing candidates from verified archive notices, not live legal status."""

import re
from datetime import UTC
from decimal import Decimal

ARVECTUM_PRICE_CEILINGS_RUB = {
    "arvectum-it": Decimal(2_000_000),
    "arvectum-it-223": Decimal(2_000_000),
}

_ROUTES = {
    ("44fz", "epNotificationEF2020"): "/epz/order/notice/ea20/view/common-info.html",
    ("44fz", "epNotificationEZK2020"): "/epz/order/notice/zk20/view/common-info.html",
    ("44fz", "epNotificationEOK2020"): "/epz/order/notice/ok20/view/common-info.html",
    ("223fz", "purchaseNotice"): "/223/purchase/public/purchase/info/common-info.html",
}


def registry_url(notice):
    route = _ROUTES.get((notice.law, notice.document_type))
    size = 19 if notice.law == "44fz" else 11
    if route is None or re.fullmatch(rf"[0-9]{{{size}}}", notice.registry) is None:
        return None
    return f"https://zakupki.gov.ru{route}?regNumber={notice.registry}"


def method_state(notice):
    if notice.law == "44fz":
        return "COMPETITIVE" if registry_url(notice) is not None else "UNVERIFIED"
    label = (notice.purchase_method or "").casefold()
    if any(
        term in label
        for term in (
            "единственного поставщик",
            "единственному поставщик",
            "неконкурент",
            "маркетинговые исследован",
            "запрос ценовой информации",
        )
    ):
        return "EXCLUDED"
    if any(
        term in label
        for term in (
            "конкурс",
            "аукцион",
            "запрос котировок",
            "запрос предложений",
            "конкурентный отбор",
        )
    ):
        return "COMPETITIVE"
    return "UNVERIFIED"


def owner_candidate(notice, row, *, profile_id, now):
    """Keep old observed revisions until actual deadline; never fake a timezone."""
    deadline = notice.deadline_utc
    published = notice.published_utc
    title = notice.title
    price = (
        notice.price_rub
        if notice.price_rub is not None and notice.price_rub > Decimal(0)
        else None
    )
    price_ceiling = ARVECTUM_PRICE_CEILINGS_RUB.get(profile_id)
    method = method_state(notice)
    if (
        row.screening != "IN"
        or method == "EXCLUDED"
        or (price_ceiling is not None and price is not None and price > price_ceiling)
        or not title.strip()
        or not title.isprintable()
        or len(title.encode("utf8")) > 2048
        or (published is not None and published > now)
        or row.cancellation_evidence
        or (deadline is not None and deadline <= now)
    ):
        return None
    issues = []
    if method == "UNVERIFIED":
        issues.append("METHOD_UNCONFIRMED")
    if published is None:
        issues.append("PUBLICATION_UNCONFIRMED")
    if not notice.buyer:
        issues.append("BUYER_UNCONFIRMED")
    if deadline is None:
        issues.append("DEADLINE_UNCONFIRMED")
    if published is not None and deadline is not None and deadline <= published:
        issues.append("DEADLINE_CHRONOLOGY_UNCONFIRMED")
        deadline = None
    if price is None:
        issues.append("PRICE_UNCONFIRMED")
    url = registry_url(notice)
    if url is None:
        issues.append("OFFICIAL_LINK_UNCONFIRMED")
    return {
        "state": "NEEDS_REVIEW" if issues else "OBSERVED_CANDIDATE",
        "profile": profile_id,
        "law": notice.law,
        "registry_number": notice.registry,
        "title": title,
        "buyer": notice.buyer,
        "published_utc": (
            published.astimezone(UTC).isoformat() if published is not None else None
        ),
        "deadline_utc": deadline.astimezone(UTC).isoformat() if deadline else None,
        "price_rub": str(price) if price is not None else None,
        "official_url": url,
        "official_live_status": "UNVERIFIED",
        "eligibility": "UNVERIFIED",
        "revision": notice.version,
        "notice_sha256": notice.xml_sha256,
        "filter_result": row.screening,
        "procedure_type_state": method,
        "review_reasons": issues,
    }
