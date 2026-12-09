from __future__ import annotations

import html
import re
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from src.tender_research.eis_access import AccessReason, explicit_zero_html, observe
from src.tender_research.providers.public_44fz_search import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    Public44FzSearchProvider,
    PublicDocumentLink,
    PublicSearchStatus,
    PublicTenderDetail,
    PublicTenderSearchItem,
    PublicTenderSearchPage,
    _parse_public_datetime,
)

EIS_223FZ_SEARCH_PATH = "/epz/order/extendedsearch/results.html"


_NOTICE_PREFIX = "/epz/order/notice/notice223/"
_SIGNATURE_PATH = _NOTICE_PREFIX + "signview/listModal.html"
_GUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def source_bound_223_documents_url(card_url: str, number: str | None) -> str | None:
    """Resolve a public notice GUID, never infer it from a registry number."""
    try:
        parts = urlsplit(card_url)
        if (parts.scheme != "https" or parts.hostname != "zakupki.gov.ru"
                or parts.username is not None or parts.password is not None
                or parts.fragment or parts.port not in (None, 443)
                or parts.path not in {_SIGNATURE_PATH, _NOTICE_PREFIX + "common-info.html",
                                      _NOTICE_PREFIX + "documents.html"}):
            return None
        query = parse_qs(parts.query, keep_blank_values=True)
    except ValueError:
        return None
    numbers = query.get("purchaseNoticeNumber", []) + query.get("regNumber", [])
    guids = query.get("purchaseNoticeGuid", []) + query.get("noticeGuid", [])
    if number is None and len(numbers) == 1:
        number = numbers[0]
    if (number is None or not re.fullmatch(r"[0-9]{11}", number) or numbers != [number]
            or len(guids) != 1 or not _GUID.fullmatch(guids[0])):
        return None
    params = urlencode({"purchaseNoticeNumber": number, "noticeGuid": guids[0]})
    return f"https://zakupki.gov.ru{_NOTICE_PREFIX}documents.html?{params}"


def source_223_metadata_url(card_url: str, number: str | None) -> tuple[str, str] | None:
    """Admit only exact official common-info metadata navigation, no files."""
    try:
        parts = urlsplit(card_url)
        if (parts.scheme != "https" or parts.hostname != "zakupki.gov.ru"
                or parts.username is not None or parts.password is not None
                or parts.fragment or parts.port not in (None, 443)
                or parts.path not in {_NOTICE_PREFIX + "common-info.html",
                                      "/223/purchase/public/purchase/info/common-info.html"}):
            return None
        query = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return None
    numbers = query.get("purchaseNoticeNumber", []) + query.get("regNumber", [])
    if number is None and len(numbers) == 1:
        number = numbers[0]
    if (number is None or not re.fullmatch(r"[0-9]{11}", number) or numbers != [number]
            or set(query) - {"purchaseNoticeNumber", "regNumber"}):
        return None
    return f"https://zakupki.gov.ru{parts.path}?regNumber={number}", number


def official_223_file_identity(url: str) -> tuple[str, str] | None:
    """Validate the endpoint and identify its file independently of URL spelling."""
    try:
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.hostname != "zakupki.gov.ru"
                or parts.username is not None or parts.password is not None
                or parts.fragment or parts.port not in (None, 443)):
            return None
        query = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return None
    if parts.path == "/223/filestore/public/1.0/download/fz223/file.html":
        key, pattern = "uid", r"[0-9a-fA-F]{32}"
    elif parts.path == "/223/purchase/public/download/download.html":
        key, pattern = "id", r"[0-9]{1,12}"
    else:
        return None
    if set(query) != {key} or len(query[key]) != 1 or not re.fullmatch(pattern, query[key][0]):
        return None
    return parts.path, query[key][0].lower() if key == "uid" else query[key][0]


def is_official_223_file_url(url: str) -> bool:
    return official_223_file_identity(url) is not None


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", value))).strip()
    return cleaned or None


def _extract_label_value_pairs(fragment: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    pattern = re.compile(
        r'<[^>]*class="[^"]*(?:registry-entry__body-title|data-block__title)[^"]*"[^>]*>(.*?)</[^>]+>\s*'
        r'<[^>]*class="[^"]*(?:registry-entry__body-value|data-block__value)[^"]*"[^>]*>(.*?)</[^>]+>',
        re.IGNORECASE | re.DOTALL,
    )
    for match in pattern.finditer(fragment):
        label = (_clean_text(match.group(1)) or "").lower().rstrip(":")
        value = _clean_text(match.group(2))
        if label and value:
            pairs[label] = value
    return pairs


def _first_pair(pairs: dict[str, str], labels: tuple[str, ...]) -> str | None:
    for key, value in pairs.items():
        if any(label in key for label in labels):
            return value
    return None


def _extract_number(fragment: str) -> str | None:
    patterns = (
        r"(?:реестров(?:ый|ого)\s+номер|номер\s+(?:закупки|извещения))[^0-9]{0,80}(\d{10,30})",
        r"regNumber=(\d{10,30})",
        r"purchaseNoticeInfoId=[^\"'&]*?(\d{10,30})",
    )
    for pattern in patterns:
        match = re.search(pattern, fragment, re.IGNORECASE | re.DOTALL)
        if match:
            return match.group(1)
    return None


def _extract_card_url(fragment: str, registry_number: str | None) -> str | None:
    for match in re.finditer(r'href=["\']([^"\']+)["\']', fragment, re.IGNORECASE):
        href = re.sub(r"&(?:amp;|#38;|#x26;)", "&", match.group(1), flags=re.IGNORECASE)
        lowered = href.lower()
        if "purchase" in lowered or "notice" in lowered or "regnumber=" in lowered:
            return urljoin("https://zakupki.gov.ru", href)
    if registry_number:
        return None
    return None


def _split_entries(html_str: str) -> list[str]:
    matches = list(re.finditer(r'<div[^>]*class="[^"]*\bregistry-entry\b[^"]*"[^>]*>', html_str, re.IGNORECASE))
    if not matches:
        return [html_str]
    return [
        html_str[m.start() : matches[index + 1].start() if index + 1 < len(matches) else len(html_str)]
        for index, m in enumerate(matches)
    ]


def parse_223fz_search_results(html_str: str) -> list[PublicTenderSearchItem]:
    items: list[PublicTenderSearchItem] = []
    for fragment in _split_entries(html_str):
        registry_number = _extract_number(fragment)
        if not registry_number:
            continue
        pairs = _extract_label_value_pairs(fragment)
        title = _first_pair(pairs, ("предмет договора", "объект закупки", "наименование закупки"))
        customer = _first_pair(pairs, ("заказчик",))
        publication = _first_pair(pairs, ("дата размещения", "дата публикации"))
        deadline = _first_pair(pairs, ("окончание подачи", "дата окончания подачи"))
        price_text = _first_pair(pairs, ("начальная цена", "нмц", "цена договора"))
        amount: Decimal | None = None
        if price_text:
            normalized = re.sub(r"[^0-9,.]", "", price_text).replace(" ", "").replace(",", ".")
            try:
                amount = Decimal(normalized)
            except (ValueError, ArithmeticError):
                amount = None
        card_url = _extract_card_url(fragment, registry_number)
        items.append(
            PublicTenderSearchItem(
                registry_number=registry_number,
                purchase_number=registry_number,
                title=title,
                customer_name=customer,
                publication_date=_parse_public_datetime(publication),
                application_deadline=_parse_public_datetime(deadline),
                nmck_amount=amount,
                law_type="223fz",
                card_url=card_url,
                source_url=card_url,
                raw={"source_regime": "223fz", "parser": "public_223fz_v1", "role_status": "explicit" if customer else "unknown"},
            )
        )
    return items


class _NoticeIdentityFields(HTMLParser):
    """Recognize only adjacent, explicit title/value fields, not free HTML text.

    This is a deliberately limited structural observation, not verification
    of the active notice or of the browser's computed visibility.
    """

    _titles = frozenset({"registry-entry__body-title", "data-block__title"})
    _values = frozenset({"registry-entry__body-value", "data-block__value"})
    _blocked = frozenset({"script", "style", "template", "noscript", "a", "nav", "aside", "header", "footer"})
    _void = frozenset({"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"})
    _labels = frozenset({"номер закупки", "реестровый номер", "номер извещения", "реестровый номер закупки", "guid извещения"})

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = [{"tag": None, "blocked": False, "last": None, "kind": None, "text": [], "scope": 0, "anchor": None}]
        self.fields = []
        self.anchors = []
        self.unsupported_anchor_hrefs = []
        self.sequence = 0
        self.invalid = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        parent = self.stack[-1]
        if parent["kind"] is not None:
            parent["kind"] = None  # Only plain text fields are supported.
        if parent["anchor"] is not None:
            self.unsupported_anchor_hrefs.append(parent["anchor"][0])
            parent["anchor"] = None  # Nested anchor content is unsupported.
        classes = set((values.get("class") or "").split())
        hidden = (parent["blocked"] or "hidden" in values
                   or (values.get("aria-hidden") or "").lower() == "true"
                   or bool(re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", values.get("style") or "", re.IGNORECASE)))
        blocked = hidden or tag in self._blocked
        anchor = None
        if tag == "a" and not hidden and values.get("href"):
            anchor = (values["href"], values.get("data-tooltip"))
        kind = None
        if not blocked and tag in {"div", "span", "td", "dt", "dd"}:
            if classes & self._titles and not classes & self._values:
                kind = "title"
            elif classes & self._values and not classes & self._titles:
                kind = "value"
        if kind != "value":
            parent["last"] = None
        if tag not in self._void:
            self.sequence += 1
            self.stack.append({"tag": tag, "blocked": blocked, "last": None, "kind": kind, "text": [],
                               "scope": self.sequence, "anchor": anchor})

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self._void:
            self.handle_endtag(tag)

    def handle_data(self, data):
        frame = self.stack[-1]
        if frame["kind"] is not None or frame["anchor"] is not None:
            frame["text"].append(data)
        elif data.strip():
            frame["last"] = None

    def handle_endtag(self, tag):
        if len(self.stack) == 1 or self.stack[-1]["tag"] != tag:
            self.invalid = True
            return
        frame = self.stack.pop()
        parent = self.stack[-1]
        value = " ".join("".join(frame["text"]).split())
        if frame["kind"] == "title":
            label = value.lower().rstrip(":").strip()
            parent["last"] = label if label in self._labels else None
        elif frame["kind"] == "value" and parent["last"]:
            self.fields.append((parent["last"], value, parent["scope"], parent["tag"]))
            parent["last"] = None
        else:
            parent["last"] = None
        if frame["anchor"] is not None:
            href, tooltip = frame["anchor"]
            self.anchors.append((href, _clean_text(tooltip), _clean_text(value), parent["scope"]))


def bound_223_page_identity(html_str: str, page_url: str, number: str) -> tuple[bool, bool]:
    """Return structural number match and explicit response-GUID observation.

    The request GUID is validated separately. A missing response GUID never
    upgrades revision trust; an explicit conflicting GUID rejects the page.
    """
    if source_bound_223_documents_url(page_url, number) != page_url:
        return False, False
    parser = _NoticeIdentityFields()
    parser.feed(html_str)
    parser.close()
    numbers = [v for k, v, _, _ in parser.fields if k != "guid извещения"]
    guids = [v.lower() for k, v, _, _ in parser.fields if k == "guid извещения"]
    expected_guid = parse_qs(urlsplit(page_url).query)["noticeGuid"][0].lower()
    matched = not parser.invalid and len(parser.stack) == 1 and numbers == [number]
    guid_match = guids == [expected_guid]
    return matched and (not guids or guid_match), matched and guid_match


def bound_223_attachment_links(html_str: str, page_url: str, number: str) -> list[tuple[str, str | None, str | None]] | None:
    """Conservative structural observation, not current-revision authority.

    Support only explicit number + response GUID and plain file anchors under
    the same immediate non-root container. No real EIS layout is certified by
    this contract. Unsupported layout retains metadata only.
    """
    if source_bound_223_documents_url(page_url, number) != page_url:
        return None
    parser = _NoticeIdentityFields()
    parser.feed(html_str)
    parser.close()
    if parser.invalid or len(parser.stack) != 1:
        return None
    numbers = [(v, scope, tag) for k, v, scope, tag in parser.fields if k != "guid извещения"]
    guids = [(v.lower(), scope, tag) for k, v, scope, tag in parser.fields if k == "guid извещения"]
    expected = parse_qs(urlsplit(page_url).query)["noticeGuid"][0].lower()
    if len(numbers) != 1 or numbers[0][0] != number:
        return None
    _, scope, tag = numbers[0]
    if not scope or tag not in {"div", "section", "article"} or guids != [(expected, scope, tag)]:
        return None
    if any(is_official_223_file_url(urljoin(page_url, href)) for href in parser.unsupported_anchor_hrefs):
        return None
    links = []
    for href, tooltip, label, parent_scope in parser.anchors:
        url = urljoin(page_url, href)
        if not is_official_223_file_url(url):
            continue
        if parent_scope != scope:
            return None
        links.append((href, tooltip, label))
    return links


def parse_223fz_detail(html_str: str, source_url: str, registry_number: str | None = None) -> PublicTenderDetail:
    pairs = _extract_label_value_pairs(html_str)
    resolved_registry = registry_number or _extract_number(html_str)
    customer = _first_pair(pairs, ("заказчик",))
    title = _first_pair(pairs, ("предмет договора", "объект закупки", "наименование закупки"))
    publication = _first_pair(pairs, ("дата размещения", "дата публикации"))
    deadline = _first_pair(pairs, ("окончание подачи", "дата окончания подачи"))
    links: list[PublicDocumentLink] = []
    seen: dict[str | tuple[str, str], str | None] = {}
    conflicting_names = False
    bound = source_bound_223_documents_url(source_url, resolved_registry or "") == source_url
    observed = bound_223_attachment_links(html_str, source_url, resolved_registry) if bound else None
    for href, tooltip_filename, label in observed or []:
        lowered = href.lower()
        if not any(marker in lowered for marker in ("download", "file", "attachment")):
            continue
        if "/epz/order/notice/notice223/documents.html" in lowered:
            continue
        url = urljoin(source_url, href)
        name = tooltip_filename or label
        identity = official_223_file_identity(url) if bound else None
        key = identity if identity is not None else url
        if key in seen:
            if identity is not None and seen[key] != name:
                conflicting_names = True
            continue
        seen[key] = name
        links.append(PublicDocumentLink(
            title=label or tooltip_filename,
            file_name=name,
            url=url,
            raw={"source_regime": "223fz", "filename_from_official_tooltip": bool(tooltip_filename)},
        ))
    review_reasons: list[str] = []
    unsupported_layout = not any((title, customer, publication, deadline, links))
    identity_match, response_guid_match = bound_223_page_identity(html_str, source_url, resolved_registry) if bound else (False, False)
    if bound and not identity_match:
        links = []
        unsupported_layout = True
        review_reasons.append("public_notice_identity_unconfirmed")
    if bound and observed is None:
        links = []
        review_reasons.append("public_notice_attachment_scope_unconfirmed")
    if not bound:
        links = []
        review_reasons.append("public_notice_guid_binding_unavailable")
    if conflicting_names:
        # Do not present a partial inventory as a trustworthy notice attachment set.
        links = []
        review_reasons.append("conflicting_public_223_attachment_names")
    if unsupported_layout:
        review_reasons.append("unrecognized_223fz_detail_layout")
    if not customer:
        review_reasons.append("customer_role_not_explicit")
    revision_markers = re.findall(r"(?:редакци[яи]|верси[яи])\s*№?\s*(\d+)", _clean_text(html_str) or "", re.IGNORECASE)
    if len(set(revision_markers)) > 1:
        review_reasons.append("revision_state_ambiguous")
        links = []
    detail = PublicTenderDetail(
        registry_number=resolved_registry,
        title=title,
        customer_name=customer,
        publication_date=_parse_public_datetime(publication),
        application_deadline=_parse_public_datetime(deadline),
        law_type="223fz",
        card_url=source_url,
        source_url=source_url,
        document_links=links,
        common_info_html=html_str,
        network_status=(PublicSearchStatus.UNSUPPORTED_LAYOUT if unsupported_layout else PublicSearchStatus.SUCCESS),
        raw={
            "source_regime": "223fz",
            "parser": "public_223fz_v1",
            "customer_role_status": "explicit" if customer else "unknown",
            "revision_status": "ambiguous" if "revision_state_ambiguous" in review_reasons else "unknown",
            "requires_review": bool(review_reasons),
            "review_reasons": review_reasons,
        },
    )
    if bound:
        detail.raw["response_number_structurally_matched"] = identity_match
        detail.raw["response_guid_observed"] = response_guid_match
        detail.raw["active_revision_verified"] = False
        detail.raw["attachment_scope_structurally_observed"] = observed is not None
        detail.raw["requires_review"] = True
        for link in detail.document_links:
            link.raw["revision_review_required"] = True
    if review_reasons:
        detail.error_message = "; ".join(review_reasons)
    return detail


class Public223FzSearchProvider(Public44FzSearchProvider):
    """Read-only 223-FZ adapter reusing transport only, never 44-FZ parsing/detail routes."""

    def search(
        self,
        query: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        page: int = 1,
        page_size: int = DEFAULT_PAGE_SIZE,
        law_type: str = "223fz",
        status_filter: str | None = None,
    ) -> PublicTenderSearchPage:
        url = self._build_223fz_url(query, date_from, date_to, page, page_size)
        fetched = self._fetch_page(url)
        if (
            fetched.get("status") != PublicSearchStatus.SUCCESS
            or fetched.get("html") is None
        ):
            return PublicTenderSearchPage(
                page=page,
                page_size=page_size,
                source_url=url,
                status=fetched.get("status") or PublicSearchStatus.NETWORK_ERROR,
                error=fetched.get("error"),
                access_failure=fetched.get("access_failure"),
            )
        items = parse_223fz_search_results(fetched["html"])
        if not items and not explicit_zero_html(fetched["html"]):
            failure = observe(
                AccessReason.UNVERIFIED_LAYOUT,
                channel="public_http",
                stage="search",
                body=fetched["html"].encode(),
            )
            return PublicTenderSearchPage(
                page=page,
                page_size=page_size,
                source_url=url,
                status=PublicSearchStatus.PARSE_ERROR,
                error=failure["reason"],
                access_failure=failure,
            )

        for item in items:
            item.source_url = url
        return PublicTenderSearchPage(
            items=items,
            page=page,
            page_size=page_size,
            has_next=len(items) >= page_size,
            source_url=url,
            status=PublicSearchStatus.SUCCESS if items else PublicSearchStatus.EMPTY,
        )

    def _build_223fz_url(
        self,
        query: str | None,
        date_from: date | None,
        date_to: date | None,
        page: int,
        page_size: int,
    ) -> str:
        params: dict[str, str] = {
            "fz223": "on",
            "pageNumber": str(page),
            "recordsPerPage": str(min(max(page_size, 1), MAX_PAGE_SIZE)),
        }
        if date_from:
            params["publishDateFrom"] = date_from.strftime("%d.%m.%Y")
        if date_to:
            params["publishDateTo"] = date_to.strftime("%d.%m.%Y")
        if query:
            params["searchString"] = query
        return f"https://zakupki.gov.ru{EIS_223FZ_SEARCH_PATH}?{urlencode(params)}"

    def fetch_detail(
        self,
        item_or_url: PublicTenderSearchItem | str | None = None,
        registry_number: str | None = None,
        card_url: str | None = None,
    ) -> PublicTenderDetail:
        item = item_or_url if isinstance(item_or_url, PublicTenderSearchItem) else None
        resolved_url = (
            card_url
            or (item_or_url if isinstance(item_or_url, str) else None)
            or (item.card_url if item else None)
        )
        resolved_registry = registry_number or (item.registry_number if item else None)
        if not resolved_url:
            return PublicTenderDetail(
                registry_number=resolved_registry,
                law_type="223fz",
                network_status=PublicSearchStatus.UNSUPPORTED_LAYOUT,
                error_message="223-FZ detail URL unavailable; no 44-FZ fallback permitted",
                raw={
                    "source_regime": "223fz",
                    "requires_review": True,
                    "review_reasons": ["detail_url_unavailable"],
                },
            )
        documents_url = source_bound_223_documents_url(resolved_url, resolved_registry)
        modal = documents_url is not None
        if modal:
            resolved_url = documents_url
            resolved_registry = parse_qs(urlsplit(documents_url).query)[
                "purchaseNoticeNumber"
            ][0]
        else:
            metadata = source_223_metadata_url(resolved_url, resolved_registry)
            if metadata is None:
                return PublicTenderDetail(
                    registry_number=resolved_registry,
                    law_type="223fz",
                    network_status=PublicSearchStatus.UNSUPPORTED_LAYOUT,
                    error_message="223-FZ source notice identity unavailable",
                    raw={
                        "source_regime": "223fz",
                        "requires_review": True,
                        "review_reasons": ["public_notice_guid_binding_unavailable"],
                    },
                )
            resolved_url, resolved_registry = metadata
        fetched = self._fetch_page(resolved_url, follow_redirects=False)
        if (
            fetched.get("status") != PublicSearchStatus.SUCCESS
            or fetched.get("html") is None
        ):
            return PublicTenderDetail(
                registry_number=resolved_registry,
                law_type="223fz",
                card_url=resolved_url,
                source_url=resolved_url,
                network_status=fetched.get("status")
                or PublicSearchStatus.NETWORK_ERROR,
                error_message=fetched.get("error"),
                raw={
                    "source_regime": "223fz",
                    "requires_review": True,
                    **(
                        {"access_failure": fetched["access_failure"]}
                        if fetched.get("access_failure")
                        else {}
                    ),
                },
            )
        detail = parse_223fz_detail(fetched["html"], resolved_url, resolved_registry)
        if modal:
            detail.raw["requires_review"] = True
            detail.raw["review_reasons"].append("public_notice_revision_unverified")
            detail.error_message = "; ".join(detail.raw["review_reasons"])
            detail.document_links = [
                link
                for link in detail.document_links
                if is_official_223_file_url(link.url)
            ]
            if detail.raw.get("revision_status") == "ambiguous":
                detail.document_links = []
            for link in detail.document_links:
                link.raw["revision_review_required"] = True
                link.raw["source_level"] = (
                    "public_notice_guid_bound_not_active_revision_proof"
                )
        return detail
