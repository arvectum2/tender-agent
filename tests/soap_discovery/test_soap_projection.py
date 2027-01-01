import io
import stat
import zipfile
from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    BASE44,
    EP,
    NS44,
    NS223,
    TYPES223,
    ProjectionError,
    digest,
    latest_observed,
    scan,
)


def xml44(version=1, published="2026-12-06T10:00:00+03:00", currency="RUB"):
    return f'''<export xmlns="{NS44}"><epNotificationEF2020><versionNumber xmlns="{EP}">{version}</versionNumber><commonInfo xmlns="{EP}"><purchaseNumber>0123456789012345678</purchaseNumber><purchaseObjectInfo>Разработка сайта</purchaseObjectInfo><publishDTInEIS>{published}</publishDTInEIS></commonInfo><notificationInfo xmlns="{EP}"><procedureInfo><collectingInfo><endDT>2026-12-20T10:30:00+05:00</endDT></collectingInfo></procedureInfo><contractConditionsInfo><maxPriceInfo><maxPrice>125.50</maxPrice><currency><code xmlns="{BASE44}">{currency}</code></currency></maxPriceInfo></contractConditionsInfo></notificationInfo></epNotificationEF2020></export>'''.encode()


def xml223(multi=False):
    lot = f'<lot xmlns="{TYPES223}"><lotData><subject>Сайт</subject><currency><code>RUB</code></currency><initialSum>200</initialSum></lotData></lot>'
    return f'''<purchaseNotice xmlns="{NS223}"><body><item><purchaseNoticeData><registrationNumber>32612345678</registrationNumber><version>1</version><name>Разработка сайта</name><publicationDateTime>2026-12-06T09:00:00</publicationDateTime><submissionCloseDateTime>2026-12-20T10:30:00</submissionCloseDateTime><status>P</status><lots>{lot * (2 if multi else 1)}</lots></purchaseNoticeData></item></body></purchaseNotice>'''.encode()


def archive(entries):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name, content in entries:
            if isinstance(name, str):
                # Content-addressed fixtures must not depend on the wall clock.
                # Preserve caller-provided ZipInfo for special-member tests.
                name = zipfile.ZipInfo(name, date_time=(2026, 12, 6, 0, 0, 0))
                name.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(name, content)
    return b.getvalue()


def test_archive_fixture_metadata_is_fixed():
    entries = [("notice.xml", xml44())]
    raw = archive(entries)
    assert archive(entries) == raw
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        member = z.getinfo("notice.xml")
        assert member.date_time == (2026, 12, 6, 0, 0, 0)
        assert member.compress_type == zipfile.ZIP_DEFLATED
        assert z.read(member) == entries[0][1]


def run(raw, law="44fz"):
    b = archive([("notice.xml", raw)])
    return scan(b, digest(b), law)[0]


def test_44():
    a = run(xml44())
    assert a.deadline_utc == datetime(2026, 12, 20, 5, 30, tzinfo=UTC)
    assert (
        a.price_rub == Decimal("125.50")
        and a.current_status == "UNKNOWN"
        and a.version == 1
    )


def test_223():
    a = run(xml223(), "223fz")
    assert a.deadline_utc is None and a.published_utc is None
    assert (
        a.price_rub == Decimal(200)
        and a.source_status == "P"
        and a.current_status == "UNKNOWN"
    )


def test_multilot():
    assert run(xml223(True), "223fz").price_rub is None


@pytest.mark.parametrize("currency", ["USD", "EUR", "", "XXX"])
def test_nonrub(currency):
    assert run(xml44(currency=currency)).price_rub is None


@pytest.mark.parametrize(
    "mut",
    [
        lambda x: x.replace(b"0123456789012345678", b"123"),
        lambda x: x.replace(b">1</versionNumber>", b">0</versionNumber>"),
        lambda x: x.replace(
            b"</versionNumber>", b"</versionNumber><versionNumber>2</versionNumber>"
        ),
        lambda x: x.replace(b"<purchaseNumber>", b'<purchaseNumber xmlns="urn:bad">'),
        lambda x: x.replace(b"epNotificationEF2020", b"epNoticeCancel"),
        lambda x: b'<!DOCTYPE export [<!ENTITY x "test">]>' + x,
        lambda x: x.decode().encode("utf-16"),
        lambda x: x[:-8],
    ],
)
def test_bad_xml(mut):
    with pytest.raises(ProjectionError):
        run(mut(xml44()))


def test_wrong_regime():
    with pytest.raises(ProjectionError):
        run(xml223())


@pytest.mark.parametrize(
    "name", ["../notice.xml", "/notice.xml", "a\\b.xml", "bad.txt", "C:bad.xml"]
)
def test_bad_member(name):
    b = archive([(name, xml44())])
    with pytest.raises(ProjectionError):
        scan(b, digest(b), "44fz")


def test_symlink():
    i = zipfile.ZipInfo("notice.xml")
    i.create_system = 3
    i.external_attr = (stat.S_IFLNK | 0o777) << 16
    b = archive([(i, xml44())])
    with pytest.raises(ProjectionError):
        scan(b, digest(b), "44fz")


def test_hash():
    b = archive([("n.xml", xml44())])
    with pytest.raises(ProjectionError):
        scan(b, "0" * 64, "44fz")


def test_empty():
    b = archive([])
    with pytest.raises(ProjectionError):
        scan(b, digest(b), "44fz")


def test_corrupt():
    b = b"not zip"
    with pytest.raises(ProjectionError):
        scan(b, digest(b), "44fz")


def test_dedup():
    a = run(xml44())
    b = replace(a, member="other.xml")
    assert latest_observed((b, a)) == (a,)


def test_revision():
    a = run(xml44())
    b = run(xml44(2, "2026-12-07T10:00:00+03:00"))
    assert latest_observed((b, a)) == (b,)


def test_conflict():
    a = run(xml44())
    b = run(xml44(currency="USD"))
    with pytest.raises(ProjectionError):
        latest_observed((a, b))


def test_chronology():
    a = run(xml44())
    b = run(xml44(2, "2026-12-05T10:00:00+03:00"))
    with pytest.raises(ProjectionError):
        latest_observed((a, b))


def test_naive_revision():
    a = run(xml223(), "223fz")
    b = replace(a, version=2, xml_sha256="0" * 64)
    with pytest.raises(ProjectionError):
        latest_observed((a, b))


@pytest.mark.parametrize(
    "constant,limit",
    [("MAX_ZIP", 10), ("MAX_XML", 10), ("MAX_TOTAL", 10), ("MAX_MEMBERS", 0)],
)
def test_bounds(monkeypatch, constant, limit):
    from src.modules.daily_tender_run.soap_discovery import soap_projection

    b = archive([("n.xml", xml44())])
    monkeypatch.setattr(soap_projection, constant, limit)
    with pytest.raises(ProjectionError):
        scan(b, digest(b), "44fz")


def test_duplicate_member():
    with pytest.warns(UserWarning):
        b = archive([("n.xml", xml44()), ("n.xml", xml44())])
    with pytest.raises(ProjectionError, match="unsafe_member"):
        scan(b, digest(b), "44fz")


def test_compression():
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", compression=zipfile.ZIP_LZMA) as z:
        z.writestr("n.xml", xml44())
    raw = b.getvalue()
    with pytest.raises(ProjectionError, match="unsupported_compression"):
        scan(raw, digest(raw), "44fz")


def test_partial_archive_rejected():
    b = archive([("valid.xml", xml44()), ("broken.xml", b"<broken>")])
    with pytest.raises(ProjectionError):
        scan(b, digest(b), "44fz")


def test_223_missing_deadline():
    raw = xml223().replace(
        b"<submissionCloseDateTime>2026-12-20T10:30:00</submissionCloseDateTime>", b""
    )
    n = run(raw, "223fz")
    assert (
        n.deadline_raw is None
        and n.deadline_utc is None
        and n.current_status == "UNKNOWN"
    )


def test_223_ambiguous_deadline_still_rejected():
    raw = xml223().replace(
        b"</submissionCloseDateTime>",
        b"</submissionCloseDateTime><submissionCloseDateTime>2026-12-21T11:00:00+03:00</submissionCloseDateTime>",
    )
    with pytest.raises(ProjectionError):
        run(raw, "223fz")


def xml223_revision_on_local_clock(
    version, published, *, inn="1234567890", off="2", label="Test UTC label"
):
    raw = xml223()
    customer = (
        f'<customer><mainInfo xmlns="{TYPES223}"><fullName>Buyer</fullName>'
        f"<inn>{inn}</inn><timeZone><offset>{off}</offset><name>{label}</name></timeZone>"
        "</mainInfo></customer>"
    )
    return (
        raw.replace(b"<name>", customer.encode() + b"<name>")
        .replace(b"<version>1</version>", f"<version>{version}</version>".encode())
        .replace(b"2026-12-06T09:00:00", published.encode())
    )


def test_relative_223_revision_order_never_supplies_absolute_time():
    a = run(xml223_revision_on_local_clock(1, "2026-12-06T09:00:00"), "223fz")
    b = run(xml223_revision_on_local_clock(2, "2026-12-06T10:00:00"), "223fz")
    assert (
        a.publication_clock_id == b.publication_clock_id
        and a.publication_clock_id is not None
    )
    assert latest_observed((b, a)) == (b,)
    assert b.published_utc is None and b.deadline_utc is None


@pytest.mark.parametrize(
    "mutation",
    [
        {"published": "2026-12-06T09:00:00"},
        {"published": "2026-12-06T08:00:00"},
        {"published": "2026-12-06T10:00:00+05:00"},
        {"published": "2026-2-06T10:00:00"},
        {"inn": "1234567891"},
        {"inn": ""},
        {"off": "3"},
        {"label": "Different declared timezone"},
    ],
)
def test_relative_223_order_requires_same_party_clock_and_strict_local_data(mutation):
    a = run(xml223_revision_on_local_clock(1, "2026-12-06T09:00:00"), "223fz")
    b = run(
        xml223_revision_on_local_clock(
            2, **({"published": "2026-12-06T10:00:00"} | mutation)
        ),
        "223fz",
    )
    with pytest.raises(ProjectionError, match="revision_chronology_unknown"):
        latest_observed((a, b))
