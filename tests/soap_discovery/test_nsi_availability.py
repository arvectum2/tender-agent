import pytest

from src.modules.daily_tender_run.soap_discovery.nsi_availability import (
    CODES,
    EXPORT,
    TYPES,
    read_availability,
)

from .test_nsi_archive_once import NAME, archive


def sample(mutate=lambda text: text):
    rows = []
    for i, code in enumerate(CODES):
        flag = "true" if i == 0 else "false"
        rows.append(
            f"<e:nsiAllList><t:code>{code}</t:code><t:name>{code}</t:name>"
            f"<t:isAvailableForServices>{flag}</t:isAvailableForServices>"
            f"<t:dsAllUnloading>{flag}</t:dsAllUnloading><t:dsIncUnloading>{flag}</t:dsIncUnloading>"
            "<t:as2Unloading>false</t:as2Unloading><t:isActual>true</t:isActual></e:nsiAllList>"
        )
    xml = f'<e:export xmlns:e="{EXPORT}" xmlns:t="{TYPES}"><e:nsiAllList>{"".join(rows)}</e:nsiAllList></e:export>'
    return archive(mutate(xml).encode())


def test_actual_flags_no_authority_or_automatic_request():
    v = read_availability(sample(), NAME)
    assert v["rows"]["nsiAllList"]["conservative_full_service_candidate"]
    assert not v["rows"]["nsiCustomerRegions"]["conservative_full_service_candidate"]
    assert not v["regional_catalog_verified"] and not v["law_223_catalog_verified"]
    assert (
        not v["flags_normative_semantics_verified"]
        and not v["automatic_request_allowed"]
    )


def test_bad_field_namespace_duplicate_or_bool_denied():
    for mutation in (
        lambda s: s.replace(
            "<t:code>nsiAllList</t:code>",
            '<x:code xmlns:x="urn:foreign">nsiAllList</x:code>',
        ),
        lambda s: s.replace(
            "<t:code>nsiDocumentTypes</t:code>", "<t:code>nsiAllList</t:code>"
        ),
        lambda s: s.replace(
            "<t:isActual>true</t:isActual>", "<t:isActual>1</t:isActual>"
        ),
        lambda s: s.replace("<t:dsAllUnloading>false</t:dsAllUnloading>", ""),
    ):
        with pytest.raises(ValueError):
            read_availability(sample(mutation), NAME)
