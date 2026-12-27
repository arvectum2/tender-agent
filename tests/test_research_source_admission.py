from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from scripts.research.source_admission import (
    AdmissionRecord,
    AdmissionState,
    AuthClass,
    CandidateScope,
    EvidencePin,
    OperationKind,
    ReadOperation,
    WriterAssignment,
    check_recorded_scope,
    check_single_authority_writers,
)

NOW = datetime(2026, 12, 27, tzinfo=UTC)
SCOPE = "1" * 64
EVIDENCE = EvidencePin("https://official.invalid/terms", "a" * 64, NOW)
OP = ReadOperation(OperationKind.LIST, "POST", "official.invalid", "/list", 1, 1000)


def admitted(**changes):
    data = {
        "source_id": "eis",
        "authority_id": "eis",
        "tenant_id": "public",
        "organization_id": "arvectum",
        "profile_id": "arvectum-it",
        "namespace": "44fz",
        "state": AdmissionState.ADMITTED,
        "operator_terms": EVIDENCE,
        "read_interface": EVIDENCE,
        "access_cost": EVIDENCE,
        "cost_rub": Decimal("0.00"),
        "auth_class": AuthClass.PUBLIC_READ,
        "credential_ref": None,
        "approved_scope_sha256": SCOPE,
        "owner_decision_sha256": "2" * 64,
        "independent_review_sha256": "3" * 64,
        "admitted_utc": NOW,
        "expires_utc": NOW + timedelta(hours=1),
        "authority_hosts": ("official.invalid",),
        "operations": (OP,),
        "min_interval_seconds": 1800,
        "max_total_calls": 2,
        "max_total_bytes": 2000,
        "max_elapsed_seconds": 60,
        "max_storage_bytes": 3000,
    }
    data.update(changes)
    return AdmissionRecord(**data)


def test_candidate_not_authority():
    candidate = CandidateScope("rts", "rts", "unknown", "arvectum", "arvectum-it", None)
    assert candidate.state is AdmissionState.NOT_ADMITTED
    with pytest.raises(ValueError):
        replace(candidate, state=AdmissionState.ADMITTED)
    with pytest.raises(ValueError):
        admitted(source_id="eat", namespace="procedure")
    with pytest.raises(ValueError):
        admitted(source_id="rts", namespace="procedure")


@pytest.mark.parametrize(
    "value",
    [None, 0, True, Decimal("0.01"), Decimal(-1), Decimal("NaN"), Decimal("Infinity")],
)
def test_cost_zero_only(value):
    with pytest.raises(ValueError):
        admitted(cost_rub=value)


@pytest.mark.parametrize(
    "changes",
    [
        {"namespace": "procedure"},
        {"operator_terms": None},
        {"owner_decision_sha256": ""},
        {"independent_review_sha256": "not-a-digest"},
        {"auth_class": "PUBLIC_READ"},
        {"credential_ref": "raw-password"},
        {"auth_class": AuthClass.OWNER_AUTHORIZED_READ},
        {"min_interval_seconds": True},
        {"max_total_calls": 0},
        {"max_total_bytes": 999},
        {"max_elapsed_seconds": -1},
        {"max_storage_bytes": False},
        {"concurrency": 2},
        {"concurrency": True},
        {"honor_retry_after": False},
        {"unknown_requires_review": False},
        {"operations": (OP, OP)},
        {"authority_hosts": ("foreign.invalid",)},
        {"expires_utc": NOW},
        {"admitted_utc": NOW.replace(tzinfo=None)},
        {"operator_terms": replace(EVIDENCE, observed_utc=NOW + timedelta(seconds=1))},
    ],
)
def test_bad_admission(changes):
    with pytest.raises((ValueError, TypeError)):
        admitted(**changes)


@pytest.mark.parametrize(
    "route", ["//x", "/../x", "/x?key=foo", "/x#frag", "/x/%2e%2e", "x"]
)
def test_unsafe_route(route):
    with pytest.raises(ValueError):
        replace(OP, route=route)


@pytest.mark.parametrize(
    "locator",
    [
        "http://official.invalid/terms",
        "https://user:pass@official.invalid/terms",
        "https://official.invalid/terms?token=x",
        "https://official.invalid/terms#x",
        "https://official.invalid:444/terms",
        "https://official.invalid/terms%00",
        "https://official.invalid/terms%1f",
        "https://official.invalid/terms%7f",
        "https://official.invalid/terms%5c",
        "https://official.invalid/terms" + chr(92) + "x",
        "https://official.invalid/terms%zz",
    ],
)
def test_invalid_locator(locator):
    with pytest.raises(ValueError):
        replace(EVIDENCE, locator=locator)


def test_recorded_metadata_not_foreign_scope_or_operation():
    r = admitted()
    args = {
        "scope_sha256": SCOPE,
        "operation": OP,
        "profile_id": "arvectum-it",
        "authority_id": "eis",
        "source_id": "eis",
        "tenant_id": "public",
        "organization_id": "arvectum",
        "namespace": "44fz",
    }
    check_recorded_scope(r, NOW, **args)
    for change in (
        {"scope_sha256": "0" * 64},
        {"authority_id": "other"},
        {"profile_id": "sionika-electrical"},
        {"source_id": "mos_portal"},
        {"tenant_id": "other"},
        {"organization_id": "sionika"},
        {"namespace": "223fz"},
        {"operation": replace(OP, host="foreign.invalid")},
        {"operation": replace(OP, max_calls=2)},
    ):
        with pytest.raises(ValueError):
            check_recorded_scope(r, NOW, **(args | change))
    with pytest.raises(ValueError):
        check_recorded_scope(r, NOW + timedelta(hours=1), **args)
    with pytest.raises(ValueError):
        check_recorded_scope(r, NOW - timedelta(seconds=1), **args)


def test_shared_writer_separate_profiles_and_scope():
    a = admitted()
    b = admitted(
        profile_id="sionika-electrical",
        organization_id="sionika",
        namespace="223fz",
        approved_scope_sha256="4" * 64,
    )
    check_single_authority_writers(
        (WriterAssignment("one", a), WriterAssignment("one", b))
    )
    with pytest.raises(ValueError, match="duplicate authority"):
        check_single_authority_writers(
            (WriterAssignment("one", a), WriterAssignment("two", b))
        )
    with pytest.raises(ValueError, match="conflicting source authority"):
        check_single_authority_writers(
            (
                WriterAssignment("one", a),
                WriterAssignment(
                    "two",
                    replace(
                        b,
                        authority_id="alias",
                        authority_hosts=("other.invalid",),
                        operations=(replace(OP, host="other.invalid"),),
                    ),
                ),
            )
        )
    with pytest.raises(ValueError, match="conflicting authority host"):
        check_single_authority_writers(
            (
                WriterAssignment("one", a),
                WriterAssignment(
                    "two",
                    replace(
                        b, source_id="etp_gpb", namespace="etp", authority_id="alias"
                    ),
                ),
            )
        )
    for duplicate in (a, replace(a, max_total_calls=1)):
        with pytest.raises(ValueError, match="duplicate recorded scope"):
            check_single_authority_writers(
                (
                    WriterAssignment("one", a),
                    WriterAssignment("one", duplicate),
                )
            )


def test_authorized_reference_is_digest_only_and_explicit():
    rec = admitted(
        auth_class=AuthClass.EXISTING_OFFICIAL_SERVICE, credential_ref="c" * 64
    )
    assert rec.credential_ref == "c" * 64
    with pytest.raises(ValueError):
        admitted(auth_class=AuthClass.OWNER_AUTHORIZED_READ, credential_ref="secret")
    with pytest.raises(ValueError):
        admitted(auth_class=AuthClass.PUBLIC_READ, credential_ref="c" * 64)
