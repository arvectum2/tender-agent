import json
from hashlib import sha256

import pytest

from src.modules.daily_tender_run.soap_discovery.nsi_descriptor import NSI_NS, SOAP_NS
from src.modules.daily_tender_run.soap_discovery.nsi_descriptor_receipt import (
    ENDPOINT,
    canonical,
    make_intent,
    review_receipt,
)

RID = "d5cec8ee-ec41-4432-971d-f5a209656cde"
CREATED = "2026-12-27T11:55:00+00:00"
SEALED = "2026-12-27T11:55:01+00:00"
OBSERVED = "2026-12-27T11:55:02+00:00"
TOKEN = "SYNTHETIC_NOT_REAL_TOKEN"
REQUEST = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    f'<s:Envelope xmlns:s="{SOAP_NS}" xmlns:n="{NSI_NS}">'
    f"<s:Header><individualPerson_token>{TOKEN}</individualPerson_token></s:Header>"
    f"<s:Body><n:getNsiRequest><index><id>{RID}</id><createDateTime>{CREATED}</createDateTime>"
    "<mode>PROD</mode></index><selectionParams><nsiCode44>nsiAllList</nsiCode44>"
    "<nsiKind>all</nsiKind></selectionParams></n:getNsiRequest></s:Body></s:Envelope>"
).encode()
RESPONSE = (
    f'<s:Envelope xmlns:s="{SOAP_NS}" xmlns:n="{NSI_NS}"><s:Body>'
    f"<n:getNsiResponse><refId>{RID}</refId>"
    "<archiveUrl>https://int.zakupki.gov.ru/synthetic.zip?secret=DO_NOT_PRINT</archiveUrl>"
    "</n:getNsiResponse></s:Body></s:Envelope>"
).encode()


def intent(raw=REQUEST, **kwargs):
    return make_intent(
        raw, **({"endpoint": ENDPOINT, "sealed_at_utc": SEALED} | kwargs)
    )


def receipt(raw, **kwargs):
    return review_receipt(
        raw,
        sha256(raw).hexdigest(),
        RESPONSE,
        **(
            {
                "endpoint": ENDPOINT,
                "http_status": 200,
                "observed_at_utc": OBSERVED,
                "evidence_kind": "SYNTHETIC_OFFLINE",
            }
            | kwargs
        ),
    )


def test_exact_request_receipt_hash_no_credentials_or_claims():
    raw = intent()
    parsed = json.loads(raw)
    assert parsed["request_sha256"] == sha256(REQUEST).hexdigest()
    assert TOKEN not in raw.decode()
    assert (parsed["post_cap"], parsed["archive_get_cap"], parsed["retry_cap"]) == (
        1,
        0,
        0,
    )
    v = receipt(raw)
    assert v["descriptor_state"] == "DESCRIPTOR_LINKS_OBSERVED" and v["link_count"] == 1
    assert v["response_sha256"] == sha256(RESPONSE).hexdigest()
    assert not any(
        v[k]
        for k in (
            "live_transport_attested",
            "owner_approval_attested",
            "catalog_verified",
            "market_complete",
            "automatic_get_allowed",
        )
    )
    assert "DO_NOT_PRINT" not in str(v) and TOKEN not in str(v)


def test_method_scope_and_sealed_clock_cannot_change():
    for bad in (
        REQUEST.replace(b"nsiAllList", b"nsiOrganization"),
        REQUEST.replace(b"<nsiKind>all", b"<nsiKind>inc"),
        REQUEST.replace(b"getNsiRequest", b"getDocsByOrgRegionRequest"),
        REQUEST.replace(b"PROD", b"TEST"),
        REQUEST.replace(TOKEN.encode(), b""),
        REQUEST.replace(b"</selectionParams>", b"<extra>foo</extra></selectionParams>"),
    ):
        with pytest.raises(ValueError):
            intent(bad)
    for override in (
        {"endpoint": "https://int44.zakupki.gov.ru/eis-integration/services/getDocsIP"},
        {"sealed_at_utc": "2026-12-27T11:54:59+00:00"},
    ):
        with pytest.raises(ValueError):
            intent(**override)


def test_receipt_rejects_tampered_or_late_intent():
    raw = intent()
    with pytest.raises(ValueError):
        review_receipt(
            raw,
            "0" * 64,
            RESPONSE,
            endpoint=ENDPOINT,
            http_status=200,
            observed_at_utc=OBSERVED,
            evidence_kind="SYNTHETIC_OFFLINE",
        )
    for delta in (
        {"post_cap": True},
        {"archive_get_cap": 1},
        {"retry_cap": 1},
        {"endpoint": "https://evil.invalid/"},
        {"selection": {"nsiCode44": "guess"}},
    ):
        with pytest.raises(ValueError):
            receipt(canonical(json.loads(raw) | delta))
    for override in (
        {"observed_at_utc": CREATED},
        {"http_status": True},
        {"evidence_kind": "LIVE_VERIFIED"},
    ):
        with pytest.raises(ValueError):
            receipt(raw, **override)


def test_http_failure_never_promotes_valid_xml_bytes():
    v = receipt(intent(), http_status=429, evidence_kind="RETAINED_UNATTESTED")
    assert v["descriptor_state"] == "REVIEW"
    assert v["link_count"] is None and not v["request_ref_equal"]
    assert not v["catalog_verified"] and not v["automatic_get_allowed"]


def test_reject_request_mixed_content_and_foreign_attributes():
    for changed in (
        REQUEST.replace(b"<s:Envelope ", b'<s:Envelope synthetic="x" '),
        REQUEST.replace(b"<s:Body>", b'<s:Body synthetic="x">'),
        REQUEST.replace(b"<index>", b"<index>unexpected"),
        REQUEST.replace(b"</id>", b"</id>unexpected"),
        REQUEST.replace(b"<selectionParams>", b"<selectionParams>unexpected"),
        REQUEST.replace(b"</nsiKind>", b"</nsiKind>unexpected"),
    ):
        with pytest.raises(ValueError, match="mixed content or attributes"):
            intent(changed)
    assert (
        json.loads(intent(REQUEST.replace(b"<index>", b"<index>  ")))["request_id"]
        == RID
    )
