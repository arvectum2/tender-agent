from dataclasses import replace
from hashlib import sha256

import pytest

from src.modules.daily_tender_run.soap_discovery.archive_document_inventory import (
    HOST223,
    HeldOriginal,
    inventory_from_notice,
    local_census,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import (
    NS223,
    TYPES223,
    ProjectionError,
)
from tests.soap_discovery.test_soap_projection import xml44, xml223

UID="a"*32
BYTES=b"%PDF-1.7\nfixture"
NS44C="http://zakupki.gov.ru/oos/common/1"
EP="http://zakupki.gov.ru/oos/EPtypes/1"
BASE="http://zakupki.gov.ru/oos/base/1"


def sha(b):
    return sha256(b).hexdigest()


def ref44(label=""):
    refs=f'<attachmentsInfo xmlns="{EP}"><attachmentInfo xmlns="{NS44C}"><publishedContentId>{UID}</publishedContentId><fileName>scope.pdf</fileName><fileSize>{len(BYTES)}</fileSize><url>https://int.zakupki.gov.ru/eis-integration/filestore/public/file/priz/{UID}</url><docKindInfo><code xmlns="{BASE}">POD</code>{label}</docKindInfo></attachmentInfo></attachmentsInfo>'
    return xml44().replace(b"</epNotificationEF2020>",refs.encode()+b"</epNotificationEF2020>")


def inventory44(raw):
    return inventory_from_notice(raw,held_notice_sha256=sha(raw),law="44fz",registry="0123456789012345678",edition=1,document_type="epNotificationEF2020")


def ref223(count="1",uid=UID,url=None):
    url=url or HOST223+uid
    content=f'<attachments xmlns="{NS223}"><totalDocumentsCount xmlns="{TYPES223}">{count}</totalDocumentsCount><document xmlns="{TYPES223}"><contentUid>{uid}</contentUid><fileName>spec.zip</fileName><url>{url}</url></document></attachments>'
    return xml223().replace(b"</purchaseNoticeData>",content.encode()+b"</purchaseNoticeData>")


def inventory223(raw):
    return inventory_from_notice(raw,held_notice_sha256=sha(raw),law="223fz",registry="32612345678",edition=1,document_type="purchaseNotice")


def test_optional_44_kind_label_does_not_discard_exact_ref():
    inv=inventory44(ref44())
    assert len(inv.refs)==1 and inv.refs[0].advertised_size==len(BYTES)
    assert inv.refs[0].review_reason is None
    item=HeldOriginal(inv.notice_sha256,inv.refs[0].url_sha256,inv.refs[0].name,sha(BYTES),len(BYTES),BYTES)
    assert local_census(inv,(item,),max_original_bytes=1000)["verified_local"]==1
    assert local_census(inv,(),max_original_bytes=1000)["unconfirmed"]==1
    for invalid in (replace(item,content=b"other"),replace(item,notice_sha256="b"*64)):
        with pytest.raises(ValueError):
            local_census(inv,(invalid,),max_original_bytes=1000)
    with pytest.raises(ValueError):
        local_census(inv,(item,item),max_original_bytes=1000)


def test_223_count_is_metadata_not_document_and_size_unknown():
    inv=inventory223(ref223())
    assert len(inv.refs)==1 and inv.refs[0].name=="spec.zip"
    assert inv.refs[0].advertised_size is None
    assert inv.refs[0].review_reason=="RI223_SIZE_AND_DOWNLOAD_UNVERIFIED"
    assert local_census(inv,(),max_original_bytes=1000)["unconfirmed"]==1


@pytest.mark.parametrize("bad",[ref223(count="2"),ref223(url=HOST223+"b"*32),ref223(uid="invalid")])
def test_223_unbound_or_count_conflict_is_not_zero(bad):
    with pytest.raises(ProjectionError):
        inventory223(bad)


def test_no_223_container_remains_unknown_not_zero():
    inv=inventory223(xml223())
    assert inv.refs is None
    out=local_census(inv,(),max_original_bytes=1000)
    assert out["declared"] is None and out["unconfirmed"] is None and out["current_live_verified"] is False
