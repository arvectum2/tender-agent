"""Narrow, separately admitted successor: same legacy 77/78 source types."""

from datetime import UTC, date, datetime
from pathlib import Path

from src.modules.daily_tender_run.soap_discovery.resumable import (
    CollectionHold,
    directory,
    read,
)
from src.modules.daily_tender_run.soap_discovery.soap_projection import digest

SUCCESSOR_START = date(2026, 12, 29)
SUCCESSOR_END = date(2026, 12, 30)
SUCCESSOR_CUTOFF = datetime(2027, 1, 2, tzinfo=UTC)


def scope(p, legacy):
    return (
        legacy
        if "successor" not in p
        else (
            SUCCESSOR_START,
            SUCCESSOR_END,
            SUCCESSOR_CUTOFF,
        )
    )


def predecessor(p, home):
    if "successor" not in p:
        return None
    s = p["successor"]
    if (
        type(s) is not dict
        or set(s) != {"schema", "home", "hold_sha256", "policy_sha256", "latest_sha256"}
        or s["schema"] != "tender.dtr-77-78-successor-20261229-30/1"
    ):
        raise CollectionHold("successor_scope")
    old = Path(s["home"])
    directory(old)
    if old == home or old.is_relative_to(home) or home.is_relative_to(old):
        raise CollectionHold("successor_home")
    return old


def preserved(p, home):
    old = predecessor(p, home)
    if old is None:
        return
    s = p["successor"]
    for filename, key in (
        ("HOLD", "hold_sha256"),
        ("policy.json", "policy_sha256"),
        ("latest.json", "latest_sha256"),
    ):
        if digest(read(old / filename, 65536)) != s[key]:
            raise CollectionHold("successor_predecessor_changed")
    # A successor must never reopen the existing queue or overwrite its data.
    import json

    prior = json.loads(read(old / "policy.json", 65536))
    if p["governor"] != prior["governor"]:
        raise CollectionHold("successor_governor_changed")
    for name in ("queue_root", "reports_root"):
        new, previous = Path(p[name]), Path(prior[name])
        directory(new)
        directory(previous)
        if (
            new == previous
            or new.is_relative_to(previous)
            or previous.is_relative_to(new)
        ):
            raise CollectionHold("successor_storage_overlap")


def admission(p, home, policy_pin, approval_pin):
    """Separate externally approved native gate; never issued by this module."""
    if "prior_trial" in p:
        raise CollectionHold("trial_narrow_authority_only")
    if "finite_group" in p:
        raise CollectionHold("group_separate_authority_only")
    if "successor" not in p:
        if approval_pin is not None:
            raise CollectionHold("unexpected_successor_admission")
        return
    preserved(p, home)
    if approval_pin is None:
        raise CollectionHold("successor_admission_required")
    raw = read(home / "SUCCESSOR-ADMISSION.json", 4096)
    if digest(raw) != approval_pin:
        raise CollectionHold("successor_admission_identity")
    import json

    value = json.loads(raw)
    if value != {
        "schema": "tender.dtr-successor-activation/1",
        "policy_sha256": policy_pin,
        "predecessor_hold_sha256": p["successor"]["hold_sha256"],
        "first_day": SUCCESSOR_START.isoformat(),
        "last_day": SUCCESSOR_END.isoformat(),
        "vendor_cutoff_utc": SUCCESSOR_CUTOFF.isoformat(),
        "authority": "EXTERNALLY_REVIEWED_AND_OWNER_APPROVED_EXACT_SUCCESSOR",
    }:
        raise CollectionHold("successor_admission_scope")


# The single-listing grant is deliberately distinct from scheduled successor
# authorization. A scheduled CLI cannot consume this receipt or its hash.
ONE_LISTING_CELL = "PRIZ-2026-12-29-77"
ONE_LISTING_DOC = "epNotificationEF2020"
ONE_LISTING_START = datetime(2026, 12, 30, tzinfo=UTC)
ONE_LISTING_CUTOFF = datetime(2026, 12, 31, tzinfo=UTC)


def verify_sealed_source(
    source, manifest_pin, *, expected_schema="tender.dtr-one-listing-proposal-package/3"
):
    """Bind the actual extracted source tree, not only its release label."""
    import io
    import json
    import tarfile

    source = Path(source)
    directory(source)
    manifest = read(source.parent / "MANIFEST.json", 65536)
    if digest(manifest) != manifest_pin:
        raise CollectionHold("trial_source_manifest_pin")
    value = json.loads(manifest)
    if value["schema"] != expected_schema:
        raise CollectionHold("trial_source_manifest_schema")
    raw = read(source.parent / "trial-source.tar", 64 * 1024 * 1024)
    if digest(raw) != value["files"]["trial-source.tar"]:
        raise CollectionHold("trial_source_tar_pin")
    expected = set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for member in archive:
            path = Path(member.name)
            if path.is_absolute() or ".." in path.parts:
                raise CollectionHold("trial_source_member")
            target = source / path
            if target.resolve() != target:
                raise CollectionHold("trial_source_symlink")
            if member.isdir():
                if not target.is_dir():
                    raise CollectionHold("trial_source_roster")
                continue
            if not member.isfile() or member.name in expected:
                raise CollectionHold("trial_source_member")
            if not target.is_file():
                raise CollectionHold("trial_source_roster")
            with archive.extractfile(member) as packed:
                if digest(target.read_bytes()) != digest(packed.read()):
                    raise CollectionHold("trial_source_file_pin")
            expected.add(member.name)
    actual = set()
    for path in source.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise CollectionHold("trial_source_roster")
        if path.is_file():
            actual.add(path.relative_to(source).as_posix())
    if actual != expected:
        raise CollectionHold("trial_source_roster")


def retained_prior_trial(p, home):
    """A NEW approved attempt may cite an immutable, never reopened R4 failure."""
    import json
    import os

    if "prior_trial" not in p:
        return None
    v = p["prior_trial"]
    keys = {
        "home",
        "queue_root",
        "approval_sha256",
        "claim_sha256",
        "dispatch_sha256",
        "terminal_sha256",
        "hold_sha256",
        "counterexample_path",
        "counterexample_sha256",
        "source_manifest_path",
        "source_manifest_sha256",
    }
    if type(v) is not dict or set(v) != keys:
        raise CollectionHold("trial_prior_scope")
    old, queue = Path(v["home"]), Path(v["queue_root"])
    directory(old)
    directory(queue)
    for new, previous in (
        (home, old),
        (Path(p["queue_root"]), queue),
    ):
        if (
            new == previous
            or new.is_relative_to(previous)
            or previous.is_relative_to(new)
        ):
            raise CollectionHold("trial_prior_storage_overlap")
    for filename, key in (
        ("ONE-LISTING-ADMISSION.json", "approval_sha256"),
        ("ONE-LISTING-CLAIM.json", "claim_sha256"),
        ("ONE-LISTING-DISPATCH.json", "dispatch_sha256"),
        ("ONE-LISTING-TERMINAL.json", "terminal_sha256"),
        ("HOLD", "hold_sha256"),
    ):
        if digest(read(old / filename, 65536)) != v[key]:
            raise CollectionHold("trial_prior_receipt_changed")
    if os.path.lexists(old / "SUCCESSOR-ADMISSION.json"):
        raise CollectionHold("trial_prior_wider_authority")
    terminal = json.loads(read(old / "ONE-LISTING-TERMINAL.json", 65536))
    authority = terminal["authority_scope"]
    if (
        terminal["status"] != "HOLD"
        or terminal["current_market_complete"] is not False
        or authority["cell"] != ONE_LISTING_CELL
        or authority["document_type"] != ONE_LISTING_DOC
        or authority["dispatch_sha256"] != v["dispatch_sha256"]
        or authority["scheduler_activation"] is not False
        or terminal["coverage"]["states"] != {"MISSING": 8}
    ):
        raise CollectionHold("trial_prior_outcome")
    for component in ("store/cells", "store/blobs", "scratch"):
        directory(queue / component)
        if any((queue / component).iterdir()):
            raise CollectionHold("trial_prior_source_intent")
    raw = read(Path(v["counterexample_path"]), 65536)
    if digest(raw) != v["counterexample_sha256"]:
        raise CollectionHold("trial_prior_counterexample_pin")
    fixture = json.loads(raw)
    if (
        fixture["fixture_only"] is not True
        or fixture["provider_calls"] != 0
        or fixture["live_queue_used"] is not False
        or not any(
            c.get("optional_kind") == "cutoff"
            and c.get("actual_appended_last_is_progress_fd") is True
            and c.get("worker_called") is False
            and c.get("worker_exit") == 1
            for c in fixture["cases"]
        )
    ):
        raise CollectionHold("trial_prior_counterexample_scope")
    if (
        digest(read(Path(v["source_manifest_path"]), 65536))
        != v["source_manifest_sha256"]
    ):
        raise CollectionHold("trial_prior_source_pin")
    return old


def one_listing_admission(p, home, policy_pin, grant, now, *, claim_required=False):
    """Only this exact one-use trial, not authority for the full scheduler."""
    import json
    import os

    if (
        "successor" not in p
        or "finite_group" in p
        or type(grant) is not dict
        or set(grant) != {"plan", "finite_manifest", "source_manifest", "approval"}
        or not ONE_LISTING_START <= now < ONE_LISTING_CUTOFF
        or os.path.lexists(home / "SUCCESSOR-ADMISSION.json")
    ):
        raise CollectionHold("trial_narrow_scope")
    preserved(p, home)
    retained_prior_trial(p, home)
    root = Path(p["queue_root"])
    if digest(read(root / "plan.json", 16384)) != grant["plan"]:
        raise CollectionHold("trial_narrow_plan")
    candidate = read(home.parent / "MANIFEST.json", 65536)
    if digest(candidate) != grant["finite_manifest"]:
        raise CollectionHold("trial_candidate_manifest_pin")
    files = json.loads(candidate)["files"]
    if (
        files["home/policy.json"] != policy_pin
        or files["queues/queue/plan.json"] != grant["plan"]
    ):
        raise CollectionHold("trial_candidate_manifest_scope")
    verify_sealed_source(Path(__file__).resolve().parents[4], grant["source_manifest"])
    raw = read(home / "ONE-LISTING-ADMISSION.json", 4096)
    if digest(raw) != grant["approval"]:
        raise CollectionHold("trial_external_approval_required")
    if json.loads(raw) != {
        "schema": "tender.dtr-one-listing-external-admission/2",
        "policy_sha256": policy_pin,
        "predecessor_hold_sha256": p["successor"]["hold_sha256"],
        "plan_sha256": grant["plan"],
        "candidate_manifest_sha256": grant["finite_manifest"],
        "trial_source_manifest_sha256": grant["source_manifest"],
        "scope": ONE_LISTING_CELL,
        "document_type": ONE_LISTING_DOC,
        "max_listing_posts": 1,
        "max_archive_gets": 2,
        "deadline_utc": ONE_LISTING_CUTOFF.isoformat(),
        "scheduler_activation": False,
        "authority": "EXTERNALLY_REVIEWED_AND_OWNER_APPROVED_EXACT_ONE_LISTING_ONLY",
        **(
            {"prior_trial_terminal_sha256": p["prior_trial"]["terminal_sha256"]}
            if "prior_trial" in p
            else {}
        ),
    }:
        raise CollectionHold("trial_external_approval_scope")
    if not claim_required:
        return None
    claim = read(home / "ONE-LISTING-CLAIM.json", 4096)
    c = json.loads(claim)
    if set(c) != {
        "schema",
        "policy_sha256",
        "plan_sha256",
        "cell",
        "approval_sha256",
        "source_manifest_sha256",
        "claimed_at_utc",
    }:
        raise CollectionHold("trial_claim_shape")
    claimed = datetime.fromisoformat(c["claimed_at_utc"])
    if (
        c["schema"] != "tender.dtr-one-listing-claim/2"
        or c["policy_sha256"] != policy_pin
        or c["plan_sha256"] != grant["plan"]
        or c["cell"] != ONE_LISTING_CELL
        or c["approval_sha256"] != grant["approval"]
        or c["source_manifest_sha256"] != grant["source_manifest"]
        or not ONE_LISTING_START <= claimed <= now < ONE_LISTING_CUTOFF
    ):
        raise CollectionHold("trial_claim_identity")
    return digest(claim)
