import io
import json
import zipfile
from hashlib import sha256
from xml.etree import ElementTree as ET

import pytest

from scripts import run_eis_nsi_archive_once as a
from scripts import run_eis_nsi_descriptor_once as p
from src.modules.daily_tender_run.soap_discovery.nsi_archive import (
    descriptor_link,
    inspect_archive,
)
from src.modules.daily_tender_run.soap_discovery.nsi_descriptor import NSI_NS, SOAP_NS
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    js,
    put,
)

from .test_nsi_descriptor_once import NOW, TOKEN, args, deny, fixture, staged  # noqa: F401

NAME = "nsiAllList_all_20261226020138_0.xml.zip"
URL = "https://int.zakupki.gov.ru/opaque?token=SYNTHETIC_PRIVATE"
XML = b"<nsiAllList><entry><nsiCode>nsiRegion</nsiCode><nsiName>\xd0\xa0\xd0\xb5\xd0\xb3\xd0\xb8\xd0\xbe\xd0\xbd</nsiName></entry></nsiAllList>"


def archive(xml=XML, member=NAME[:-4]):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(member, xml)
    return b.getvalue()


def body(rid, name=NAME, url=URL):
    return (
        f'<s:Envelope xmlns:s="{SOAP_NS}" xmlns:n="{NSI_NS}"><s:Body>'
        f"<n:getNsiResponse><index><refId>{rid}</refId></index><dataInfo><nsiArchiveInfo>"
        f"<archiveUrl>{url}</archiveUrl><archiveName>{name}</archiveName>"
        "</nsiArchiveInfo></dataInfo></n:getNsiResponse></s:Body></s:Envelope>"
    ).encode()


@pytest.fixture
def prepared(fixture):  # noqa: F811
    q, h, policy, pin = fixture

    def post(endpoint, headers, payload, cap):
        rid = ET.fromstring(payload).find(".//id").text
        return body(rid), "application/xml"

    result = p.run_once(policy, pin, execute=True, request=post, **args())
    assert result["shadow_interlock_released"]
    prior = policy.parent
    root = prior.parent / "archive-get"
    root.mkdir(mode=0o700)
    put(root / "pilot.lock", b"")
    sp = json.loads(policy.read_bytes())
    cfg = {
        "schema": a.SCHEMA,
        "max_get": 1,
        "max_post": 0,
        "retry_cap": 0,
        "max_archive_bytes": a.MAX_ZIP,
        "prior_root": str(prior),
        "prior_pins": {
            n: sha256((prior / n).read_bytes()).hexdigest() for n in a.PRIOR
        },
        "link_sha256": sha256(URL.encode()).hexdigest(),
        "archive_name": NAME,
        "shadow_policy": sp["shadow_policy"],
        "shadow_policy_sha256": sp["shadow_policy_sha256"],
        "shared_hold_on_unknown": True,
    }
    dst = root / "policy.json"
    put(dst, js(cfg))
    return q, h, dst, sha256(js(cfg)).hexdigest()


def test_exact_archive_candidate_only_and_wrong_member_denied():
    r = inspect_archive(archive(), NAME)
    assert r["candidate_descriptor_codes"] == ["nsiRegion"]
    assert not r["catalog_verified"] and not r["automatic_get_allowed"]
    for raw in (
        b"not ZIP",
        archive(member="else.xml"),
        archive(xml=b"<!DOCTYPE x><x/>"),
    ):
        with pytest.raises((ValueError, zipfile.BadZipFile)):
            inspect_archive(raw, NAME)


def test_link_and_named_archive_pin_wrong_rejected():
    rid = "d5cec8ee-ec41-4432-971d-f5a209656cde"
    assert (
        descriptor_link(body(rid), rid, sha256(URL.encode()).hexdigest(), NAME) == URL
    )
    with pytest.raises(ValueError):
        descriptor_link(body(rid), rid, "0" * 64, NAME)
    with pytest.raises(ValueError):
        descriptor_link(
            body(rid, name="other.zip"), rid, sha256(URL.encode()).hexdigest(), NAME
        )


def test_dry_and_one_exact_GET_no_repeat(prepared):
    _q, h, path, pin = prepared
    dry = a.run(path, pin, request=deny, settings_factory=deny, clock=lambda: NOW)
    assert dry["status"] == "DRY_READY" and dry["provider_calls"] == 0
    assert not (path.parent / "intent.json").exists()
    calls = []

    def get(url, headers, body, cap):
        assert url == URL and headers["individualPerson_token"] == TOKEN
        assert body is None and cap == a.MAX_ZIP
        assert (h / "HOLD").exists() and (path.parent / "dispatch.json").exists()
        assert TOKEN not in (path.parent / "intent.json").read_text()
        calls.append(1)
        return archive(), "application/zip"

    r = a.run(path, pin, execute=True, request=get, **args())
    assert (
        r["status"] == "DESCRIPTOR_XML_OBSERVED"
        and r["archive_get_dispatch_count"] == 1
    )
    assert r["post_dispatch_count"] == 0 and r["shadow_interlock_released"]
    assert URL not in str(r) and TOKEN not in str(r) and not r["catalog_verified"]
    with pytest.raises(CollectionHold, match="prior_get_attempt"):
        a.run(path, pin, execute=True, request=get, **args())
    assert calls == [1]


def test_bad_zip_retained_shared_hold_no_retry(prepared):
    _, h, path, pin = prepared

    def get(*a):
        return b"not ZIP", "text/html"

    r = a.run(path, pin, execute=True, request=get, **args())
    assert r["status"] == "HOLD" and (h / "HOLD").exists()
    assert (path.parent / "descriptor.zip").read_bytes() == b"not ZIP"
    assert not r["shadow_interlock_released"]
    with pytest.raises(CollectionHold, match="prior_get_attempt"):
        a.run(path, pin, execute=True, request=deny, **args())
