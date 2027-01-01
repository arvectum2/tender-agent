"""Synthetic /3 contracts; no real authorization or native runtime action."""

from unittest import TestCase

from test_owner_source_release_binding import (
    amended,
    at,
    e,
    reviewed_prior,
    successor,
)

from src.modules.owner_manual_register import source_release_binding as B
from src.modules.owner_manual_register import source_release_binding_v8 as V


def smoke(**kw):
    return {
        **V.SMOKE_STATUS,
        **dict.fromkeys(V.SMOKE_FLAGS, True),
        "finite_read_state": "DATED",
        "project_anchors": 23,
        "filtered_matched": 1,
        "unfiltered_total": 3,
        **kw,
    }


def v8_prior(**changes):
    p = reviewed_prior()
    d = B.prior_draft(**p)
    ta, arc = p["ta"].object(), p["arc"].object()
    files = dict.fromkeys(V.MANIFEST_FILES, "2" * 64)
    files["PRIOR-V7.plist"] = d["prior_amc_plist_sha256"]
    m = e(
        {
            "schema": "amc.owner-ui-v8-dated-filter-inert/1",
            "state": "STAGED_NOT_AUTHORIZED",
            "production_changed": False,
            "scope": V.V8_SCOPE,
            "source_commit": "a" * 40,
            "source_tree": "b" * 40,
            "files": files,
            "preview_manifest_sha256": files["PREVIEW-MANIFEST.json"],
            "prior_plist_sha256": files["PRIOR-V7.plist"],
            **{k.removeprefix("amc_"): d[k] for k in V.V7_PINS},
            **changes.get("manifest", {}),
        }
    )
    i = e(
        {
            "schema": "amc.owner-ui-v8-dated-filter-independent/1",
            "manifest_sha256": m.sha256,
            "scope": V.V8_SCOPE,
            "verdict": "GO",
            "reviewed_at_utc": at(60),
            **changes.get("independent", {}),
        }
    )
    a = e(
        {
            "schema": "amc.owner-ui-v8-dated-filter-authorization/1",
            "scope": V.V8_SCOPE,
            "manifest_sha256": m.sha256,
            "independent_sha256": i.sha256,
            "actual_owner_confirmed": True,
            "owner_message_id": "Sentinel_" + "e" * 32,
            "owner_reply_to": "Sentinel_" + "f" * 32,
            "approved_at_utc": at(59),
            **changes.get("authorization", {}),
        }
    )
    s = e(
        {
            "at_utc": at(58),
            "candidate_plist_sha256": "3" * 64,
            "metadata_plist_unchanged_sha256": "4" * 64,
            "new_pid": 301,
            "old_pid": 300,
            "old_plist_sha256": d["prior_amc_plist_sha256"],
            "scope": V.SERVICE,
            "smoke": smoke(),
            "state": "SWITCHED",
            **changes.get("activation", {}),
        }
    )
    live = e(
        {
            "schema": "amc.v8.schema133-source-only-preimage/1",
            "state": "AMC_V8_READBACK_PASS",
            "scope": V.V8_SCOPE,
            "manifest_sha256": m.sha256,
            "activation_sha256": s.sha256,
            "pid": 301,
            "plist_sha256": s.object()["candidate_plist_sha256"],
            "launcher_sha256": files["amc_a8_dated_filter_launcher.py"],
            "metadata_plist_sha256": s.object()["metadata_plist_unchanged_sha256"],
            "observed_utc": at(8),
            "smoke": smoke(),
            "actual_get_only": True,
            "no_test_mutation": True,
            "provider_calls": 0,
            "db_writes": 0,
            "market_complete": False,
            "current_official_status_verified": False,
            **changes.get("live", {}),
        }
    )
    rb = e(
        {
            "schema": "ta.schema133.v8-source-only-rollback-preimages/1",
            "state": "RECOVERABLE_PREIMAGES_VERIFIED",
            "observed_utc": at(7),
            "prior_ta_sha256": p["ta"].sha256,
            "prior_arc_sha256": p["arc"].sha256,
            "ta_source_commit": ta["source_commit"],
            "ta_source_tree": ta["source_tree"],
            "ta_source_manifest_sha256": ta["application_source_manifest_sha256"],
            "gateway_plist_sha256": arc["gateway_plist_sha256"],
            "gateway_launcher_sha256": arc["gateway_launcher_sha256"],
            "amc_v8_live_preimage_sha256": live.sha256,
            "preimages_manifest_sha256": "5" * 64,
            "restoration_plan_sha256": "6" * 64,
            "actual_preimages_verified": True,
            "no_db_replacement": True,
            "db_writes": 0,
            "provider_calls": 0,
            **changes.get("rollback", {}),
        }
    )
    return {
        "prior": p,
        "v8_manifest": m,
        "v8_authorization": a,
        "v8_independent": i,
        "v8_activation": s,
        "v8_live_preimage": live,
        "rollback_preimages": rb,
    }


def v8_successor(p=None, **tweaks):
    p = p or v8_prior()
    d = V.prior_draft_v8(**p)
    s = successor(p["prior"])
    del s["prior"]
    s["prior_v8"] = p
    dp = B.sha(B.canonical(d))
    s["package"] = amended(
        s["package"],
        schema=V.PACKAGE,
        scope=V.SCOPE,
        draft_sha256=dp,
        **tweaks.get("package", {}),
    )
    s["owner_authorization"] = amended(
        s["owner_authorization"],
        schema=V.AUTH,
        scope=V.SCOPE,
        package_sha256=s["package"].sha256,
        **tweaks.get("owner", {}),
    )
    s["binding"] = amended(
        s["binding"],
        schema=V.BINDING,
        draft_sha256=dp,
        package_sha256=s["package"].sha256,
        owner_authorization_sha256=s["owner_authorization"].sha256,
    )
    shared = {
        "source_release_binding_sha256": s["binding"].sha256,
        "approved_package_sha256": s["package"].sha256,
    }
    s["new_ta"] = amended(s["new_ta"], **shared, **tweaks.get("ta", {}))
    s["new_arc"] = amended(
        s["new_arc"],
        **shared,
        ta_readiness_sha256=s["new_ta"].sha256,
        **tweaks.get("arc", {}),
    )
    s["new_amc"] = amended(
        s["new_amc"],
        **shared,
        schema="amc.v8.schema133-source-only-readiness/1",
        state="AMC_V8_MATCHED",
        ta_readiness_sha256=s["new_ta"].sha256,
        arc_readiness_sha256=s["new_arc"].sha256,
        **{k: d[k] for k in V.V8_PINS},
        v8_scope=V.V8_SCOPE,
        smoke=smoke(),
        market_complete=False,
        current_official_status_verified=False,
        db_writes=0,
        metadata_plist_unchanged=True,
        dated_filter_readback_verified=True,
    )
    if "amc" in tweaks:
        s["new_amc"] = amended(s["new_amc"], **tweaks["amc"])
    return s


class V8Tests(TestCase):
    def test_v8_match_without_authority_legacy_retained(self):
        p = v8_prior()
        d = V.prior_draft_v8(**p)
        self.assertEqual(d["schema"], V.DRAFT)
        self.assertEqual(d["prior_amc_plist_sha256"], "9" * 64)
        self.assertEqual(d["amc_v8_prior_plist_sha256"], "3" * 64)
        result = V.verify_successor_v8(**v8_successor(p))
        self.assertEqual(result["state"], "MATCHED_EVIDENCE_ONLY_NOT_AUTHORITY")
        self.assertFalse(result["provider_authority"])
        self.assertFalse(result["deployment_authority"])
        self.assertEqual(
            B.prior_draft(**p["prior"])["schema"], "ta.schema133.source-release-draft/2"
        )
        self.assertEqual(
            B.verify_successor(**successor(p["prior"]))["state"], result["state"]
        )

    def test_rehashed_historical_and_live_scope_contrasts(self):
        cases = [
            ("manifest", {"v7_manifest_sha256": "0" * 64}),
            ("manifest", {"production_changed": True}),
            ("manifest", {"scope": "OWNER_ONLY_OPERATOR_PROJECT_DTR_UI_V7"}),
            ("manifest", {"files": {"amc_a8_dated_filter_launcher.py": "2" * 64}}),
            ("independent", {"verdict": "HOLD"}),
            ("authorization", {"actual_owner_confirmed": False}),
            ("authorization", {"approved_at_utc": at(61)}),
            ("activation", {"smoke": smoke(direct_filter=200)}),
            ("activation", {"state": "STAGED_NOT_AUTHORIZED"}),
            ("live", {"plist_sha256": "0" * 64}),
            ("live", {"launcher_sha256": "0" * 64}),
            ("live", {"metadata_plist_sha256": "0" * 64}),
            ("live", {"market_complete": True}),
            ("live", {"provider_calls": 1}),
            ("rollback", {"actual_preimages_verified": False}),
            ("rollback", {"no_db_replacement": False}),
            ("rollback", {"gateway_plist_sha256": "0" * 64}),
            ("rollback", {"db_writes": 1}),
        ]
        for key, update in cases:
            with self.subTest(key=key, update=update), self.assertRaises(ValueError):
                V.prior_draft_v8(**v8_prior(**{key: update}))

    def test_fresh_v8_and_recoverable_preimage_before_new_authorization(self):
        for p in (
            v8_prior(live={"observed_utc": at(20)}, rollback={"observed_utc": at(19)}),
            v8_prior(rollback={"observed_utc": at(4)}),
        ):
            with self.assertRaises(ValueError):
                V.verify_successor_v8(**v8_successor(p))

    def test_future_v8_no_downgrade_or_scope_expansion(self):
        for change in (
            {"schema": "amc.v7.schema133-source-only-readiness/1"},
            {"state": "AMC_V7_MATCHED"},
            {"v8_scope": "OTHER"},
            {"pid": 301},
            {"amc_v8_activation_sha256": "0" * 64},
            {"amc_v8_live_preimage_sha256": "0" * 64},
            {"rollback_preimages_sha256": "0" * 64},
            {"metadata_plist_unchanged": False},
            {"dated_filter_readback_verified": False},
            {"smoke": smoke(invalid_filter=200)},
            {"smoke": smoke(filtered_matched=0)},
            {"smoke": smoke(project_anchors=22)},
            {"market_complete": True},
            {"current_official_status_verified": True},
            {"db_writes": 1},
            {"provider_calls": 1},
            {"migration_applied": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                V.verify_successor_v8(**v8_successor(amc=change))

    def test_existing_arc_socket_and_new_owner_scope_enforced(self):
        p = v8_prior()
        old = p["prior"]["ta"].object()
        for s in (
            v8_successor(
                p, ta={"socket": dict(old["socket"], ino=old["append_socket"]["ino"])}
            ),
            v8_successor(p, arc={"gateway_pid": 999}),
            v8_successor(p, ta={"append_policy_sha256": "0" * 64}),
            v8_successor(p, owner={"actual_owner_confirmed": False}),
        ):
            with self.assertRaises(ValueError):
                V.verify_successor_v8(**s)
        s = v8_successor(p)
        s["owner_authorization"] = amended(
            s["owner_authorization"],
            schema="ta.schema133.source-only-authorization/1",
        )
        with self.assertRaisesRegex(ValueError, "owner_authorization_evidence"):
            V.verify_successor_v8(**s)

    def test_post_role_rehashed_denial_and_exact_new_keys(self):
        s = v8_successor()
        s["post_role"] = amended(s["post_role"], no_role_membership=False)
        s["new_ta"] = amended(s["new_ta"], post_role_sha256=s["post_role"].sha256)
        s["new_arc"] = amended(s["new_arc"], ta_readiness_sha256=s["new_ta"].sha256)
        s["new_amc"] = amended(
            s["new_amc"],
            ta_readiness_sha256=s["new_ta"].sha256,
            arc_readiness_sha256=s["new_arc"].sha256,
        )
        with self.assertRaisesRegex(ValueError, "fresh_role_probe"):
            V.verify_successor_v8(**s)
        p = v8_prior(live={"smoke": {**smoke(), "provider_calls": 1}})
        with self.assertRaisesRegex(ValueError, "v8_live_preimage"):
            V.prior_draft_v8(**p)

    def test_owner_message_cannot_be_reused_for_v8_or_source_activation(self):
        p = v8_prior(authorization={"owner_message_id": "Sentinel_" + "c" * 32})
        with self.assertRaisesRegex(ValueError, "v8_historical_authorization"):
            V.prior_draft_v8(**p)
        for old in ("c", "e"):
            s = v8_successor(owner={"owner_message_id": "Sentinel_" + old * 32})
            with self.assertRaisesRegex(ValueError, "v8_historical_owner_reuse"):
                V.verify_successor_v8(**s)

    def test_f01_exact_historical_v7_targets_rejected_individually(self):
        p = v8_prior()
        d = V.prior_draft_v8(**p)
        old_plist, old_launcher = (
            d["prior_amc_plist_sha256"],
            d["prior_amc_launcher_sha256"],
        )
        v8_plist, v8_launcher = (
            d["amc_v8_prior_plist_sha256"],
            d["amc_v8_prior_launcher_sha256"],
        )
        for plist, launcher in (
            (old_plist, old_launcher),
            (old_plist, v8_launcher),
            (v8_plist, old_launcher),
            (old_plist, "0" * 64),
            ("0" * 64, old_launcher),
        ):
            target = {
                "amc_successor_plist_sha256": plist,
                "amc_successor_launcher_sha256": launcher,
            }
            # Rehash package, owner approval, binding, TA, ARC and AMC.
            # Match the target pins in AMC itself; denial is semantic, not stale hashes.
            s = v8_successor(p, package=target, amc=target)
            with (
                self.subTest(target=target),
                self.assertRaisesRegex(
                    ValueError, "v8_successor_historical_v7_preimage"
                ),
            ):
                V.verify_successor_v8(**s)
        target = {
            "amc_successor_plist_sha256": v8_plist,
            "amc_successor_launcher_sha256": v8_launcher,
        }
        self.assertEqual(
            V.verify_successor_v8(**v8_successor(p, package=target, amc=target))[
                "state"
            ],
            "MATCHED_EVIDENCE_ONLY_NOT_AUTHORITY",
        )

    def test_historical_v8_manifest_cannot_alias_known_v7_launcher(self):
        p = v8_prior()
        d = V.prior_draft_v8(**p)
        files = p["v8_manifest"].object()["files"]
        files["amc_a8_dated_filter_launcher.py"] = d["prior_amc_launcher_sha256"]
        with self.assertRaisesRegex(ValueError, "v8_manifest"):
            V.prior_draft_v8(**v8_prior(manifest={"files": files}))
