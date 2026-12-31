"""Additive /3 readiness evidence for V8, never deployment or source authority.

Historical V7 and /1,/2 contracts remain unchanged. All input pins must be
independently authenticated; a matching synthetic envelope is not approval.
"""

import re

from . import source_release_binding as B

DRAFT = "ta.schema133.source-release-draft/3"
SCOPE = "SOURCE_ONLY_NO_DB_WRITE_PRESERVE_AMC_V8"
PACKAGE = "ta.schema133.source-only-approved-package/2"
AUTH = "ta.schema133.source-only-authorization/2"
BINDING = "ta.schema133.source-release-binding/2"
V8_SCOPE = "OWNER_ONLY_DATED_DTR_TABLE_FILTER_V8"
SERVICE = "com.arvectum.company.amc-owner-portal"
MANIFEST_FILES = {
    "PREVIEW-MANIFEST.json",
    "PRIOR-V7.plist",
    "amc_a4_batch_owner_server.py",
    "amc_a5_operator_home.py",
    "amc_a5_operator_tender_renderer.py",
    "amc_a8_dated_filter_launcher.py",
}
V7_PINS = (
    "amc_v7_manifest_sha256",
    "amc_v7_authorization_sha256",
    "amc_v7_independent_sha256",
)
V8_PINS = (
    "amc_v8_manifest_sha256",
    "amc_v8_authorization_sha256",
    "amc_v8_independent_sha256",
    "amc_v8_activation_sha256",
    "amc_v8_live_preimage_sha256",
    "amc_v8_prior_plist_sha256",
    "amc_v8_prior_launcher_sha256",
    "amc_v8_metadata_plist_sha256",
    "rollback_preimages_sha256",
)
SMOKE_STATUS = {
    "/": 200,
    "/registry": 200,
    "/registry/analysis": 200,
    "/tender-approvals": 200,
    "/tender-approvals/batch": 400,
    "analysis_known_card": 200,
    "direct": 403,
    "direct_filter": 403,
    "invalid_filter": 400,
}
SMOKE_FLAGS = {"awm_visible", "sionika_visible", "dated_scope"}
SMOKE_KEYS = (
    set(SMOKE_STATUS)
    | SMOKE_FLAGS
    | {
        "finite_read_state",
        "project_anchors",
        "filtered_matched",
        "unfiltered_total",
    }
)
V8_AMC_KEYS = (
    B.AMC_KEYS
    | set(V8_PINS)
    | {
        "v8_scope",
        "smoke",
        "market_complete",
        "current_official_status_verified",
        "db_writes",
        "metadata_plist_unchanged",
        "dated_filter_readback_verified",
    }
)


def _hex(value):
    return type(value) is str and B.HEX.fullmatch(value) is not None


def _git(value):
    return type(value) is str and B.GIT.fullmatch(value) is not None


def _ids(o):
    return (
        all(
            type(o[k]) is str and re.fullmatch(r"Sentinel_[0-9a-f]{32}", o[k])
            for k in ("owner_message_id", "owner_reply_to")
        )
        and o["owner_message_id"] != o["owner_reply_to"]
    )


def _smoke(o):
    return (
        type(o) is dict
        and set(o) == SMOKE_KEYS
        and all(type(o[k]) is int and o[k] == v for k, v in SMOKE_STATUS.items())
        and B.flags(o, *SMOKE_FLAGS)
        and o["finite_read_state"] == "DATED"
        and type(o["project_anchors"]) is int
        and o["project_anchors"] == 23
        and type(o["filtered_matched"]) is int
        and o["filtered_matched"] == 1
        and B.positive(o["unfiltered_total"])
        and o["unfiltered_total"] >= o["filtered_matched"]
    )


def prior_draft_v8(
    *,
    prior,
    v8_manifest,
    v8_authorization,
    v8_independent,
    v8_activation,
    v8_live_preimage,
    rollback_preimages,
):
    """V7 remains historical; exact V8 chain and fresh preimages are additional.

    Old receipts are parsed as historical byte-pinned inputs without rewriting
    their original serialization. New live/rollback receipts are canonical.
    """
    d = B.prior_draft(**prior)
    B.need(
        d["schema"] == "ta.schema133.source-release-draft/2", "v8_requires_reviewed_mat"
    )
    m, a, i, s = (
        x.object()
        for x in (v8_manifest, v8_authorization, v8_independent, v8_activation)
    )
    live, rb = (v8_live_preimage.object(new=True), rollback_preimages.object(new=True))
    historical_v7 = prior["amc_authorization"].object()
    owner_id_keys = ("owner_message_id", "owner_reply_to")
    B.need(
        set(m)
        == {
            "files",
            "preview_manifest_sha256",
            "prior_plist_sha256",
            "production_changed",
            "schema",
            "scope",
            "source_commit",
            "source_tree",
            "state",
            "v7_authorization_sha256",
            "v7_independent_sha256",
            "v7_manifest_sha256",
        }
        and m["schema"] == "amc.owner-ui-v8-dated-filter-inert/1"
        and m["scope"] == V8_SCOPE
        and m["state"] == "STAGED_NOT_AUTHORIZED"
        and m["production_changed"] is False
        and _git(m["source_commit"])
        and _git(m["source_tree"])
        and type(m["files"]) is dict
        and set(m["files"]) == MANIFEST_FILES
        and all(_hex(v) for v in m["files"].values())
        and m["preview_manifest_sha256"] == m["files"]["PREVIEW-MANIFEST.json"]
        and m["prior_plist_sha256"]
        == m["files"]["PRIOR-V7.plist"]
        == d["prior_amc_plist_sha256"]
        and all(m[k.removeprefix("amc_")] == d[k] for k in V7_PINS)
        and m["files"]["amc_a8_dated_filter_launcher.py"]
        != d["prior_amc_launcher_sha256"],
        "v8_manifest",
    )
    B.need(
        set(a)
        == {
            "actual_owner_confirmed",
            "approved_at_utc",
            "independent_sha256",
            "manifest_sha256",
            "owner_message_id",
            "owner_reply_to",
            "schema",
            "scope",
        }
        and set(i)
        == {"manifest_sha256", "reviewed_at_utc", "schema", "scope", "verdict"}
        and a["schema"] == "amc.owner-ui-v8-dated-filter-authorization/1"
        and i["schema"] == "amc.owner-ui-v8-dated-filter-independent/1"
        and a["scope"] == i["scope"] == V8_SCOPE
        and i["verdict"] == "GO"
        and a["actual_owner_confirmed"] is True
        and a["manifest_sha256"] == i["manifest_sha256"] == v8_manifest.sha256
        and a["independent_sha256"] == v8_independent.sha256
        and _ids(a)
        and {a[k] for k in owner_id_keys}.isdisjoint(
            {historical_v7[k] for k in owner_id_keys}
        )
        and B.clock(i["reviewed_at_utc"]) <= B.clock(a["approved_at_utc"]),
        "v8_historical_authorization",
    )
    B.need(
        set(s)
        == {
            "at_utc",
            "candidate_plist_sha256",
            "metadata_plist_unchanged_sha256",
            "new_pid",
            "old_pid",
            "old_plist_sha256",
            "scope",
            "smoke",
            "state",
        }
        and s["state"] == "SWITCHED"
        and s["scope"] == SERVICE
        and s["old_plist_sha256"] == d["prior_amc_plist_sha256"]
        and _hex(s["candidate_plist_sha256"])
        and _hex(s["metadata_plist_unchanged_sha256"])
        and s["candidate_plist_sha256"] != s["old_plist_sha256"]
        and B.positive(s["new_pid"])
        and B.positive(s["old_pid"])
        and s["new_pid"] != s["old_pid"]
        and _smoke(s["smoke"])
        and B.clock(a["approved_at_utc"]) <= B.clock(s["at_utc"]),
        "v8_activation",
    )
    B.need(
        set(live)
        == {
            "schema",
            "state",
            "scope",
            "manifest_sha256",
            "activation_sha256",
            "pid",
            "plist_sha256",
            "launcher_sha256",
            "metadata_plist_sha256",
            "observed_utc",
            "smoke",
            "actual_get_only",
            "no_test_mutation",
            "provider_calls",
            "db_writes",
            "market_complete",
            "current_official_status_verified",
        }
        and live["schema"] == "amc.v8.schema133-source-only-preimage/1"
        and live["state"] == "AMC_V8_READBACK_PASS"
        and live["scope"] == V8_SCOPE
        and live["manifest_sha256"] == v8_manifest.sha256
        and live["activation_sha256"] == v8_activation.sha256
        and live["plist_sha256"] == s["candidate_plist_sha256"]
        and live["launcher_sha256"] == m["files"]["amc_a8_dated_filter_launcher.py"]
        and live["metadata_plist_sha256"] == s["metadata_plist_unchanged_sha256"]
        and B.positive(live["pid"])
        and B.clock(live["observed_utc"]) >= B.clock(s["at_utc"])
        and _smoke(live["smoke"])
        and B.flags(live, "actual_get_only", "no_test_mutation")
        and B.zero(live["provider_calls"])
        and B.zero(live["db_writes"])
        and live["market_complete"] is False
        and live["current_official_status_verified"] is False,
        "v8_live_preimage",
    )
    t, r = prior["ta"].object(), prior["arc"].object()
    B.need(
        set(rb)
        == {
            "schema",
            "state",
            "observed_utc",
            "prior_ta_sha256",
            "prior_arc_sha256",
            "ta_source_commit",
            "ta_source_tree",
            "ta_source_manifest_sha256",
            "gateway_plist_sha256",
            "gateway_launcher_sha256",
            "amc_v8_live_preimage_sha256",
            "preimages_manifest_sha256",
            "restoration_plan_sha256",
            "actual_preimages_verified",
            "no_db_replacement",
            "db_writes",
            "provider_calls",
        }
        and rb["schema"] == "ta.schema133.v8-source-only-rollback-preimages/1"
        and rb["state"] == "RECOVERABLE_PREIMAGES_VERIFIED"
        and rb["prior_ta_sha256"] == prior["ta"].sha256
        and rb["prior_arc_sha256"] == prior["arc"].sha256
        and rb["ta_source_commit"] == t["source_commit"]
        and rb["ta_source_tree"] == t["source_tree"]
        and rb["ta_source_manifest_sha256"] == t["application_source_manifest_sha256"]
        and rb["gateway_plist_sha256"] == r["gateway_plist_sha256"]
        and rb["gateway_launcher_sha256"] == r["gateway_launcher_sha256"]
        and rb["amc_v8_live_preimage_sha256"] == v8_live_preimage.sha256
        and _hex(rb["preimages_manifest_sha256"])
        and _hex(rb["restoration_plan_sha256"])
        and B.flags(rb, "actual_preimages_verified", "no_db_replacement")
        and B.zero(rb["db_writes"])
        and B.zero(rb["provider_calls"])
        and B.clock(rb["observed_utc"]) >= B.clock(live["observed_utc"]),
        "v8_rollback_preimages",
    )
    return {
        **d,
        "schema": DRAFT,
        "amc_v8_manifest_sha256": v8_manifest.sha256,
        "amc_v8_authorization_sha256": v8_authorization.sha256,
        "amc_v8_independent_sha256": v8_independent.sha256,
        "amc_v8_activation_sha256": v8_activation.sha256,
        "amc_v8_live_preimage_sha256": v8_live_preimage.sha256,
        "amc_v8_prior_plist_sha256": live["plist_sha256"],
        "amc_v8_prior_launcher_sha256": live["launcher_sha256"],
        "amc_v8_metadata_plist_sha256": live["metadata_plist_sha256"],
        "amc_v8_prior_pid": live["pid"],
        "amc_v8_live_observed_utc": live["observed_utc"],
        "rollback_preimages_sha256": rollback_preimages.sha256,
        "rollback_preimages_observed_utc": rb["observed_utc"],
        "historical_owner_id_sha256s": sorted(
            B.sha(receipt[k].encode())
            for receipt in (historical_v7, a)
            for k in owner_id_keys
        ),
    }


def _successor_preimage_safe(d, package):
    """Exact known V7 preimages are rollback only, not V8 activation targets.

    The same currently installed V8 artifact may be retained while a source
    binding changes. A new exact owner-approved candidate still needs actual
    V8 readback and independently authenticated evidence.
    """
    B.need(
        package["amc_successor_plist_sha256"] != d["prior_amc_plist_sha256"]
        and package["amc_successor_launcher_sha256"] != d["prior_amc_launcher_sha256"],
        "v8_successor_historical_v7_preimage",
    )


def _preflight_clock(d, approved, now, owner_authorization):
    live = B.fresh(d["amc_v8_live_observed_utc"], now)
    rb = B.fresh(d["rollback_preimages_observed_utc"], now)
    B.need(live <= rb <= approved, "v8_preimage_clock")
    B.need(
        {
            B.sha(owner_authorization[k].encode())
            for k in ("owner_message_id", "owner_reply_to")
        }.isdisjoint(d["historical_owner_id_sha256s"]),
        "v8_historical_owner_reuse",
    )


def _amc_matches(nm, d, pk, shared, new_ta, new_arc):
    return (
        nm["schema"] == "amc.v8.schema133-source-only-readiness/1"
        and nm["state"] == "AMC_V8_MATCHED"
        and B.same(nm, shared, tuple(shared))
        and nm["ta_readiness_sha256"] == new_ta.sha256
        and nm["arc_readiness_sha256"] == new_arc.sha256
        and all(
            nm[k] == d[k]
            for k in (
                *V7_PINS,
                "prior_amc_plist_sha256",
                "prior_amc_launcher_sha256",
                *V8_PINS,
            )
        )
        and B.same(
            nm, pk, ("amc_successor_plist_sha256", "amc_successor_launcher_sha256")
        )
        and B.positive(nm["pid"])
        and nm["pid"] != d["amc_v8_prior_pid"]
        and nm["v8_scope"] == V8_SCOPE
        and _smoke(nm["smoke"])
        and nm["owner_registry_http"] == 200
        and nm["owner_analysis_http"] == 200
        and nm["direct_http"] == 403
        and B.flags(
            nm,
            "actual_get_only",
            "no_test_mutation",
            "metadata_plist_unchanged",
            "dated_filter_readback_verified",
        )
        and nm["market_complete"] is False
        and nm["current_official_status_verified"] is False
        and B.zero(nm["provider_calls"])
        and B.zero(nm["db_writes"])
    )


def verify_successor_v8(
    *,
    prior_v8,
    package,
    owner_authorization,
    binding,
    materialization,
    pre_role,
    post_role,
    new_ta,
    new_arc,
    new_amc,
    now,
):
    """Source-only match; still not an operational authorization or deploy."""
    return B._verify_successor_common(
        prior=prior_v8["prior"],
        prior_v8=prior_v8,
        package=package,
        owner_authorization=owner_authorization,
        binding=binding,
        materialization=materialization,
        pre_role=pre_role,
        post_role=post_role,
        new_ta=new_ta,
        new_arc=new_arc,
        new_amc=new_amc,
        now=now,
    )
