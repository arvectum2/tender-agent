"""Finite private worker exit protocol. Never serialize exception text or URLs."""

from enum import IntEnum

from src.modules.daily_tender_run.soap_discovery.resumable import CollectionHold
from src.modules.daily_tender_run.soap_discovery.soap_projection import ProjectionError


class Failure(IntEnum):
    UNCLASSIFIED = 1
    ADMISSION_REJECTED = 10
    SETTINGS_REJECTED = 11
    STORE_IO = 12
    EVIDENCE_REVIEW = 13
    ARCHIVE_INVALID = 14
    LISTING_BUDGET = 15
    LISTING_INVALID = 16
    LISTING_NO_DATA = 17
    LISTING_PROVIDER_ERROR = 18
    LISTING_NO_ARCHIVE = 19
    LISTING_RESPONSE_INVALID = 20
    LISTING_SOAP_FAULT = 21
    LISTING_HTTP_AUTH = 22
    LISTING_HTTP_RATE_LIMIT = 23
    LISTING_HTTP_ERROR = 24
    LISTING_TLS = 25
    LISTING_TIMEOUT = 26
    LISTING_NETWORK = 27
    LISTING_POLICY = 28
    LISTING_SIZE = 29
    LISTING_UNCLASSIFIED = 30
    DOWNLOAD_HTTP_AUTH = 31
    DOWNLOAD_HTTP_RATE_LIMIT = 32
    DOWNLOAD_HTTP_ERROR = 33
    DOWNLOAD_TLS = 34
    DOWNLOAD_TIMEOUT = 35
    DOWNLOAD_NETWORK = 36
    DOWNLOAD_POLICY = 37
    DOWNLOAD_SIZE = 38
    DOWNLOAD_UNCLASSIFIED = 39
    DOWNLOAD_HTTP_TRANSIENT = 41
    DOWNLOAD_URL_GONE = 42


class FailureHold(CollectionHold):
    def __init__(self, code: Failure, *, access_failure=None):
        if type(code) is not Failure:
            raise TypeError("failure_code")
        self.code = code
        self.access_failure = access_failure
        super().__init__(code.name)


ADMISSION = frozenset(
    [
        "cycle_busy",
        "cycle_lock_identity",
        "cycle_lock_changed",
        "worker_lock",
        "worker_lock_unheld",
        "worker_lock_not_owned",
        "pinned_admission_required",
        "plan_identity",
        "plan_scope",
        "plan_scope_or_clock",
        "plan_window_ended",
        "governor_identity",
        "governor_hold",
        "parent_changed",
        "admission_deadline",
        "admission_changed",
        "disk_admission",
        "future_intent",
        "existing_attempt",
        "archive_only_scope",
        "archive_only_existing_listing_required",
        "archive_only_pending_changed",
        "archive_only_no_relist",
        "archive_only_listing_forbidden",
    ]
)
EVIDENCE = frozenset(
    [
        "record_mismatch",
        "listing_unknown",
        "listing_binding",
        "listing_identity",
        "attempt_age_or_scope",
        "nonprefix_progress",
        "archive_identity",
        "archive_binding",
        "download_unknown",
        "resume_review_required",
        "listing_changed",
        "missing_url",
        "byte_budget",
        "duplicate_archive",
        "verification_failed",
        "receipt_mismatch",
        "provider_generation_unverified",
        "batch_budget",
        "unresolved_attempt",
        "file_identity_or_cap",
        "file_changed",
        "directory_identity",
        "directory_permissions",
        "receipt_binding",
        "manifest",
    ]
)
TRANSPORT = {
    "http_auth": "HTTP_AUTH",
    "http_rate_limit": "HTTP_RATE_LIMIT",
    "http_status": "HTTP_ERROR",
    "tls_policy": "TLS",
    "tls_error": "TLS",
    "transport_timeout": "TIMEOUT",
    "transport_error": "NETWORK",
    "origin_rejected": "POLICY",
    "redirect_rejected": "POLICY",
    "size_cap": "SIZE",
    "size_cap_or_truncation": "SIZE",
    "soap_cap": "SIZE",
}


def known_reason(exc):
    if type(exc) is CollectionHold and len(exc.args) == 1 and type(exc.args[0]) is str:
        return exc.args[0]
    return None


def failure_code(exc):
    if type(exc) is FailureHold and type(exc.code) is Failure:
        return exc.code
    reason = known_reason(exc)
    if reason in ADMISSION:
        return Failure.ADMISSION_REJECTED
    if reason == "official_settings":
        return Failure.SETTINGS_REJECTED
    if reason == "listing_budget":
        return Failure.LISTING_BUDGET
    if reason in ("listing_invalid", "listing_duplicate"):
        return Failure.LISTING_INVALID
    if reason == "provider_incomplete":
        return Failure.LISTING_PROVIDER_ERROR
    if reason in EVIDENCE:
        return Failure.EVIDENCE_REVIEW
    if isinstance(exc, ProjectionError):
        return Failure.ARCHIVE_INVALID
    if isinstance(exc, OSError):
        return Failure.STORE_IO
    return Failure.UNCLASSIFIED


def transport_code(exc, *, listing):
    code = failure_code(exc)
    if code is Failure.ADMISSION_REJECTED or type(exc) is FailureHold:
        return code
    reason = known_reason(exc)
    phase = "LISTING" if listing else "DOWNLOAD"
    if reason in TRANSPORT:
        return Failure[phase + "_" + TRANSPORT[reason]]
    if isinstance(exc, TimeoutError):
        return Failure[phase + "_TIMEOUT"]
    if listing and reason in (
        "soap_xml_forbidden",
        "soap_response_identity",
        "soap_archive_scope",
    ):
        return Failure.LISTING_RESPONSE_INVALID
    return Failure[phase + "_UNCLASSIFIED"]
