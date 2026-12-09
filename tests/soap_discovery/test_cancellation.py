from dataclasses import replace
from datetime import UTC, datetime

import pytest

from src.modules.daily_tender_run.soap_discovery.cancellation import (
    APPLICATION,
    PURCHASE,
    review_required,
    scan_events,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    EP,
    NS44,
    ProjectionError,
    digest,
    scan,
)

from .test_soap_projection import archive, xml44

NUMBER = "0123456789012345678"


def event(kind=PURCHASE, number=NUMBER, published="2026-12-06T10:30:00+07:00"):
    extra = (
        "<cancelReasonInfo><responsibleDecisionInfo><decisionDate>2026-12-06</decisionDate></responsibleDecisionInfo></cancelReasonInfo>"
        if kind == PURCHASE
        else "<applicationInfo><appNumber>123</appNumber></applicationInfo>"
    )
    return f'<export xmlns="{NS44}"><{kind}><commonInfo xmlns="{EP}"><purchaseNumber>{number}</purchaseNumber><docNumber>AB01</docNumber><docPublishDTInEIS>{published}</docPublishDTInEIS></commonInfo><wrapper xmlns="{EP}"/></{kind}></export>'.replace(
        f'<wrapper xmlns="{EP}"/>',
        extra.replace("<cancelReasonInfo>", f'<cancelReasonInfo xmlns="{EP}">').replace(
            "<applicationInfo>", f'<applicationInfo xmlns="{EP}">'
        ),
    ).encode()


def parse(raw, kind=PURCHASE):
    b = archive([("event.xml", raw)])
    return scan_events(b, digest(b), kind)[0]


def notice():
    b = archive([("notice.xml", xml44())])
    return scan(b, digest(b), "44fz")[0]


def test_purchase_and_application_distinguished():
    n = notice()
    a = parse(event(PURCHASE, n.registry))
    b = parse(event(APPLICATION, n.registry), APPLICATION)
    assert a.application_number is None and b.application_number == "123"
    assert a.published_utc == datetime(2026, 12, 6, 3, 30, tzinfo=UTC)
    assert review_required(n, (b,)) == () and review_required(n, (a, b, a)) == (
        a.xml_sha256,
    )
    assert a.current_status == b.current_status == n.current_status == "UNKNOWN"
    assert review_required(replace(n, version=99), (a,)) == (a.xml_sha256,)


def test_other_registry_and_law():
    n = notice()
    a = parse(event(PURCHASE, n.registry))
    assert review_required(replace(n, registry="1111111111111111111"), (a,)) == ()
    assert review_required(replace(n, law="223fz"), (a,)) == ()


def test_naive_time_not_guessed():
    assert parse(event(published="2026-12-06T10:00:00")).published_utc is None


@pytest.mark.parametrize(
    "mut",
    [
        lambda x: x.replace(b"0123456789012345678", b"123"),
        lambda x: x.replace(b"<purchaseNumber>", b'<purchaseNumber xmlns="urn:fake">'),
        lambda x: x.replace(
            b"</docNumber>", b"</docNumber><docNumber>OTHER</docNumber>"
        ),
        lambda x: x.replace(
            b"<responsibleDecisionInfo><decisionDate>2026-12-06</decisionDate></responsibleDecisionInfo>",
            b"",
        ),
        lambda x: x.replace(
            b"</epNotificationCancel>",
            f'<applicationInfo xmlns="{EP}"><appNumber>123</appNumber></applicationInfo></epNotificationCancel>'.encode(),
        ),
        lambda x: b"<!DOCTYPE export>" + x,
        lambda x: x.decode().encode("utf-16"),
    ],
)
def test_invalid(mut):
    with pytest.raises(ProjectionError):
        parse(mut(event()))


def test_type_scope():
    with pytest.raises(ProjectionError):
        parse(event(APPLICATION))
    with pytest.raises(ProjectionError):
        parse(event(PURCHASE), APPLICATION)
    with pytest.raises(ProjectionError):
        parse(event(PURCHASE), "purchaseNoticeCancel")


def test_archive_scope_and_hash():
    b = archive([("event.xml", event()), ("other.xml", event(APPLICATION))])
    with pytest.raises(ProjectionError):
        scan_events(b, digest(b), PURCHASE)
    with pytest.raises(ProjectionError):
        scan_events(b, "0" * 64, PURCHASE)
    with pytest.raises(ProjectionError):
        scan(b, digest(b), "44fz")
