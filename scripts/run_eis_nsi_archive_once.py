#!/usr/bin/env python3
"""One separately approved GET of the already captured NSI descriptor link."""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_dtr_soap_shadow import fresh_plan
from scripts.run_eis_nsi_descriptor_once import (
    SAFE_ERRORS,
    admit_queue,
    interlock_before_dispatch,
    ready_shadow,
    release_interlock,
    settings_payload,
)
from scripts.run_soap_full_queue_pilot import pilot_lock
from src.modules.daily_tender_run.soap_discovery.nsi_archive import (
    descriptor_link,
    digest,
    inspect_archive,
)
from src.modules.daily_tender_run.soap_discovery.official_transport import fetch
from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    js,
    put,
    read,
)
from src.modules.daily_tender_run.soap_discovery.runner import cycle_lock
from src.modules.daily_tender_run.soap_discovery.soap_projection import MAX_ZIP
from src.modules.tender_operator_agent_demo.settings import ZakupkiSoapSettings

SCHEMA = "tender.eis-nsi-descriptor-one-get-policy/1"
FILES = (
    "intent.json",
    "dispatch.json",
    "descriptor.zip",
    "receipt.json",
    "shadow-interlock.json",
    "shadow-interlock-release.json",
    "shadow-interlock-release-confirmed.json",
)
PRIOR = {
    "intent.json",
    "dispatch.json",
    "response.xml",
    "receipt.json",
    "shadow-interlock-release-confirmed.json",
}


def load(path, pin):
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
            "max_get",
            "max_post",
            "retry_cap",
            "max_archive_bytes",
            "prior_root",
            "prior_pins",
            "link_sha256",
            "archive_name",
            "shadow_policy",
            "shadow_policy_sha256",
            "shared_hold_on_unknown",
        }
        or d["schema"] != SCHEMA
        or d["shared_hold_on_unknown"] is not True
        or any(
            type(d[k]) is not int
            for k in ("max_get", "max_post", "retry_cap", "max_archive_bytes")
        )
        or (d["max_get"], d["max_post"], d["retry_cap"], d["max_archive_bytes"])
        != (1, 0, 0, MAX_ZIP)
        or set(d["prior_pins"]) != PRIOR
    ):
        raise CollectionHold("policy_scope")
    prior = Path(d["prior_root"])
    shadow = Path(d["shadow_policy"])
    for p in (prior, shadow.parent):
        directory(p)
    if len({path.parent, prior, shadow.parent}) != 3:
        raise CollectionHold("separate_receipt_custody")
    data = {}
    for n, h in d["prior_pins"].items():
        r = read(prior / n, 2 * 1024 * 1024)
        if digest(r) != h:
            raise CollectionHold("prior_binding")
        data[n] = r
    old_intent = json.loads(data["intent.json"])
    old_dispatch = json.loads(data["dispatch.json"])
    old_receipt = json.loads(data["receipt.json"])
    release = json.loads(data["shadow-interlock-release-confirmed.json"])
    ih = d["prior_pins"]["intent.json"]
    rh = d["prior_pins"]["response.xml"]
    if (
        old_dispatch["intent_sha256"] != ih
        or old_dispatch["post_cap"] != 1
        or old_dispatch["archive_get_cap"] != 0
        or old_receipt["status"] != "DESCRIPTOR_LINKS_OBSERVED"
        or old_receipt["post_dispatch_count"] != 1
        or old_receipt["archive_get_count"] != 0
        or old_receipt["review"]["intent_sha256"] != ih
        or old_receipt["review"]["response_sha256"] != rh
        or old_receipt["review"]["link_count"] != 1
        or not old_receipt["review"]["request_ref_equal"]
        or release["receipt_sha256"] != d["prior_pins"]["receipt.json"]
        or release["status"] != "OWN_INTERLOCK_ABSENT_AFTER_RELEASE"
    ):
        raise CollectionHold("prior_receipt_scope")
    url = descriptor_link(
        data["response.xml"],
        old_intent["request_id"],
        d["link_sha256"],
        d["archive_name"],
    )
    if urlsplit(url).hostname != "int.zakupki.gov.ru":
        raise CollectionHold("exact_official_link_origin")
    raw = read(shadow, 65536)
    if digest(raw) != d["shadow_policy_sha256"]:
        raise CollectionHold("shadow_policy_pin")
    return d, shadow, json.loads(raw), url


def run(
    path,
    pin,
    *,
    execute=False,
    request=fetch,
    settings_factory=ZakupkiSoapSettings.from_env,
    clock=lambda: datetime.now(UTC),
):
    path = Path(path)
    d, shadow, policy, url = load(path, pin)
    home, work, root = shadow.parent, path.parent, Path(policy["queue_root"])
    with pilot_lock(home), pilot_lock(work):
        if load(path, pin) != (d, shadow, policy, url):
            raise CollectionHold("policy_changed")
        if any(os.path.lexists(work / n) for n in FILES):
            raise CollectionHold("prior_get_attempt_present")
        now = clock()
        ready_shadow(home, policy, now)
        queue_pin, roll = fresh_plan(root, now, mutate=False)
        if roll:
            raise CollectionHold("shadow_roll_due")
        with cycle_lock(root):
            now = clock()
            ready_shadow(home, policy, now)
            gov = admit_queue(root, queue_pin, policy, now)
            vfs = os.statvfs(work)
            if vfs.f_bavail * vfs.f_frsize < MAX_ZIP + 1024 * 1024:
                raise CollectionHold("receipt_disk")
            if not execute:
                return {
                    "status": "DRY_READY",
                    "provider_calls": 0,
                    "governor_cap": gov,
                    "archive_name": d["archive_name"],
                    "catalog_verified": False,
                }
            settings = settings_factory()
            settings_payload(
                settings, now
            )  # validates exact existing TLS/settings, no call
            headers = {
                "User-Agent": settings.user_agent,
                settings.token_header_name: settings.token,
            }
            intent = js(
                {
                    "schema": "tender.eis-nsi-one-get-intent/1",
                    "prior_pins": d["prior_pins"],
                    "link_sha256": d["link_sha256"],
                    "archive_name": d["archive_name"],
                    "sealed_at_utc": now.isoformat(),
                    "max_get": 1,
                    "max_post": 0,
                    "retry_cap": 0,
                    "max_archive_bytes": MAX_ZIP,
                }
            )
            put(work / "intent.json", intent)
            dispatch = clock()
            if dispatch < now or load(path, pin) != (d, shadow, policy, url):
                raise CollectionHold("dispatch_preflight")
            ready_shadow(home, policy, dispatch)
            admit_queue(root, queue_pin, policy, dispatch)
            marker, identity = interlock_before_dispatch(home, work, intent, dispatch)
            put(
                work / "dispatch.json",
                js(
                    {
                        "schema": "tender.eis-nsi-one-get-dispatch/1",
                        "intent_sha256": digest(intent),
                        "dispatch_utc": dispatch.isoformat(),
                        "max_get": 1,
                        "max_post": 0,
                        "retry_cap": 0,
                    }
                ),
            )
            archive_hash = None
            try:
                raw, _media = request(url, headers, None, MAX_ZIP)
                if type(raw) is not bytes or not 0 < len(raw) <= MAX_ZIP:
                    raise CollectionHold("size_cap")
                put(work / "descriptor.zip", raw)
                archive_hash = digest(raw)
                observed = clock()
                if observed < dispatch:
                    raise CollectionHold("capture_clock_regressed")
                review = inspect_archive(raw, d["archive_name"]) | {
                    "observed_at_utc": observed.isoformat(),
                    "intent_sha256": digest(intent),
                    "link_sha256": d["link_sha256"],
                }
                result = {
                    "status": review["state"],
                    "review": review,
                    "archive_get_dispatch_count": 1,
                    "post_dispatch_count": 0,
                    "catalog_verified": False,
                    "automatic_get_allowed": False,
                }
            except Exception as exc:  # noqa: BLE001 - never expose URL/token/provider error
                result = {
                    "status": "HOLD",
                    "reason": str(exc)
                    if type(exc) is CollectionHold and str(exc) in SAFE_ERRORS
                    else "ARCHIVE_OR_CAPTURE_REVIEW",
                    "archive_sha256": archive_hash,
                    "archive_get_dispatch_count": 1,
                    "post_dispatch_count": 0,
                    "intent_sha256": digest(intent),
                    "catalog_verified": False,
                    "automatic_get_allowed": False,
                }
            receipt = js(
                result
                | {
                    "interlock_release_pending": result["status"]
                    == "DESCRIPTOR_XML_OBSERVED"
                }
            )
            put(work / "receipt.json", receipt)
            if result["status"] == "DESCRIPTOR_XML_OBSERVED":
                try:
                    release_interlock(home, work, marker, identity, receipt, clock())
                except (OSError, CollectionHold):
                    return result | {
                        "status": "HOLD_INTERLOCK_UNRESOLVED",
                        "shadow_interlock_released": False,
                    }
                return result | {"shadow_interlock_released": True}
            return result | {"shadow_interlock_released": False}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--policy", type=Path, required=True)
    p.add_argument("--policy-sha256", required=True)
    p.add_argument("--owner-approved-one-descriptor-get", action="store_true")
    a = p.parse_args(argv)
    try:
        r = run(a.policy, a.policy_sha256, execute=a.owner_approved_one_descriptor_get)
    except Exception:  # noqa: BLE001 - never expose raw errors
        r = {"status": "HOLD_UNKNOWN_DISPATCH_OR_PREFLIGHT", "catalog_verified": False}
    print(json.dumps(r, sort_keys=True))
    return 20 if r["status"].startswith("HOLD") else 0


if __name__ == "__main__":
    raise SystemExit(main())
