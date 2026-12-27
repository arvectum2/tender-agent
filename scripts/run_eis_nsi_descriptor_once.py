#!/usr/bin/env python3
"""One prospective approved NSI descriptor POST; offline preview is default."""

import argparse
import json
import os
import stat
import sys
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_dtr_soap_shadow import (
    END,
    fresh_plan,
    journal_complete,
    preflight_publication_clock,
    unsafe,
)
from scripts.run_soap_full_queue_pilot import pilot_lock
from src.modules.daily_tender_run.soap_discovery.backlog import load_plan
from src.modules.daily_tender_run.soap_discovery.generations import GenerationQueue
from src.modules.daily_tender_run.soap_discovery.nsi_descriptor import (
    MAX_RESPONSE_BYTES,
    NSI_NS,
)
from src.modules.daily_tender_run.soap_discovery.nsi_descriptor_receipt import (
    ENDPOINT,
    make_intent,
    review_receipt,
)
from src.modules.daily_tender_run.soap_discovery.official_transport import fetch
from src.modules.daily_tender_run.soap_discovery.queue_runner import closed_day, inspect
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    js,
    put,
    read,
    syncdir,
)
from src.modules.daily_tender_run.soap_discovery.runner import (
    cycle_lock,
    governor_limit,
    queue_disk_admitted,
)
from src.modules.tender_operator_agent_demo.settings import ZakupkiSoapSettings
from src.modules.tender_operator_agent_demo.zakupki_soap_templates import (
    build_get_nsi_envelope,
)

SCHEMA = "tender.eis-nsi-descriptor-one-post-policy/1"
FILES = (
    "intent.json",
    "dispatch.json",
    "response.xml",
    "receipt.json",
    "shadow-interlock.json",
    "shadow-interlock-release.json",
    "shadow-interlock-release-confirmed.json",
)
SAFE_ERRORS = {
    "http_auth",
    "http_rate_limit",
    "http_status",
    "tls_error",
    "transport_timeout",
    "transport_error",
    "redirect_rejected",
    "size_cap",
    "size_cap_or_truncation",
    "capture_clock_regressed",
    "response_media",
}


def digest(raw):
    return sha256(raw).hexdigest()


def load_policy(path, pin):
    directory(path.parent)
    raw = read(path, 65536)
    if digest(raw) != pin:
        raise CollectionHold("policy_pin")
    d = json.loads(raw)
    if (
        js(d) != raw
        or set(d)
        != {
            "schema",
            "endpoint",
            "selection",
            "max_post",
            "max_archive_get",
            "retry_cap",
            "max_response_bytes",
            "shadow_policy",
            "shadow_policy_sha256",
            "shared_hold_on_unknown",
        }
        or d["schema"] != SCHEMA
        or d["shared_hold_on_unknown"] is not True
        or d["endpoint"] != ENDPOINT
        or d["selection"] != {"nsiCode44": "nsiAllList", "nsiKind": "all"}
        or any(
            type(d[k]) is not int
            for k in ("max_post", "max_archive_get", "retry_cap", "max_response_bytes")
        )
        or (
            d["max_post"],
            d["max_archive_get"],
            d["retry_cap"],
            d["max_response_bytes"],
        )
        != (1, 0, 0, MAX_RESPONSE_BYTES)
    ):
        raise CollectionHold("policy_scope")
    shadow = Path(d["shadow_policy"])
    directory(shadow.parent)
    if path.parent == shadow.parent or not shadow.is_absolute():
        raise CollectionHold("separate_receipt_custody")
    raw = read(shadow, 65536)
    if digest(raw) != d["shadow_policy_sha256"]:
        raise CollectionHold("shadow_policy_pin")
    return shadow, json.loads(raw)


def settings_payload(settings, now):
    if (
        not settings.configured
        or not settings.individual_mode
        or settings.individual_base_url != ENDPOINT
        or settings.individual_namespace != NSI_NS
        or settings.token_header_name != "individualPerson_token"
        or settings.mode != "PROD"
        or not settings.disable_proxy_for_eis
        or settings.trust_env_proxy
    ):
        raise CollectionHold("official_settings")
    payload = build_get_nsi_envelope(
        token=settings.token,
        namespace=settings.individual_namespace,
        token_header_name=settings.token_header_name,
        request_id=str(uuid4()),
        created_time=now.isoformat(),
        mode=settings.mode,
        nsi_code44="nsiAllList",
        nsi_kind="all",
    ).encode()
    headers = {"Content-Type": settings.content_type, "User-Agent": settings.user_agent}
    if settings.use_soap_action and settings.soap_action_uri:
        headers["SOAPAction"] = settings.soap_action_uri
    return payload, headers


def ready_shadow(home, policy, now):
    if any(os.path.lexists(home / n) for n in ("STOP", "HOLD")):
        raise CollectionHold("shadow_stopped")
    preflight_publication_clock(home, now)
    reports = Path(policy["reports_root"])
    journal = home / "journal"
    for d in (reports, journal):
        directory(d)
    if any(
        not journal_complete(e, reports, now=now)
        for e in journal.iterdir()
        if e.name.startswith("tick-")
    ):
        raise CollectionHold("shadow_journal_pending")


def admit_queue(root, pin, policy, now):
    if load_plan(root, pin, full=True).last_day < min(END, closed_day(now)):
        raise CollectionHold("shadow_roll_due")
    before, eligible = inspect(root, pin, GenerationQueue(root / "store"), now)
    if (
        eligible
        or before["rate_limit_until_utc"]
        or any(
            unsafe(c) or c["status"] not in {"VERIFIED", "NOT_DUE"}
            for c in before["cells"]
        )
    ):
        raise CollectionHold("shadow_queue_not_idle")
    gov = governor_limit(read(Path(policy["governor"]), 65536), now)
    if not gov or not queue_disk_admitted(root):
        raise CollectionHold("resource_governor")
    return gov


def interlock_before_dispatch(home, work, intent, now):
    # Existing shadow honors HOLD. Same owner-approved operation covers
    # this provisional marker; a failure/crash must retain it, not let a
    # later worker continue against an unknown provider rate-limit.
    marker = js(
        {
            "schema": "tender.eis-nsi-shared-interlock/1",
            "intent_sha256": digest(intent),
            "created_utc": now.isoformat(),
            "reason": "NSI_ONE_DESCRIPTOR_IN_FLIGHT_OR_REVIEW_REQUIRED",
        }
    )
    put(work / "shadow-interlock.json", marker)
    target = home / "HOLD"
    put(target, marker)
    identity = target.lstat()
    if read(target, 65536) != marker:
        raise CollectionHold("interlock_changed")
    return marker, identity


def release_interlock(home, work, marker, identity, receipt, now):
    target = home / "HOLD"
    # Never clear another operator's or observer's marker. Retain the
    # exact released content and receipt pins locally, before unlink.
    observed = datetime.fromisoformat(json.loads(receipt)["review"]["observed_at_utc"])
    if now < observed:
        raise CollectionHold("release_clock_regressed")
    current = target.lstat()
    if (
        not stat.S_ISREG(current.st_mode)
        or not os.path.samestat(identity, current)
        or read(target, 65536) != marker
        or (identity.st_mtime_ns, identity.st_ctime_ns)
        != (current.st_mtime_ns, current.st_ctime_ns)
        or not os.path.samestat(identity, target.lstat())
    ):
        raise CollectionHold("interlock_changed")
    put(
        work / "shadow-interlock-release.json",
        js(
            {
                "schema": "tender.eis-nsi-shared-interlock-release/1",
                "interlock_sha256": digest(marker),
                "receipt_sha256": digest(receipt),
                "status": "RELEASE_INTENT",
                "release_intent_utc": now.isoformat(),
            }
        ),
    )
    if not os.path.samestat(identity, target.lstat()) or read(target, 65536) != marker:
        raise CollectionHold("interlock_changed")
    target.unlink()
    syncdir(home)
    if os.path.lexists(target):
        raise CollectionHold("interlock_replaced")
    put(
        work / "shadow-interlock-release-confirmed.json",
        js(
            {
                "schema": "tender.eis-nsi-shared-interlock-release-confirmed/1",
                "interlock_sha256": digest(marker),
                "receipt_sha256": digest(receipt),
                "status": "OWN_INTERLOCK_ABSENT_AFTER_RELEASE",
            }
        ),
    )


def run_once(
    path,
    pin,
    *,
    execute=False,
    request=fetch,
    settings_factory=ZakupkiSoapSettings.from_env,
    clock=lambda: datetime.now(UTC),
):
    path = Path(path)
    shadow, policy = load_policy(path, pin)
    home = shadow.parent
    work = path.parent
    root = Path(policy["queue_root"])
    directory(root)
    vfs = os.statvfs(work)
    if vfs.f_bavail * vfs.f_frsize < MAX_RESPONSE_BYTES + 1024 * 1024:
        raise CollectionHold("receipt_disk")
    with pilot_lock(home), pilot_lock(work):
        if load_policy(path, pin) != (shadow, policy):
            raise CollectionHold("policy_changed")
        if any(os.path.lexists(work / name) for name in FILES):
            raise CollectionHold("prior_attempt_present")
        now = clock()
        ready_shadow(home, policy, now)
        queue_pin, roll = fresh_plan(root, now, mutate=False)
        if roll:
            raise CollectionHold("shadow_roll_due")
        with cycle_lock(root):
            now = clock()
            ready_shadow(home, policy, now)
            gov = admit_queue(root, queue_pin, policy, now)
            if not execute:
                dummy = ZakupkiSoapSettings(
                    enabled=True, token="SYNTHETIC_OFFLINE_ONLY"
                )
                payload, _ = settings_payload(dummy, now)
                make_intent(payload, endpoint=ENDPOINT, sealed_at_utc=now.isoformat())
                return {
                    "status": "DRY_READY",
                    "provider_calls": 0,
                    "owner_approval_attested": False,
                    "automatic_get_allowed": False,
                    "catalog_verified": False,
                    "governor_cap": gov,
                }
            settings = settings_factory()
            payload, headers = settings_payload(settings, now)
            intent = make_intent(
                payload, endpoint=ENDPOINT, sealed_at_utc=clock().isoformat()
            )
            put(work / "intent.json", intent)
            # No re-dispatch even if the process dies at any later step.
            now = clock()
            if now < datetime.fromisoformat(json.loads(intent)["sealed_at_utc"]):
                raise CollectionHold("dispatch_clock_regressed")
            ready_shadow(home, policy, now)
            if load_policy(path, pin) != (shadow, policy):
                raise CollectionHold("policy_changed")
            admit_queue(root, queue_pin, policy, now)
            marker, marker_identity = interlock_before_dispatch(home, work, intent, now)
            put(
                work / "dispatch.json",
                js(
                    {
                        "schema": "tender.eis-nsi-one-dispatch/1",
                        "intent_sha256": digest(intent),
                        "dispatch_utc": now.isoformat(),
                        "post_cap": 1,
                        "archive_get_cap": 0,
                        "retry_cap": 0,
                    }
                ),
            )
            response_pin = None
            try:
                raw, content_type = request(
                    ENDPOINT, headers, payload, MAX_RESPONSE_BYTES
                )
                if type(raw) is not bytes or not 0 < len(raw) <= MAX_RESPONSE_BYTES:
                    raise CollectionHold("size_cap")
                put(work / "response.xml", raw)
                response_pin = digest(raw)
                # Official fetch returns only on HTTP 200.
                if type(content_type) is not str or content_type.lower().split(";", 1)[
                    0
                ].strip() not in (
                    "text/xml",
                    "application/xml",
                    "application/soap+xml",
                ):
                    raise CollectionHold("response_media")
                observed = clock()
                if observed < now:
                    raise CollectionHold("capture_clock_regressed")
                reviewed = review_receipt(
                    intent,
                    digest(intent),
                    raw,
                    endpoint=ENDPOINT,
                    http_status=200,
                    observed_at_utc=observed.isoformat(),
                    evidence_kind="RETAINED_UNATTESTED",
                )
                result = {
                    "status": reviewed["descriptor_state"],
                    "review": reviewed,
                    "needs_operator_review_before_next_source_tick": reviewed[
                        "descriptor_state"
                    ]
                    != "DESCRIPTOR_LINKS_OBSERVED",
                    "post_dispatch_count": 1,
                    "archive_get_count": 0,
                    "automatic_get_allowed": False,
                    "catalog_verified": False,
                }
            except Exception as exc:  # noqa: BLE001 - bounded safe receipt, no external text
                code = (
                    str(exc)
                    if type(exc) is CollectionHold and str(exc) in SAFE_ERRORS
                    else "UNCLASSIFIED_CAPTURE_OR_RESPONSE"
                )
                result = {
                    "status": "HOLD",
                    "reason": code,
                    "post_dispatch_count": 1,
                    "archive_get_count": 0,
                    "intent_sha256": digest(intent),
                    "response_sha256": response_pin,
                    "needs_operator_review_before_next_source_tick": True,
                    "automatic_get_allowed": False,
                    "catalog_verified": False,
                }
            receipt = js(
                result
                | {
                    "interlock_release_pending": result["status"]
                    == "DESCRIPTOR_LINKS_OBSERVED"
                }
            )
            put(work / "receipt.json", receipt)
            if result["status"] == "DESCRIPTOR_LINKS_OBSERVED":
                try:
                    release_interlock(
                        home, work, marker, marker_identity, receipt, clock()
                    )
                except (OSError, CollectionHold):
                    return result | {
                        "status": "HOLD_INTERLOCK_UNRESOLVED",
                        "needs_operator_review_before_next_source_tick": True,
                        "shadow_interlock_released": False,
                    }
                return result | {"shadow_interlock_released": True}
            return result | {"shadow_interlock_released": False}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--policy", type=Path, required=True)
    ap.add_argument("--policy-sha256", required=True)
    ap.add_argument("--owner-approved-one-descriptor-post", action="store_true")
    a = ap.parse_args(argv)
    try:
        out = run_once(
            a.policy, a.policy_sha256, execute=a.owner_approved_one_descriptor_post
        )
    except Exception:  # noqa: BLE001 - never print raw errors or credentials
        out = {
            "status": "HOLD_UNKNOWN_DISPATCH_OR_PREFLIGHT",
            "catalog_verified": False,
            "automatic_get_allowed": False,
        }
    print(json.dumps(out, sort_keys=True))
    return 20 if out["status"].startswith("HOLD") or out["status"] == "REVIEW" else 0


if __name__ == "__main__":
    raise SystemExit(main())
