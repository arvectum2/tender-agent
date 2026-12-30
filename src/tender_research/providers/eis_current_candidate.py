"""Finite default-off EIS 44 public-card evidence, not eligibility or GO."""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request
from zoneinfo import ZoneInfo

from src.modules.daily_tender_run.eis_detail_deadline import (
    MAX_HTML_BYTES,
    parse_official_detail,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    parse_xml,
    project_tree,
)
from src.modules.tender_operator_agent_demo.eis_integration_binary import (
    Inventory,
    prepare_inventory,
)
from src.shared.network.http_client import create_urllib_opener
from src.tender_research.eis_access import challenge_reason
from src.tender_research.providers.public_44fz_search import (
    _extract_div_blocks_by_class,
    _extract_revision_number,
    _extract_revision_title,
    _extract_revision_value,
    _parse_detail_metadata,
    _parse_document_links,
    _select_current_revision_document_links,
)

BASE = "https://zakupki.gov.ru/epz/order/notice/ea20/view/"
PUBLIC_BINARY = "/44fz/filestore/public/1.0/download/priz/file.html"
OPEN = "Подача заявок"
MAX_TIMEOUT = 15


class CurrentSourceHold(ValueError):
    pass


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _js(data):
    return json.dumps(
        data, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def _need(ok, reason):
    if not ok:
        raise CurrentSourceHold(reason)


def _text(s):
    return " ".join(s.split())


@dataclass(frozen=True, slots=True)
class Candidate:
    registry: str
    edition: int
    notice_sha256: str
    publication_utc: datetime
    deadline_utc: datetime
    title: str
    price: Decimal
    inventory: Inventory = field(repr=False)
    common_url: str
    documents_url: str
    plan_sha256: str


def prepare_candidate(
    raw, *, registry, edition, notice_sha256, inventory_plan_sha256, enabled=False
):
    if enabled is not True:
        return None
    inventory = prepare_inventory(
        raw,
        number=registry,
        version=edition,
        expected_notice_sha256=notice_sha256,
    )
    n = project_tree(
        parse_xml(raw),
        notice_sha256,
        "44fz",
        "0" * 64,
        "notice.xml",
        "epNotificationEF2020",
    )
    _need(
        inventory.plan_sha256 == inventory_plan_sha256
        and n.registry == registry
        and n.version == edition
        and n.published_utc is not None
        and n.deadline_utc is not None
        and n.price_rub is not None
        and 0 < n.price_rub <= 2_000_000
        and n.published_utc < n.deadline_utc
        and 0 < len(inventory.files) <= 12,
        "archived_candidate_scope",
    )
    common = BASE + "common-info.html?regNumber=" + registry
    docs = BASE + "documents.html?regNumber=" + registry
    body = {
        "number": registry,
        "edition": edition,
        "notice_sha256": notice_sha256,
        "inventory_plan_sha256": inventory_plan_sha256,
        "common_url": common,
        "documents_url": docs,
        "maximum_page_gets": 2,
    }
    return Candidate(
        registry,
        edition,
        notice_sha256,
        n.published_utc,
        n.deadline_utc,
        n.title,
        n.price_rub,
        inventory,
        common,
        docs,
        _sha(_js(body)),
    )


class _Header(HTMLParser):
    """Explicit non-hidden HTML card header spans, not rendered visibility proof."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.matches = {"cardMainInfo__purchaseLink": [], "cardMainInfo__state": []}
        self.capture = None
        self.depth = None
        self.parts = []
        self.invalid = False
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        # This is source HTML, not a rendered browser. Reject explicit
        # hidden ancestors conservatively; never infer an ambiguous badge.
        style = re.sub(r"\s+", "", (attrs.get("style") or "").casefold()).replace(
            "!important", ""
        )
        classes = set((attrs.get("class") or "").casefold().split())
        hidden = (
            tag in {"script", "style", "template", "noscript"}
            or "hidden" in attrs
            or "inert" in attrs
            or (attrs.get("aria-hidden") or "").strip().casefold() == "true"
            or re.search(r"(?:^|;)display:none(?:;|$)", style) is not None
            or re.search(r"(?:^|;)visibility:(?:hidden|collapse)(?:;|$)", style)
            is not None
            or re.search(r"(?:^|;)content-visibility:hidden(?:;|$)", style) is not None
            or re.search(r"(?:^|;)opacity:(?:0(?:\.0*)?|\.0+)%?(?:;|$)", style)
            is not None
            or bool(
                classes
                & {
                    "hidden",
                    "d-none",
                    "display-none",
                    "invisible",
                    "sr-only",
                    "visually-hidden",
                }
            )
        )
        if tag in {
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        }:
            return
        self.stack.append((tag, hidden))
        self.hidden += hidden
        classes = (attrs.get("class") or "").split()
        keys = [k for k in self.matches if k in classes]
        if tag == "span" and keys and not self.hidden:
            if self.capture or len(keys) != 1:
                self.invalid = True
            else:
                self.capture = keys[0]
                self.depth = len(self.stack)
                self.parts = []

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_data(self, data):
        if self.capture and not self.hidden:
            self.parts.append(data)

    def handle_endtag(self, tag):
        idx = next(
            (i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i][0] == tag),
            None,
        )
        if idx is None:
            return
        if self.capture and self.depth is not None and idx < self.depth:
            if idx != self.depth - 1 or tag != "span":
                self.invalid = True
            else:
                self.matches[self.capture].append(_text("".join(self.parts)))
            self.capture = None
            self.depth = None
        for _, hidden in self.stack[idx:]:
            self.hidden -= hidden
        del self.stack[idx:]


def _page(raw, candidate):
    _need(type(raw) is bytes and 0 < len(raw) <= MAX_HTML_BYTES, "html_bound")
    page = raw.decode("utf-8", "strict")
    _need(challenge_reason(page) is None, "source_access_challenge")
    header = _Header()
    header.feed(page)
    header.close()
    _need(
        not header.invalid
        and header.capture is None
        and header.matches["cardMainInfo__purchaseLink"] == ["№ " + candidate.registry],
        "visible_card_identity",
    )
    status = header.matches["cardMainInfo__state"]
    _need(
        len(status) == 1 and status[0] == OPEN,
        "explicit_open_status_missing_or_changed",
    )
    return page


def qualify_common(raw, candidate, *, observed_at):
    page = _page(raw, candidate)
    deadline, zone = parse_official_detail(page, candidate.registry)
    facts = _parse_detail_metadata(page, candidate.common_url)
    _need(
        type(observed_at) is datetime
        and observed_at.utcoffset() is not None
        and deadline > observed_at
        and deadline == candidate.deadline_utc,
        "deadline_expired_changed_or_unbound",
    )
    _need(
        facts.get("registry_number") == candidate.registry
        and _text(facts.get("title") or "") == _text(candidate.title)
        and facts.get("nmck_amount") is not None
        and Decimal(str(facts["nmck_amount"])) == candidate.price,
        "subject_or_price_changed_or_unbound",
    )
    return {
        "status": OPEN,
        "deadline_utc": deadline.isoformat(),
        "zone": zone,
        "common_sha256": _sha(raw),
        "observed_at": observed_at.isoformat(),
    }


def qualify_documents(raw, candidate):
    page = _page(raw, candidate)
    links, revisions, selection = _select_current_revision_document_links(
        page, candidate.documents_url
    )
    selected = [
        x
        for x in revisions
        if x.provenance() == selection.get("active_revision")
        and x.document_links == links
    ]
    _need(
        selection.get("status") == "active_revision_selected"
        and selection.get("requires_review") is False
        and len(selected) == 1,
        "current_revision_ambiguous",
    )
    active = selected[0]
    _need(
        active.revision == candidate.edition and active.active is True,
        "current_revision_changed",
    )
    pub = None
    for fmt, precision in (
        ("%d.%m.%Y %H:%M (МСК)", "minute"),
        ("%d.%m.%Y %H:%M:%S (МСК)", "second"),
    ):
        try:
            pub = datetime.strptime(active.publication_timestamp, fmt).replace(
                tzinfo=ZoneInfo("Europe/Moscow")
            )
            break
        except (TypeError, ValueError):
            pass
    _need(pub is not None, "current_publication_clock_unbound")
    archived = candidate.publication_utc.replace(microsecond=0)
    if precision == "minute":
        archived = archived.replace(second=0)
    _need(pub == archived, "current_publication_changed")
    u = urlsplit(active.source_url or "")
    source_link = active.source_url == candidate.documents_url or (
        u.scheme == "https"
        and u.netloc == "zakupki.gov.ru"
        and u.path == "/epz/order/notice/printForm/viewByVersionNumber.html"
        and not u.fragment
        and parse_qs(u.query)
        == {
            "regNumber": [candidate.registry],
            "versionNumber": [str(candidate.edition)],
            "qualifier": ["regNumberAndVersion"],
        }
    )
    _need(source_link, "current_revision_source_unbound")
    exact_states = []
    raw_active_links = []
    for block in _extract_div_blocks_by_class(page, "notice-documents"):
        if (
            _extract_revision_number(block, _extract_revision_title(block))
            == candidate.edition
        ):
            exact_states.append(_text(_extract_revision_value(block, "Редакция") or ""))
            raw_active_links.extend(
                _parse_document_links(block, candidate.documents_url)
            )
    _need(exact_states == ["Действующая"], "current_revision_state_not_exact")
    # The stock selector de-duplicates URLs for its historical consumers.
    # Here no repeated active reference may conceal a conflicting name.
    _need(
        len(raw_active_links) == len(links)
        and [
            (x.url, (x.raw or {}).get("uid"), x.file_name or x.title)
            for x in raw_active_links
        ]
        == [(x.url, (x.raw or {}).get("uid"), x.file_name or x.title) for x in links],
        "current_attachment_duplicate_or_identity_unbound",
    )
    observed = {}
    for link in links:
        uid = (link.raw or {}).get("uid")
        name = link.file_name or link.title
        u = urlsplit(link.url)
        _need(
            isinstance(uid, str)
            and re.fullmatch(r"[0-9A-Fa-f]{32}", uid)
            and uid.casefold() not in observed
            and isinstance(name, str)
            and u.scheme == "https"
            and u.netloc == "zakupki.gov.ru"
            and u.path == PUBLIC_BINARY
            and not u.fragment
            and parse_qs(u.query) == {"uid": [uid]},
            "current_attachment_identity_unbound",
        )
        observed[uid.casefold()] = name
    expected = {
        f.document_id.casefold(): f.original_name for f in candidate.inventory.files
    }
    _need(observed == expected, "current_attachment_inventory_changed")
    return {
        "edition": active.revision,
        "publication_display": active.publication_timestamp,
        "publication_precision": precision,
        "documents_sha256": _sha(raw),
        "attachment_count": len(observed),
        "active_uid_name_match": True,
    }


@dataclass(frozen=True, slots=True)
class PageResponse:
    status: int
    final_url: str
    content_type: str
    raw: bytes = field(repr=False)


def ordinary_direct_page(url):
    """Scoped internal transport: only exact competitive procurement detail URLs."""
    _need(
        type(url) is str
        and re.fullmatch(
            re.escape(BASE) + r"(?:common-info|documents)\.html\?regNumber=[0-9]{19}",
            url,
        ),
        "unbound_exact_page_route",
    )
    request = Request(
        url,
        method="GET",
        headers={
            "User-Agent": "ArvectumTenderAgent/0.1 read-only",
            "Accept": "text/html",
            "Accept-Encoding": "identity",
            "Connection": "close",
        },
    )
    try:
        opener = create_urllib_opener(
            url, follow_redirects=False, source_direct_connection=True
        )
        with opener.open(request, timeout=MAX_TIMEOUT) as resp:
            status = resp.status
            return PageResponse(
                status,
                resp.geturl(),
                resp.headers.get("Content-Type", ""),
                resp.read(MAX_HTML_BYTES + 1) if status == 200 else b"",
            )
    except HTTPError as exc:
        code = exc.code
        exc.close()
        return PageResponse(code, url, "", b"")
    except (URLError, TimeoutError, OSError):
        return PageResponse(0, url, "", b"")


def _write(fd, name, raw):
    out = os.open(
        name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd
    )
    with os.fdopen(out, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    os.fsync(fd)


def admitted_attempt_digest(candidate, private_stage):
    """Bind the finite caller approval to one preexisting private stage inode."""
    path = Path(private_stage)
    _need(
        path.is_absolute() and path.resolve(strict=True) == path and path.is_dir(),
        "unsafe_current_stage",
    )
    st = path.lstat()
    _need(
        st.st_uid == os.geteuid() and st.st_mode & 0o777 == 0o700,
        "unsafe_current_stage",
    )
    return _attempt_digest(candidate, path, st)


def _attempt_digest(candidate, path, st):
    return _sha(
        _js(
            {
                "plan_sha256": candidate.plan_sha256,
                "stage_path_sha256": _sha(str(path).encode()),
                "stage_device": st.st_dev,
                "stage_inode": st.st_ino,
                "maximum_page_gets": 2,
            }
        )
    )


def observe_candidate(
    raw_notice,
    *,
    registry,
    edition,
    notice_sha256,
    inventory_plan_sha256,
    independently_admitted_plan_sha256,
    independently_admitted_attempt_sha256,
    private_stage: Path,
    transport,
    clock=lambda: datetime.now(UTC),
):
    """One reservation, two exact page GETs max, no replay after any attempt.

    The caller independently admits both the held source and finite plan.
    A digest equality is not source permission. No binary fetch or registry.
    """
    candidate = prepare_candidate(
        raw_notice,
        registry=registry,
        edition=edition,
        notice_sha256=notice_sha256,
        inventory_plan_sha256=inventory_plan_sha256,
        enabled=True,
    )
    _need(
        candidate.plan_sha256 == independently_admitted_plan_sha256
        and callable(transport),
        "current_plan_unadmitted",
    )
    path = Path(private_stage)
    _need(
        path.is_absolute() and path.resolve(strict=True) == path, "unsafe_current_stage"
    )
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        st = os.fstat(fd)
        _need(
            os.path.samestat(st, path.lstat())
            and st.st_uid == os.geteuid()
            and st.st_mode & 0o777 == 0o700,
            "unsafe_current_stage",
        )
        attempt_digest = _attempt_digest(candidate, path, st)
        _need(
            attempt_digest == independently_admitted_attempt_sha256,
            "current_attempt_unadmitted",
        )
        # Exclusive reservation before first request, never remove or replay.
        _write(
            fd,
            "CURRENT-ATTEMPT.json",
            _js(
                {
                    "schema": "ta.current-detail-attempt/1",
                    "plan_sha256": candidate.plan_sha256,
                    "attempt_sha256": attempt_digest,
                    "registry": registry,
                    "request_cap": 2,
                    "state": "ATTEMPT_RESERVED_NO_REPLAY",
                }
            ),
        )
        observed = []
        result = {
            "schema": "ta.current-detail-observation/1",
            "registry": registry,
            "plan_sha256": candidate.plan_sha256,
            "attempt_sha256": attempt_digest,
            "notice_sha256": notice_sha256,
            "state": "HOLD",
            "reason": None,
            "observed": observed,
            "current_public_open_revision_observed": False,
            "eligibility_verified": False,
            "owner_go": False,
            "registration_authorized": False,
        }
        try:
            for kind, url in (
                ("common", candidate.common_url),
                ("documents", candidate.documents_url),
            ):
                started = clock()
                _need(
                    type(started) is datetime and started.utcoffset() is not None,
                    "clock_unbound",
                )
                response = transport(url)
                at = clock()
                _need(
                    type(at) is datetime
                    and at.utcoffset() is not None
                    and at >= started,
                    "clock_unbound",
                )
                _need(os.path.samestat(st, path.lstat()), "current_stage_changed")
                _need(type(response) is PageResponse, "invalid_transport_response")
                status = response.status
                observed.append(
                    {
                        "kind": kind,
                        "url_sha256": _sha(url.encode()),
                        "status": status if type(status) is int else None,
                        "observed_at": at.isoformat(),
                    }
                )
                _need(
                    type(status) is int and status == 200 and response.final_url == url,
                    "source_access_failed_or_redirected",
                )
                _need(
                    type(response.content_type) is str
                    and response.content_type.split(";", 1)[0].strip().lower()
                    in {"text/html", "application/xhtml+xml"}
                    and type(response.raw) is bytes
                    and 0 < len(response.raw) <= MAX_HTML_BYTES,
                    "invalid_bounded_html",
                )
                _write(fd, kind + ".html", response.raw)
                observed[-1]["html_sha256"] = _sha(response.raw)
                if kind == "common":
                    result["common"] = qualify_common(
                        response.raw, candidate, observed_at=at
                    )
                else:
                    _need(at < candidate.deadline_utc, "deadline_expired")
                    result["documents"] = qualify_documents(response.raw, candidate)
            result["state"] = "PASS_CURRENT_PUBLIC_MATCH"
            result["current_public_open_revision_observed"] = True
        except CurrentSourceHold as exc:
            result["reason"] = str(exc)
        except (ValueError, UnicodeError, TypeError, ArithmeticError):
            result["reason"] = "page_identity_parse_unverified"
        except (OSError, RuntimeError):
            result["reason"] = "bounded_transport_or_evidence_failure"
        _need(os.path.samestat(st, path.lstat()), "current_stage_changed")
        _write(fd, "CURRENT-RESULT.json", _js(result))
        return result
    finally:
        os.close(fd)
