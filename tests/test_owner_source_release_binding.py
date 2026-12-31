"""Synthetic receipt contracts only. No live source, provider, DB or grants."""

from datetime import UTC, datetime, timedelta
from unittest import TestCase

from src.modules.owner_manual_register import source_release_binding as B

NOW = datetime(2026, 12, 31, 14, tzinfo=UTC)


def at(n):
    return (NOW - timedelta(minutes=n)).isoformat()


def e(v):
    raw = B.canonical(v)
    return B.Evidence(raw, B.sha(raw))


def amended(x, **v):
    return e({**x.object(), **v})


def sock(i):
    return {"path": "/synthetic/" + str(i), "dev": 1, "ino": i, "mode": 384}


def prior():
    old = "a" * 40
    new = "b" * 40
    tree = "c" * 40
    role = B.ROLE
    schema = B.SCHEMA
    db = e(
        {
            "schema": "ta.owner-coverage133-db-binding/1",
            "schema_revision": schema,
            "server_major": 19,
            "role": role,
            "admitted": True,
            "ta_source_release": old,
            "catalog_sha256": "c" * 64,
            "database_binding_sha256": "d" * 64,
            "prior_append132_db_binding_sha256": "e" * 64,
            "required_tables": ["public.fixture", "public.owner_coverage_receipts"],
        }
    )
    a = e(
        {
            "schema": "ta.owner-coverage133-database-activation/1",
            "head": schema,
            "ta_source_release": old,
            "schema_verified": True,
            "role_grants_verified": True,
            "preexisting_rows_preserved": True,
            "coverage_table_empty": True,
            "catalog_sha256": "c" * 64,
            "database_binding_sha256": "d" * 64,
            "prior_append132_db_binding_sha256": "e" * 64,
            "package_sha256": "f" * 64,
            "post_owner_count": 2,
            "post_contract_count": 1,
        }
    )
    meta = {
        "state": "DEDICATED_ROLE_DB_READBACK_PASS",
        "schema_revision": schema,
        "server_major": 19,
        "no_db_write": True,
        "owner_tenders": 2,
        "contracts": 1,
    }
    t = {
        "schema": "tender.arc-owner-chat-readiness/3",
        "state": "TA_CHAT_READY",
        "write_mode": "PROTECTED_PLUS_APPEND",
        "readiness_generation": 9,
        "source_commit": old,
        "source_tree": "d" * 40,
        "db_schema": schema,
        "role": role,
        "approved_package_sha256": "f" * 64,
        "coverage133_db_binding_sha256": db.sha256,
        "append132_db_binding_sha256": "e" * 64,
        "catalog_sha256": "c" * 64,
        "pid": 100,
        "no_db_write_at_startup": True,
        "provider_calls": 0,
        "socket": sock(2),
        "append_socket": sock(3),
        "role_restricted_readback": meta,
        "observed_utc": at(120),
        "tool_catalog_sha256": "1" * 64,
        "append_tool_catalog_sha256": "2" * 64,
        "append_policy_sha256": "3" * 64,
        "owner_actor_sha256": "4" * 64,
        "existing_db_binding_sha256": "5" * 64,
        "service_label": "fixture.ta",
        "application_source_manifest_sha256": "6" * 64,
        "source_reads": {
            "current_official_status_verified": False,
            "held_notice_verified": True,
            "held_originals": 5,
            "market_complete": False,
            "market_count": 1,
            "market_source_state": "DATED_ARCHIVE_ONLY",
            "tool_count": 13,
        },
    }
    ta = e(t)
    r = {
        "schema": "tender.arc-review-readiness/3",
        "state": "ARC_REVIEW_READY",
        "ta_readiness_sha256": ta.sha256,
        "ta_source_commit": old,
        "ta_source_tree": t["source_tree"],
        "ta_application_source_manifest_sha256": t[
            "application_source_manifest_sha256"
        ],
        "gateway_pid": 200,
        "observed_utc": at(119),
        "socket": sock(4),
        "ta_binding_sha256": t["existing_db_binding_sha256"],
    }
    for k in (
        "approved_package_sha256",
        "coverage133_db_binding_sha256",
        "append132_db_binding_sha256",
        "db_schema",
        "tool_catalog_sha256",
        "append_tool_catalog_sha256",
        "append_policy_sha256",
        "owner_actor_sha256",
    ):
        r[k] = t[k]
    for k in (
        "gateway_launcher_sha256",
        "gateway_plist_sha256",
        "raw_catalog_sha256",
        "review_module_sha256",
        "runtime_manifest_sha256",
    ):
        r[k] = "7" * 64
    arc = e(r)
    m = e(
        {
            "schema": "amc.owner-ui-v7-inert/1",
            "state": "STAGED_NOT_AUTHORIZED",
            "production_changed": False,
            "scope": "OWNER_ONLY_OPERATOR_PROJECT_DTR_UI_V7",
        }
    )
    ia = e(
        {
            "schema": "amc.owner-ui-v7-independent/1",
            "manifest_sha256": m.sha256,
            "verdict": "GO",
            "scope": m.object()["scope"],
        }
    )
    auth = e(
        {
            "schema": "amc.owner-ui-v7-authorization/1",
            "manifest_sha256": m.sha256,
            "independent_sha256": ia.sha256,
            "actual_owner_confirmed": True,
            "scope": m.object()["scope"],
            "owner_message_id": "Sentinel_" + "c" * 32,
            "owner_reply_to": "Sentinel_" + "d" * 32,
        }
    )
    manifest = e(
        {
            "source_commit": new,
            "tree": tree,
            "files": [
                {"path": "s/" + str(i), "git_mode": "100644", "sha256": "8" * 64}
                for i in range(4442)
            ],
        }
    )
    q = e(
        {
            "candidate_commit": new,
            "candidate_tree": tree,
            "candidate_manifest_sha256": manifest.sha256,
            "manifest_verified_rows": 4442,
            "state": "READY_INACTIVE_SOURCE_COMPOSITION_NOT_AUTHORIZED",
            "schema_binding_unchanged": schema,
            "db_writes": 0,
            "provider_calls": 0,
            "qualification": {"normal_pass": 17, "optimized_pass": 17},
        }
    )
    return {
        "db": db,
        "activation": a,
        "ta": ta,
        "arc": arc,
        "amc_manifest": m,
        "amc_authorization": auth,
        "amc_independent": ia,
        "amc_plist_sha256": "9" * 64,
        "amc_launcher_sha256": "a" * 64,
        "source_commit": new,
        "source_tree": tree,
        "manifest": manifest,
        "qualification": q,
        "materialization_plan_sha256": "b" * 64,
    }


def reviewed_prior():
    p = prior()
    p["manifest"] = amended(p["manifest"], files=p["manifest"].object()["files"][:3])
    p["venv_manifest"] = e(
        {
            "python": "3.15.3",
            "interpreter_sha256": "a" * 64,
            "counts": {"directory": 1, "file": 1, "symlink": 1},
            "entries": [
                {"path": "bin", "kind": "directory", "mode": "0o755"},
                {
                    "path": "bin/fixture",
                    "kind": "file",
                    "mode": "0o755",
                    "bytes": 4,
                    "sha256": "b" * 64,
                },
                {
                    "path": "bin/link",
                    "kind": "symlink",
                    "mode": "0o777",
                    "target": "fixture",
                },
            ],
        }
    )
    p["qualification"] = amended(
        p["qualification"],
        candidate_manifest_sha256=p["manifest"].sha256,
        manifest_verified_rows=3,
        qualification={"normal_pass": 21, "optimized_pass": 21},
        venv_manifest_sha256=p["venv_manifest"].sha256,
        venv_verified_entries=3,
    )
    p["reviewed_materialization"] = e(
        {
            "schema": "ta.schema133.reviewed-materialization/2",
            "verdict": "SOURCE_GO_INACTIVE_ONLY",
            "source_commit": p["source_commit"],
            "source_tree": p["source_tree"],
            "source_manifest_sha256": p["manifest"].sha256,
            "source_files": 3,
            "venv_manifest_sha256": p["venv_manifest"].sha256,
            "venv_entries": 3,
            "qualification_sha256": p["qualification"].sha256,
            "materialization_plan_sha256": p["materialization_plan_sha256"],
            "normal_pass": 21,
            "optimized_pass": 21,
        }
    )
    return p


def successor(p, materialization_override=None):
    d = B.prior_draft(**p)
    dp = B.sha(B.canonical(d))
    t = p["ta"].object()
    r = p["arc"].object()
    b = p["db"].object()
    reviewed = d["schema"].endswith("/2")
    mat = e(
        {
            "schema": (
                "ta.owner-schema133-inactive-release-materialized/2"
                if reviewed
                else "ta.owner-schema133-inactive-release-materialized/1"
            ),
            **(
                {
                    "source_manifest_sha256": p["manifest"].sha256,
                    "venv_manifest_sha256": p["venv_manifest"].sha256,
                    "reviewed_materialization_sha256": p[
                        "reviewed_materialization"
                    ].sha256,
                }
                if reviewed
                else {}
            ),
            "state": "INACTIVE_MATERIALIZED_NOT_REBOUND",
            "plan_sha256": p["materialization_plan_sha256"],
            "source_commit": p["source_commit"],
            "source_tree": p["source_tree"],
            "source_files": d.get("candidate_source_files", 4442),
            "venv_entries": d.get("candidate_venv_entries", 4024),
            "runtime_changed": False,
            "new_admission": False,
            "provider_calls": 0,
            "db_writes": 0,
        }
    )
    if materialization_override:
        mat = amended(mat, **materialization_override)
    x = {
        "schema": "ta.schema133.source-only-role-probe/1",
        "historical_db_binding_sha256": p["db"].sha256,
        "historical_db_activation_sha256": p["activation"].sha256,
        "database_binding_sha256": b["database_binding_sha256"],
        "role": B.ROLE,
        "db_schema": B.SCHEMA,
        "required_tables": b["required_tables"],
        "read_only_transaction": True,
        "role_grants_verified": True,
        "no_role_membership": True,
        "no_db_write": True,
        "provider_calls": 0,
        "role_restricted_readback": t["role_restricted_readback"],
    }
    pre = e(
        dict(
            x,
            observed_utc=at(6),
            source_commit=t["source_commit"],
            source_tree=t["source_tree"],
            source_manifest_sha256=t["application_source_manifest_sha256"],
        )
    )
    post = e(
        dict(
            x,
            observed_utc=at(4),
            source_commit=p["source_commit"],
            source_tree=p["source_tree"],
            source_manifest_sha256=p["manifest"].sha256,
        )
    )
    pk = e(
        {
            "schema": "ta.schema133.source-only-approved-package/1",
            "draft_sha256": dp,
            "materialization_sha256": mat.sha256,
            "pre_role_sha256": pre.sha256,
            "scope": "SOURCE_ONLY_NO_DB_WRITE",
            "external_authorization_required": True,
            "amc_successor_plist_sha256": "c" * 64,
            "amc_successor_launcher_sha256": "d" * 64,
        }
    )
    oa = e(
        {
            "schema": "ta.schema133.source-only-authorization/1",
            "actual_owner_confirmed": True,
            "scope": "SOURCE_ONLY_NO_DB_WRITE",
            "package_sha256": pk.sha256,
            "owner_message_id": "Sentinel_" + "a" * 32,
            "owner_reply_to": "Sentinel_" + "b" * 32,
            "approved_at_utc": at(5),
        }
    )
    sb = e(
        {
            "schema": "ta.schema133.source-release-binding/1",
            "draft_sha256": dp,
            "package_sha256": pk.sha256,
            "materialization_sha256": mat.sha256,
            "pre_role_sha256": pre.sha256,
            "owner_authorization_sha256": oa.sha256,
            "source_commit": p["source_commit"],
            "source_tree": p["source_tree"],
            "source_manifest_sha256": p["manifest"].sha256,
            "historical_db_binding_sha256": p["db"].sha256,
            "historical_db_activation_sha256": p["activation"].sha256,
            "historical_db_source_commit": b["ta_source_release"],
            "db_schema": B.SCHEMA,
            "role": B.ROLE,
        }
    )
    shared = {
        "source_release_binding_sha256": sb.sha256,
        "historical_db_activation_sha256": p["activation"].sha256,
        "approved_package_sha256": pk.sha256,
    }
    nt = e(
        dict(
            t,
            **shared,
            schema="tender.arc-owner-chat-readiness/4",
            source_commit=p["source_commit"],
            source_tree=p["source_tree"],
            application_source_manifest_sha256=p["manifest"].sha256,
            prior_ready_sha256=p["ta"].sha256,
            readiness_generation=10,
            pid=101,
            socket=dict(t["socket"], ino=12),
            append_socket=dict(t["append_socket"], ino=13),
            observed_utc=at(3),
            post_role_sha256=post.sha256,
        )
    )
    nr = e(
        dict(
            r,
            **shared,
            schema="tender.arc-review-readiness/4",
            prior_arc_readiness_sha256=p["arc"].sha256,
            ta_readiness_sha256=nt.sha256,
            ta_source_commit=p["source_commit"],
            ta_source_tree=p["source_tree"],
            ta_application_source_manifest_sha256=p["manifest"].sha256,
            observed_utc=at(2),
        )
    )
    nm = e(
        dict(
            **shared,
            schema="amc.v7.schema133-source-only-readiness/1",
            state="AMC_V7_MATCHED",
            ta_readiness_sha256=nt.sha256,
            arc_readiness_sha256=nr.sha256,
            **{
                k: d[k]
                for k in (
                    "amc_v7_manifest_sha256",
                    "amc_v7_authorization_sha256",
                    "amc_v7_independent_sha256",
                    "prior_amc_plist_sha256",
                    "prior_amc_launcher_sha256",
                )
            },
            amc_successor_plist_sha256="c" * 64,
            amc_successor_launcher_sha256="d" * 64,
            pid=300,
            owner_registry_http=200,
            owner_analysis_http=200,
            direct_http=403,
            actual_get_only=True,
            no_test_mutation=True,
            provider_calls=0,
            observed_utc=at(1),
        )
    )
    return {
        "prior": p,
        "package": pk,
        "owner_authorization": oa,
        "binding": sb,
        "materialization": mat,
        "pre_role": pre,
        "post_role": post,
        "new_ta": nt,
        "new_arc": nr,
        "new_amc": nm,
        "now": NOW,
    }


class BindingTests(TestCase):
    def test_prior_and_matched_evidence_not_authority(self):
        p = prior()
        d = B.prior_draft(**p)
        self.assertEqual(d["state"], "INERT_NOT_AUTHORIZED")
        self.assertNotEqual(
            d["historical_db_source_commit"], d["candidate_source_commit"]
        )
        v = B.verify_successor(**successor(p))
        self.assertEqual(v["state"], "MATCHED_EVIDENCE_ONLY_NOT_AUTHORITY")
        self.assertFalse(v["deployment_authority"])
        self.assertFalse(v["provider_authority"])

    def test_prior_wrong_source_or_generation_or_historical_db_denied(self):
        for key, change in [
            ("ta", {"readiness_generation": 10}),
            ("db", {"ta_source_release": "b" * 40}),
            ("activation", {"head": "132_owner_mutation_receipts"}),
            ("arc", {"ta_binding_sha256": "0" * 64}),
            ("amc_independent", {"verdict": "HOLD"}),
            ("qualification", {"db_writes": 1}),
        ]:
            with self.subTest(key=key):
                p = prior()
                p[key] = amended(p[key], **change)
                with self.assertRaises(ValueError):
                    B.prior_draft(**p)

    def test_actual_pins_duplicate_keys_and_noncanonical_new_denied(self):
        p = prior()
        p["db"] = B.Evidence(p["db"].raw + b" ", p["db"].sha256)
        with self.assertRaisesRegex(ValueError, "evidence_pin"):
            B.prior_draft(**p)
        bad = b'{"k":1,"k":2}'
        with self.assertRaisesRegex(ValueError, "duplicate_receipt_key"):
            B.Evidence(bad, B.sha(bad)).object()
        p = prior()
        s = successor(p)
        raw = s["new_ta"].raw + b" "
        s["new_ta"] = B.Evidence(raw, B.sha(raw))
        with self.assertRaisesRegex(ValueError, "evidence_shape"):
            B.verify_successor(**s)

    def test_successor_rejects_legacy_receipt_reuse_wrong_role_scope_or_clock(self):
        cases = [
            ("new_ta", {"schema": "tender.arc-owner-chat-readiness/3"}),
            ("new_ta", {"source_commit": "a" * 40}),
            ("new_ta", {"readiness_generation": 9}),
            ("new_ta", {"append_policy_sha256": "0" * 64}),
            ("new_ta", {"observed_utc": at(60)}),
            ("new_arc", {"gateway_pid": 201}),
            ("new_arc", {"ta_readiness_sha256": "0" * 64}),
            ("new_arc", {"ta_source_commit": "a" * 40}),
            ("new_amc", {"amc_v7_manifest_sha256": "0" * 64}),
            ("new_amc", {"direct_http": 200}),
            ("new_amc", {"no_test_mutation": False}),
            ("post_role", {"no_role_membership": False}),
            ("post_role", {"required_tables": []}),
            ("post_role", {"observed_utc": at(9)}),
            ("owner_authorization", {"actual_owner_confirmed": False}),
            ("materialization", {"new_admission": True}),
            ("binding", {"historical_db_activation_sha256": "0" * 64}),
            ("post_role", {"provider_calls": 1}),
        ]
        for key, change in cases:
            with self.subTest(key=key, change=change):
                s = successor(prior())
                s[key] = amended(s[key], **change)
                with self.assertRaises(ValueError):
                    B.verify_successor(**s)

    def _repin_receipt_chain(self, s):
        # Prove denial by the semantic gate, not merely a stale outer digest.
        s["new_arc"] = amended(s["new_arc"], ta_readiness_sha256=s["new_ta"].sha256)
        s["new_amc"] = amended(
            s["new_amc"],
            ta_readiness_sha256=s["new_ta"].sha256,
            arc_readiness_sha256=s["new_arc"].sha256,
        )

    def test_f01_swapped_old_sockets_and_shared_new_identity_denied(self):
        for kind in ("swap", "reuse_cross", "shared_new"):
            with self.subTest(kind=kind):
                s = successor(prior())
                old = s["prior"]["ta"].object()
                nt = s["new_ta"].object()
                if kind == "swap":
                    a = dict(nt["socket"], ino=old["append_socket"]["ino"])
                    b = dict(nt["append_socket"], ino=old["socket"]["ino"])
                elif kind == "reuse_cross":
                    a = dict(nt["socket"], ino=old["append_socket"]["ino"])
                    b = nt["append_socket"]
                else:
                    a = nt["socket"]
                    b = dict(nt["append_socket"], ino=a["ino"])
                s["new_ta"] = amended(s["new_ta"], socket=a, append_socket=b)
                self._repin_receipt_chain(s)
                with self.assertRaisesRegex(ValueError, "successor_ta"):
                    B.verify_successor(**s)

    def test_f02_rehashed_contradiction_and_strict_future_envelopes(self):
        for key in ("new_ta", "new_arc", "new_amc"):
            with self.subTest(key=key):
                s = successor(prior())
                s[key] = amended(s[key], migration_applied=True, db_writes=9)
                self._repin_receipt_chain(s)
                with self.assertRaisesRegex(ValueError, "future_receipt_keys"):
                    B.verify_successor(**s)
        # Earlier source-only receipts are pinned before downstream chain checks;
        # fail on unknown fields even if later references were not yet created.
        for key in ("owner_authorization", "materialization", "pre_role", "post_role"):
            with self.subTest(key=key):
                s = successor(prior())
                s[key] = amended(s[key], migration_applied=True)
                with self.assertRaisesRegex(ValueError, "future_receipt_keys"):
                    B.verify_successor(**s)
        s = successor(prior())
        nt = s["new_ta"].object()
        meta = nt["source_reads"]
        meta["provider_calls"] = 1
        s["new_ta"] = amended(s["new_ta"], source_reads=meta)
        self._repin_receipt_chain(s)
        with self.assertRaisesRegex(ValueError, "successor_ta"):
            B.verify_successor(**s)

    def test_reviewed_v2_and_original_v1_compatible(self):
        p = reviewed_prior()
        d = B.prior_draft(**p)
        self.assertEqual(d["schema"], "ta.schema133.source-release-draft/2")
        self.assertEqual(d["candidate_source_files"], 3)
        self.assertEqual(d["candidate_venv_entries"], 3)
        self.assertEqual(d["candidate_normal_pass"], 21)
        result = B.verify_successor(**successor(p))
        self.assertEqual(result["state"], "MATCHED_EVIDENCE_ONLY_NOT_AUTHORITY")
        self.assertFalse(result["deployment_authority"])
        legacy = B.prior_draft(**prior())
        self.assertEqual(legacy["schema"], "ta.schema133.source-release-draft/1")
        self.assertNotIn("candidate_venv_entries", legacy)

    def test_reviewed_missing_pin_and_count_denied(self):
        for k, change in [
            ("reviewed_materialization", {"source_files": 4}),
            ("reviewed_materialization", {"venv_entries": 4}),
            ("reviewed_materialization", {"materialization_plan_sha256": "f" * 64}),
            ("reviewed_materialization", {"verdict": "HOLD"}),
            ("reviewed_materialization", {"extra": True}),
            ("reviewed_materialization", {"normal_pass": 16, "optimized_pass": 16}),
            ("qualification", {"db_writes": 1}),
            ("manifest", {"files": []}),
            ("venv_manifest", {"counts": {"directory": 1, "file": 2, "symlink": 0}}),
        ]:
            with self.subTest(k=k, change=change):
                p = reviewed_prior()
                p[k] = amended(p[k], **change)
                with self.assertRaises(ValueError):
                    B.prior_draft(**p)
        for missing in ("venv_manifest", "reviewed_materialization"):
            p = reviewed_prior()
            del p[missing]
            with self.assertRaisesRegex(ValueError, "reviewed_materialization_inputs"):
                B.prior_draft(**p)
        p = reviewed_prior()
        del p["venv_manifest"], p["reviewed_materialization"]
        with self.assertRaisesRegex(ValueError, "inactive_candidate"):
            B.prior_draft(**p)

    def test_reviewed_rehashed_malformed_manifest_and_qualification(self):
        # A fully rehashed synthetic package cannot bypass strict schema/census.
        for kind in ("duplicate_venv", "venv_census", "source_duplicate", "db_write"):
            p = reviewed_prior()
            vm = p["venv_manifest"].object()
            sm = p["manifest"].object()
            q = p["qualification"].object()
            if kind == "duplicate_venv":
                vm["entries"][2]["path"] = vm["entries"][1]["path"]
            elif kind == "venv_census":
                vm["counts"] = {"directory": 1, "file": 2, "symlink": 0}
            elif kind == "source_duplicate":
                sm["files"][2]["path"] = sm["files"][1]["path"]
            else:
                q["db_writes"] = 1
            p["manifest"] = e(sm)
            p["venv_manifest"] = e(vm)
            p["qualification"] = e(
                dict(
                    q,
                    candidate_manifest_sha256=p["manifest"].sha256,
                    venv_manifest_sha256=p["venv_manifest"].sha256,
                )
            )
            p["reviewed_materialization"] = amended(
                p["reviewed_materialization"],
                source_manifest_sha256=p["manifest"].sha256,
                venv_manifest_sha256=p["venv_manifest"].sha256,
                qualification_sha256=p["qualification"].sha256,
            )
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                B.prior_draft(**p)

    def test_reviewed_successor_rehashed_materialization_contradiction(self):
        for change in (
            {"source_files": 4442},
            {"venv_entries": 4024},
            {"source_manifest_sha256": "0" * 64},
            {"venv_manifest_sha256": "0" * 64},
            {"reviewed_materialization_sha256": "0" * 64},
            {"schema": "ta.owner-schema133-inactive-release-materialized/1"},
            {"runtime_changed": True},
        ):
            with self.subTest(change=change):
                # Rebuild all downstream synthetic pins; reject by exact semantics.
                s = successor(reviewed_prior(), materialization_override=change)
                with self.assertRaisesRegex(ValueError, "materialization"):
                    B.verify_successor(**s)
