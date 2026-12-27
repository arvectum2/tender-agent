from src.modules.daily_tender_run.soap_discovery.nsi_descriptor import (
    NSI_NS,
    SOAP_NS,
    inspect_descriptor,
)

RID = "d5cec8ee-ec41-4432-971d-f5a209656cde"
URL = "https://int.zakupki.gov.ru/dstore/ip/download/NSI/file.zip?token=SYNTHETIC"


def envelope(value, *, header=""):
    return (
        f'<s:Envelope xmlns:s="{SOAP_NS}" xmlns:e="{NSI_NS}">'
        f"<s:Header>{header}</s:Header><s:Body>{value}</s:Body></s:Envelope>"
    ).encode()


def response(url=URL, *, ref=RID, extra=""):
    return (
        f"<e:getNsiResponse><index><refId>{ref}</refId></index>"
        f"<dataInfo><archiveUrl>{url}</archiveUrl></dataInfo>{extra}"
        "</e:getNsiResponse>"
    )


def test_exact_descriptor_no_market_or_get_claim():
    raw = envelope(response())
    v = inspect_descriptor(raw, RID)
    assert v["state"] == "DESCRIPTOR_LINKS_OBSERVED" and v["link_count"] == 1
    assert v["request_ref_equal"]
    assert not any(
        v[k] for k in ("catalog_verified", "market_complete", "automatic_get_allowed")
    )
    assert "SYNTHETIC" not in str(v)


def test_enum_must_not_truncate_links():
    v = inspect_descriptor(
        envelope(
            response(extra="<archiveUrl>https://zakupki.gov.ru/other.zip</archiveUrl>")
        ),
        RID,
    )
    assert v["link_count"] == 2 and not v["automatic_get_allowed"]


def test_reject_identity_reference_and_outside_links():
    for raw in (
        envelope(response(ref="other")),
        envelope(response(extra=f"<refId>{RID}</refId>")),
        envelope(response(), header=f"<archiveUrl>{URL}</archiveUrl>"),
        envelope(response() + response()),
        envelope("<e:getNsiRequest/>"),
        envelope(response().replace("e:getNsiResponse", "getNsiResponse")),
    ):
        v = inspect_descriptor(raw, RID)
        assert v["state"] == "REVIEW" and v["link_count"] is None


def test_link_origin_fault_and_provider_contradictions():
    for url in (
        "http://zakupki.gov.ru/a.zip",
        "https://zakupki.gov.ru.evil/a.zip",
        "https://u@zakupki.gov.ru/a.zip",
        " https://zakupki.gov.ru/a.zip",
        "https://zakupki.gov.ru/a.zip#fragment",
    ):
        assert inspect_descriptor(envelope(response(url)), RID)["state"] == "REVIEW"
    for extra in (
        "<errorInfo/>",
        "<noData>true</noData>",
        f"<archiveUrl>{URL}</archiveUrl>",
    ):
        assert (
            inspect_descriptor(envelope(response(extra=extra)), RID)["state"]
            == "REVIEW"
        )
    assert inspect_descriptor(envelope("<s:Fault/>"), RID)["reason"] == "SOAP_FAULT"


def test_malformed_forbidden_no_ref_or_link_is_review():
    for raw in (
        b"not xml",
        b"<!DOCTYPE x><x/>",
        b'<?xml version="1.0" encoding="ISO-8859-1"?>' + envelope(response()),
        envelope("<e:getNsiResponse/>"),
        envelope(response("")),
        b"x" * (2 * 1024 * 1024 + 1),
    ):
        assert inspect_descriptor(raw, RID)["state"] == "REVIEW"


def test_foreign_namespace_and_envelope_order_rejected():
    raw = envelope(response())
    for altered in (
        raw.replace(b"<refId>", b'<evil:refId xmlns:evil="urn:foreign">').replace(
            b"</refId>", b"</evil:refId>"
        ),
        raw.replace(
            b"<archiveUrl>", b'<evil:archiveUrl xmlns:evil="urn:foreign">'
        ).replace(b"</archiveUrl>", b"</evil:archiveUrl>"),
        raw.replace(b"</s:Body>", b'</s:Body><evil:Body xmlns:evil="urn:foreign"/>'),
        envelope(
            response(extra='<evil:noData xmlns:evil="urn:foreign">false</evil:noData>')
        ),
        raw.replace(b"</s:Body>", b"</s:Body><s:Header/>"),
    ):
        assert inspect_descriptor(altered, RID)["state"] == "REVIEW"
    qualified = raw.replace(b"<refId>", b"<e:refId>").replace(
        b"</refId>", b"</e:refId>"
    )
    qualified = qualified.replace(b"<archiveUrl>", b"<e:archiveUrl>").replace(
        b"</archiveUrl>", b"</e:archiveUrl>"
    )
    assert inspect_descriptor(qualified, RID)["state"] == "DESCRIPTOR_LINKS_OBSERVED"
