"""Pure schema133 source-only successor evidence, NEVER release authority.
Hashes must be from separately authenticated independent evidence and actual
owner approval. No file, DB, process, transport, grant or receipt publishing.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PurePosixPath

HEX = re.compile(r"[0-9a-f]{64}")
GIT = re.compile(r"[0-9a-f]{40}")
SCHEMA = "133_owner_coverage_stream"
ROLE = "arvectum_owner_registry"
MAX_AGE = timedelta(minutes=15)


def need(ok, problem):
    if not ok:
        raise ValueError(problem)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(v):
    return (
        json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def _unique(pairs):
    d = {}
    for k, v in pairs:
        need(k not in d, "duplicate_receipt_key")
        d[k] = v
    return d


@dataclass(frozen=True)
class Evidence:
    raw: bytes
    sha256: str

    def object(self, *, new=False):
        need(
            type(self.raw) is bytes
            and 0 < len(self.raw) <= 2 * 1024 * 1024
            and type(self.sha256) is str
            and HEX.fullmatch(self.sha256)
            and sha(self.raw) == self.sha256,
            "evidence_pin",
        )
        o = json.loads(
            self.raw,
            object_pairs_hook=_unique,
            parse_constant=lambda _: need(False, "nonfinite_receipt"),
        )
        need(
            type(o) is dict and (not new or canonical(o) == self.raw), "evidence_shape"
        )
        return o


def clock(s):
    t = datetime.fromisoformat(s)
    need(t.utcoffset() == timedelta(0), "receipt_clock")
    return t


def fresh(s, now):
    t = clock(s)
    need(now - MAX_AGE <= t <= now, "receipt_stale_or_future")
    return t


def positive(n):
    return type(n) is int and n > 0


def same(a, b, keys):
    return all(a[k] == b[k] for k in keys)


def flags(o, *keys):
    return all(o[k] is True for k in keys)


def zero(n):
    return type(n) is int and n == 0


TA_FIXED = (
    "existing_db_binding_sha256",
    "append132_db_binding_sha256",
    "coverage133_db_binding_sha256",
    "db_schema",
    "role",
    "catalog_sha256",
    "tool_catalog_sha256",
    "append_tool_catalog_sha256",
    "append_policy_sha256",
    "owner_actor_sha256",
    "service_label",
)
ARC_FIXED = (
    "append132_db_binding_sha256",
    "coverage133_db_binding_sha256",
    "db_schema",
    "append_tool_catalog_sha256",
    "append_policy_sha256",
    "owner_actor_sha256",
    "tool_catalog_sha256",
    "gateway_pid",
    "gateway_launcher_sha256",
    "gateway_plist_sha256",
    "raw_catalog_sha256",
    "review_module_sha256",
    "runtime_manifest_sha256",
    "socket",
    "ta_binding_sha256",
)


# Exact future envelope keys, not a subset check. Additional claims such as
# migration_applied or db_writes cannot coexist with source-only evidence.
SHARED = {
    "source_release_binding_sha256",
    "historical_db_activation_sha256",
    "approved_package_sha256",
}
AUTH_KEYS = {
    "schema",
    "actual_owner_confirmed",
    "scope",
    "package_sha256",
    "owner_message_id",
    "owner_reply_to",
    "approved_at_utc",
}
MAT_KEYS = {
    "schema",
    "state",
    "plan_sha256",
    "source_commit",
    "source_tree",
    "source_files",
    "venv_entries",
    "runtime_changed",
    "new_admission",
    "provider_calls",
    "db_writes",
}
ROLE_KEYS = {
    "schema",
    "historical_db_binding_sha256",
    "historical_db_activation_sha256",
    "database_binding_sha256",
    "role",
    "db_schema",
    "required_tables",
    "read_only_transaction",
    "role_grants_verified",
    "no_role_membership",
    "no_db_write",
    "provider_calls",
    "role_restricted_readback",
    "observed_utc",
    "source_commit",
    "source_tree",
    "source_manifest_sha256",
}
ROLE_META_KEYS = {
    "state",
    "schema_revision",
    "server_major",
    "no_db_write",
    "owner_tenders",
    "contracts",
}
TA_KEYS = (
    set(TA_FIXED)
    | SHARED
    | {
        "schema",
        "state",
        "write_mode",
        "source_commit",
        "source_tree",
        "application_source_manifest_sha256",
        "prior_ready_sha256",
        "readiness_generation",
        "pid",
        "post_role_sha256",
        "role_restricted_readback",
        "no_db_write_at_startup",
        "provider_calls",
        "socket",
        "append_socket",
        "observed_utc",
        "source_reads",
    }
)
SOURCE_READ_KEYS = {
    "current_official_status_verified",
    "held_notice_verified",
    "held_originals",
    "market_complete",
    "market_count",
    "market_source_state",
    "tool_count",
}
ARC_KEYS = (
    set(ARC_FIXED)
    | SHARED
    | {
        "schema",
        "state",
        "prior_arc_readiness_sha256",
        "ta_readiness_sha256",
        "ta_source_commit",
        "ta_source_tree",
        "ta_application_source_manifest_sha256",
        "observed_utc",
    }
)
AMC_KEYS = SHARED | {
    "schema",
    "state",
    "ta_readiness_sha256",
    "arc_readiness_sha256",
    "amc_v7_manifest_sha256",
    "amc_v7_authorization_sha256",
    "amc_v7_independent_sha256",
    "prior_amc_plist_sha256",
    "prior_amc_launcher_sha256",
    "amc_successor_plist_sha256",
    "amc_successor_launcher_sha256",
    "pid",
    "owner_registry_http",
    "owner_analysis_http",
    "direct_http",
    "actual_get_only",
    "no_test_mutation",
    "provider_calls",
    "observed_utc",
}


def source_reads(x, prior):
    return (
        type(x) is dict
        and set(x) == SOURCE_READ_KEYS
        and x["current_official_status_verified"] is False
        and x["market_complete"] is False
        and same(x, prior, ("held_notice_verified", "held_originals", "tool_count"))
        and x["market_source_state"]
        in ("OBSERVED_SCOPED_ARCHIVE", "DATED_ARCHIVE_ONLY", "UNAVAILABLE")
        and (
            (x["market_count"] is None)
            if x["market_source_state"] == "UNAVAILABLE"
            else (type(x["market_count"]) is int and x["market_count"] >= 0)
        )
    )


def socket(x):
    return (
        type(x) is dict
        and set(x) == {"path", "dev", "ino", "mode"}
        and type(x["path"]) is str
        and x["path"].startswith("/")
        and positive(x["dev"])
        and positive(x["ino"])
        and x["mode"] == 384
    )


def role_readback(meta, a):
    need(
        type(meta) is dict
        and set(meta) == ROLE_META_KEYS
        and meta["state"] == "DEDICATED_ROLE_DB_READBACK_PASS"
        and meta["schema_revision"] == SCHEMA
        and meta["server_major"] == 19
        and meta["no_db_write"] is True
        and all(
            type(meta[k]) is int and meta[k] >= a[v]
            for k, v in (
                ("owner_tenders", "post_owner_count"),
                ("contracts", "post_contract_count"),
            )
        ),
        "role_readback",
    )


def _reviewed_materialization(
    reviewed,
    venv_manifest,
    manifest,
    qualification,
    source_commit,
    source_tree,
    materialization_plan_sha256,
):
    """The external review pin selects exact /2 inputs; never authenticates them."""
    need(
        type(reviewed) is Evidence and type(venv_manifest) is Evidence,
        "reviewed_materialization_inputs",
    )
    review = reviewed.object(new=True)
    sm, vm, q = (
        manifest.object(),
        venv_manifest.object(),
        qualification.object(new=True),
    )
    need(
        set(review)
        == {
            "schema",
            "verdict",
            "source_commit",
            "source_tree",
            "source_manifest_sha256",
            "source_files",
            "venv_manifest_sha256",
            "venv_entries",
            "qualification_sha256",
            "materialization_plan_sha256",
            "normal_pass",
            "optimized_pass",
        }
        and review["schema"] == "ta.schema133.reviewed-materialization/2"
        and review["verdict"] == "SOURCE_GO_INACTIVE_ONLY"
        and review["source_commit"] == source_commit
        and review["source_tree"] == source_tree
        and review["source_manifest_sha256"] == manifest.sha256
        and review["venv_manifest_sha256"] == venv_manifest.sha256
        and review["qualification_sha256"] == qualification.sha256
        and review["materialization_plan_sha256"] == materialization_plan_sha256
        and all(
            positive(review[k])
            for k in (
                "source_files",
                "venv_entries",
                "normal_pass",
                "optimized_pass",
            )
        )
        and review["normal_pass"] == review["optimized_pass"] >= 17,
        "reviewed_materialization",
    )
    need(
        set(sm) == {"source_commit", "tree", "files"}
        and type(sm["files"]) is list
        and len(sm["files"]) == review["source_files"],
        "reviewed_source_count",
    )
    need(
        set(vm) == {"python", "interpreter_sha256", "entries", "counts"}
        and vm["python"] == "3.15.3"
        and type(vm["interpreter_sha256"]) is str
        and HEX.fullmatch(vm["interpreter_sha256"])
        and type(vm["entries"]) is list
        and len(vm["entries"]) == review["venv_entries"],
        "reviewed_venv_manifest",
    )
    census = {"file": 0, "directory": 0, "symlink": 0}
    names = set()
    for row in vm["entries"]:
        need(
            type(row) is dict and {"path", "mode", "kind"} <= set(row),
            "venv_manifest_row",
        )
        pathstr, mode, kind = row["path"], row["mode"], row["kind"]
        need(
            type(pathstr) is str and type(mode) is str and type(kind) is str,
            "venv_manifest_row",
        )
        path = PurePosixPath(pathstr)
        need(
            not path.is_absolute()
            and path.parts
            and ".." not in path.parts
            and str(path) == pathstr
            and pathstr not in names
            and not any(ord(c) < 32 for c in pathstr)
            and re.fullmatch(r"0o[0-7]{3,4}", mode)
            and kind in census,
            "venv_manifest_row",
        )
        base = {"path", "mode", "kind"}
        if kind == "file":
            need(
                set(row) == base | {"bytes", "sha256"}
                and type(row["bytes"]) is int
                and row["bytes"] >= 0
                and type(row["sha256"]) is str
                and HEX.fullmatch(row["sha256"]),
                "venv_manifest_file",
            )
        elif kind == "directory":
            need(set(row) == base, "venv_manifest_directory")
        else:
            need(
                set(row) == base | {"target"}
                and type(row["target"]) is str
                and 0 < len(row["target"]) <= 4096
                and not any(ord(c) < 32 for c in row["target"]),
                "venv_manifest_symlink",
            )
        names.add(pathstr)
        census[kind] += 1
    need(
        type(vm["counts"]) is dict
        and vm["counts"] == census
        and all(type(v) is int for v in vm["counts"].values()),
        "venv_manifest_census",
    )
    need(
        set(q)
        == {
            "candidate_commit",
            "candidate_tree",
            "candidate_manifest_sha256",
            "manifest_verified_rows",
            "state",
            "schema_binding_unchanged",
            "db_writes",
            "provider_calls",
            "qualification",
            "venv_manifest_sha256",
            "venv_verified_entries",
        }
        and q["venv_manifest_sha256"] == venv_manifest.sha256
        and type(q["venv_verified_entries"]) is int
        and q["venv_verified_entries"] == review["venv_entries"]
        and type(q["manifest_verified_rows"]) is int
        and q["qualification"]
        == {
            "normal_pass": review["normal_pass"],
            "optimized_pass": review["optimized_pass"],
        }
        and all(type(v) is int for v in q["qualification"].values()),
        "reviewed_qualification",
    )
    return {
        "reviewed_materialization_sha256": reviewed.sha256,
        "candidate_venv_manifest_sha256": venv_manifest.sha256,
        "candidate_source_files": review["source_files"],
        "candidate_venv_entries": review["venv_entries"],
        "candidate_normal_pass": review["normal_pass"],
        "candidate_optimized_pass": review["optimized_pass"],
    }


def prior_draft(
    *,
    db,
    activation,
    ta,
    arc,
    amc_manifest,
    amc_authorization,
    amc_independent,
    amc_plist_sha256,
    amc_launcher_sha256,
    source_commit,
    source_tree,
    manifest,
    qualification,
    materialization_plan_sha256,
    reviewed_materialization=None,
    venv_manifest=None,
):
    """Immutable current predecessor reconciliation; no admission."""
    b, a, t, r, m, auth, ia, sm, q = (
        x.object()
        for x in (
            db,
            activation,
            ta,
            arc,
            amc_manifest,
            amc_authorization,
            amc_independent,
            manifest,
            qualification,
        )
    )
    need(
        all(
            HEX.fullmatch(x)
            for x in (
                amc_plist_sha256,
                amc_launcher_sha256,
                materialization_plan_sha256,
            )
        )
        and all(
            GIT.fullmatch(x)
            for x in (source_commit, source_tree, b["ta_source_release"])
        )
        and source_commit != b["ta_source_release"],
        "source_identity",
    )
    need(
        b["schema"] == "ta.owner-coverage133-db-binding/1"
        and b["schema_revision"] == SCHEMA
        and b["server_major"] == 19
        and b["role"] == ROLE
        and b["admitted"] is True
        and b["required_tables"] == sorted(set(b["required_tables"]))
        and "public.owner_coverage_receipts" in b["required_tables"]
        and a["schema"] == "ta.owner-coverage133-database-activation/1"
        and a["head"] == SCHEMA
        and flags(
            a,
            "schema_verified",
            "role_grants_verified",
            "preexisting_rows_preserved",
            "coverage_table_empty",
        )
        and same(
            a,
            b,
            (
                "ta_source_release",
                "catalog_sha256",
                "database_binding_sha256",
                "prior_append132_db_binding_sha256",
            ),
        )
        and all(
            type(a[k]) is int and a[k] >= 0
            for k in ("post_owner_count", "post_contract_count")
        ),
        "historical_db_binding",
    )
    need(
        t["schema"] == "tender.arc-owner-chat-readiness/3"
        and t["state"] == "TA_CHAT_READY"
        and t["write_mode"] == "PROTECTED_PLUS_APPEND"
        and t["readiness_generation"] == 9
        and t["source_commit"] == b["ta_source_release"]
        and t["db_schema"] == SCHEMA
        and t["role"] == ROLE
        and t["approved_package_sha256"] == a["package_sha256"]
        and t["coverage133_db_binding_sha256"] == db.sha256
        and t["append132_db_binding_sha256"] == b["prior_append132_db_binding_sha256"]
        and t["catalog_sha256"] == b["catalog_sha256"]
        and positive(t["pid"])
        and t["no_db_write_at_startup"] is True
        and zero(t["provider_calls"])
        and socket(t["socket"])
        and socket(t["append_socket"]),
        "prior_ta",
    )
    role_readback(t["role_restricted_readback"], a)
    need(
        r["schema"] == "tender.arc-review-readiness/3"
        and r["state"] == "ARC_REVIEW_READY"
        and r["ta_readiness_sha256"] == ta.sha256
        and r["ta_source_commit"] == t["source_commit"]
        and r["ta_source_tree"] == t["source_tree"]
        and r["ta_application_source_manifest_sha256"]
        == t["application_source_manifest_sha256"]
        and same(
            r,
            t,
            (
                "approved_package_sha256",
                "coverage133_db_binding_sha256",
                "append132_db_binding_sha256",
                "db_schema",
                "tool_catalog_sha256",
                "append_tool_catalog_sha256",
                "append_policy_sha256",
                "owner_actor_sha256",
            ),
        )
        and r["ta_binding_sha256"] == t["existing_db_binding_sha256"]
        and clock(r["observed_utc"]) >= clock(t["observed_utc"])
        and positive(r["gateway_pid"])
        and socket(r["socket"]),
        "prior_arc",
    )
    need(
        m["schema"] == "amc.owner-ui-v7-inert/1"
        and m["state"] == "STAGED_NOT_AUTHORIZED"
        and m["production_changed"] is False
        and auth["schema"] == "amc.owner-ui-v7-authorization/1"
        and m["scope"] == "OWNER_ONLY_OPERATOR_PROJECT_DTR_UI_V7"
        and ia["schema"] == "amc.owner-ui-v7-independent/1"
        and ia["verdict"] == "GO"
        and ia["manifest_sha256"] == amc_manifest.sha256
        and auth["manifest_sha256"] == amc_manifest.sha256
        and auth["independent_sha256"] == amc_independent.sha256
        and auth["actual_owner_confirmed"] is True
        and auth["scope"] == ia["scope"] == m["scope"]
        and all(
            re.fullmatch(r"Sentinel_[0-9a-f]{32}", auth[k])
            for k in ("owner_message_id", "owner_reply_to")
        )
        and auth["owner_message_id"] != auth["owner_reply_to"],
        "prior_amc_v7",
    )
    reviewed = None
    if reviewed_materialization is not None or venv_manifest is not None:
        reviewed = _reviewed_materialization(
            reviewed_materialization,
            venv_manifest,
            manifest,
            qualification,
            source_commit,
            source_tree,
            materialization_plan_sha256,
        )
    need(
        sm["source_commit"] == q["candidate_commit"] == source_commit
        and sm["tree"] == q["candidate_tree"] == source_tree
        and q["candidate_manifest_sha256"] == manifest.sha256
        and len(sm["files"])
        == q["manifest_verified_rows"]
        == (reviewed["candidate_source_files"] if reviewed else 4442)
        and q["state"] == "READY_INACTIVE_SOURCE_COMPOSITION_NOT_AUTHORIZED"
        and q["schema_binding_unchanged"] == SCHEMA
        and zero(q["db_writes"])
        and zero(q["provider_calls"])
        and q["qualification"]["normal_pass"]
        == q["qualification"]["optimized_pass"]
        == (reviewed["candidate_normal_pass"] if reviewed else 17),
        "inactive_candidate",
    )
    names = set()
    for row in sm["files"]:
        path = PurePosixPath(row["path"])
        need(
            set(row) == {"path", "git_mode", "sha256"}
            and not path.is_absolute()
            and path.parts
            and ".." not in path.parts
            and str(path) == row["path"]
            and row["path"] not in names
            and row["git_mode"] in ("100644", "100755")
            and HEX.fullmatch(row["sha256"]),
            "source_manifest_row",
        )
        names.add(row["path"])
    return {
        "schema": (
            "ta.schema133.source-release-draft/2"
            if reviewed
            else "ta.schema133.source-release-draft/1"
        ),
        **(reviewed or {}),
        "state": "INERT_NOT_AUTHORIZED",
        "historical_db_binding_sha256": db.sha256,
        "historical_db_activation_sha256": activation.sha256,
        "historical_db_source_commit": b["ta_source_release"],
        "prior_ta_sha256": ta.sha256,
        "prior_arc_sha256": arc.sha256,
        "prior_application_package_sha256": t["approved_package_sha256"],
        "prior_ta_generation": 9,
        "amc_v7_manifest_sha256": amc_manifest.sha256,
        "amc_v7_authorization_sha256": amc_authorization.sha256,
        "amc_v7_independent_sha256": amc_independent.sha256,
        "prior_amc_plist_sha256": amc_plist_sha256,
        "prior_amc_launcher_sha256": amc_launcher_sha256,
        "candidate_source_commit": source_commit,
        "candidate_source_tree": source_tree,
        "candidate_manifest_sha256": manifest.sha256,
        "candidate_qualification_sha256": qualification.sha256,
        "materialization_plan_sha256": materialization_plan_sha256,
        "db_schema": SCHEMA,
        "role": ROLE,
        "provider_authority": False,
        "deployment_authority": False,
    }


def verify_successor(
    *,
    prior,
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
    """Matching evidence only; not an authentication or authorization function.

    `package` represents an externally authenticated owner-approved package;
    its shape cannot prove consent. All pin origins and actual observations
    must be independently verified by the eventual deployment gate.
    """
    need(type(now) is datetime and now.utcoffset() == timedelta(0), "review_clock")
    return _verify_successor_common(
        prior=prior,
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


def _verify_successor_common(
    *,
    prior,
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
    prior_v8=None,
):
    """Shared pure semantic gate; always reconstructs and validates its draft."""
    need(type(now) is datetime and now.utcoffset() == timedelta(0), "review_clock")
    v8 = prior_v8 is not None
    if v8:
        from . import source_release_binding_v8 as V8

        need(
            type(prior_v8) is dict and prior_v8.get("prior") is prior, "v8_legacy_prior"
        )
        d = V8.prior_draft_v8(**prior_v8)
        amc_keys = V8.V8_AMC_KEYS
        package_schema, auth_schema, binding_schema = V8.PACKAGE, V8.AUTH, V8.BINDING
        scope = V8.SCOPE
    else:
        d = prior_draft(**prior)
        amc_keys = AMC_KEYS
        package_schema = "ta.schema133.source-only-approved-package/1"
        auth_schema = "ta.schema133.source-only-authorization/1"
        binding_schema = "ta.schema133.source-release-binding/1"
        scope = "SOURCE_ONLY_NO_DB_WRITE"
    b = prior["db"].object()
    a = prior["activation"].object()
    t = prior["ta"].object()
    r = prior["arc"].object()
    pk, oa, sb, mat, pre, post, nt, nr, nm = (
        x.object(new=True)
        for x in (
            package,
            owner_authorization,
            binding,
            materialization,
            pre_role,
            post_role,
            new_ta,
            new_arc,
            new_amc,
        )
    )
    reviewed = v8 or d["schema"] == "ta.schema133.source-release-draft/2"
    reviewed_mat_keys = {
        "source_manifest_sha256",
        "venv_manifest_sha256",
        "reviewed_materialization_sha256",
    }
    for receipt, keys in (
        (oa, AUTH_KEYS),
        (mat, MAT_KEYS | reviewed_mat_keys if reviewed else MAT_KEYS),
        (pre, ROLE_KEYS),
        (post, ROLE_KEYS),
        (nt, TA_KEYS),
        (nr, ARC_KEYS),
        (nm, amc_keys),
    ):
        need(set(receipt) == keys, "future_receipt_keys")
    dp = sha(canonical(d))
    current = d["candidate_source_commit"]
    tree = d["candidate_source_tree"]
    need(
        all(
            HEX.fullmatch(pk[k])
            for k in ("amc_successor_plist_sha256", "amc_successor_launcher_sha256")
        )
        and pk
        == {
            "schema": package_schema,
            "draft_sha256": dp,
            "materialization_sha256": materialization.sha256,
            "pre_role_sha256": pre_role.sha256,
            "scope": scope,
            "external_authorization_required": True,
            "amc_successor_plist_sha256": pk["amc_successor_plist_sha256"],
            "amc_successor_launcher_sha256": pk["amc_successor_launcher_sha256"],
        },
        "source_package",
    )
    if v8:
        V8._successor_preimage_safe(d, pk)
    need(
        oa["schema"] == auth_schema
        and oa["actual_owner_confirmed"] is True
        and oa["scope"] == pk["scope"]
        and oa["package_sha256"] == package.sha256
        and all(
            re.fullmatch(r"Sentinel_[0-9a-f]{32}", oa[k])
            for k in ("owner_message_id", "owner_reply_to")
        )
        and oa["owner_message_id"] != oa["owner_reply_to"],
        "owner_authorization_evidence",
    )
    at = fresh(oa["approved_at_utc"], now)
    if v8:
        V8._preflight_clock(d, at, now, oa)
    need(
        mat["schema"]
        == (
            "ta.owner-schema133-inactive-release-materialized/2"
            if reviewed
            else "ta.owner-schema133-inactive-release-materialized/1"
        )
        and mat["state"] == "INACTIVE_MATERIALIZED_NOT_REBOUND"
        and mat["plan_sha256"] == d["materialization_plan_sha256"]
        and mat["source_commit"] == current
        and mat["source_tree"] == tree
        and mat["source_files"] == (d["candidate_source_files"] if reviewed else 4442)
        and mat["venv_entries"] == (d["candidate_venv_entries"] if reviewed else 4024)
        and (
            not reviewed
            or (
                type(mat["source_files"]) is int
                and type(mat["venv_entries"]) is int
                and mat["source_manifest_sha256"] == d["candidate_manifest_sha256"]
                and mat["venv_manifest_sha256"] == d["candidate_venv_manifest_sha256"]
                and mat["reviewed_materialization_sha256"]
                == d["reviewed_materialization_sha256"]
            )
        )
        and mat["runtime_changed"] is False
        and mat["new_admission"] is False
        and zero(mat["provider_calls"])
        and zero(mat["db_writes"]),
        "materialization",
    )
    expected = {
        "schema": binding_schema,
        "draft_sha256": dp,
        "package_sha256": package.sha256,
        "materialization_sha256": materialization.sha256,
        "pre_role_sha256": pre_role.sha256,
        "source_commit": current,
        "source_tree": tree,
        "source_manifest_sha256": d["candidate_manifest_sha256"],
        "owner_authorization_sha256": owner_authorization.sha256,
        "historical_db_binding_sha256": prior["db"].sha256,
        "historical_db_activation_sha256": prior["activation"].sha256,
        "historical_db_source_commit": d["historical_db_source_commit"],
        "db_schema": SCHEMA,
        "role": ROLE,
    }
    need(sb == expected, "source_release_binding")
    for x, commit_pin, tree_pin, manifest_pin in (
        (
            pre,
            t["source_commit"],
            t["source_tree"],
            t["application_source_manifest_sha256"],
        ),
        (post, current, tree, d["candidate_manifest_sha256"]),
    ):
        need(
            x["source_commit"] == commit_pin
            and x["source_tree"] == tree_pin
            and x["source_manifest_sha256"] == manifest_pin
            and x["schema"] == "ta.schema133.source-only-role-probe/1"
            and x["historical_db_binding_sha256"] == prior["db"].sha256
            and x["historical_db_activation_sha256"] == prior["activation"].sha256
            and x["database_binding_sha256"] == b["database_binding_sha256"]
            and x["role"] == ROLE
            and x["db_schema"] == SCHEMA
            and x["required_tables"] == b["required_tables"]
            and flags(
                x,
                "read_only_transaction",
                "role_grants_verified",
                "no_role_membership",
                "no_db_write",
            )
            and zero(x["provider_calls"]),
            "fresh_role_probe",
        )
        role_readback(x["role_restricted_readback"], a)
    ptime = fresh(pre["observed_utc"], now)
    posttime = fresh(post["observed_utc"], now)
    need(
        pre["role_restricted_readback"] == post["role_restricted_readback"]
        and ptime <= at <= posttime,
        "role_counts_or_order",
    )
    shared = {
        "source_release_binding_sha256": binding.sha256,
        "historical_db_activation_sha256": prior["activation"].sha256,
        "approved_package_sha256": package.sha256,
    }
    need(
        nt["schema"] == "tender.arc-owner-chat-readiness/4"
        and nt["state"] == "TA_CHAT_READY"
        and nt["write_mode"] == "PROTECTED_PLUS_APPEND"
        and nt["source_commit"] == current
        and nt["source_tree"] == tree
        and nt["application_source_manifest_sha256"] == d["candidate_manifest_sha256"]
        and nt["prior_ready_sha256"] == prior["ta"].sha256
        and nt["readiness_generation"] == 10
        and positive(nt["pid"])
        and nt["pid"] != t["pid"]
        and same(nt, t, TA_FIXED)
        and same(nt, shared, tuple(shared))
        and nt["post_role_sha256"] == post_role.sha256
        and nt["role_restricted_readback"] == post["role_restricted_readback"]
        and nt["no_db_write_at_startup"] is True
        and zero(nt["provider_calls"])
        and all(
            socket(nt[k])
            and nt[k]["path"] == t[k]["path"]
            and nt[k]["dev"] == t[k]["dev"]
            and nt[k]["ino"] != t[k]["ino"]
            for k in ("socket", "append_socket")
        )
        and len({(nt[k]["dev"], nt[k]["ino"]) for k in ("socket", "append_socket")})
        == 2
        and {
            (nt[k]["dev"], nt[k]["ino"]) for k in ("socket", "append_socket")
        }.isdisjoint({(t[k]["dev"], t[k]["ino"]) for k in ("socket", "append_socket")})
        and source_reads(nt["source_reads"], t["source_reads"]),
        "successor_ta",
    )
    ntime = fresh(nt["observed_utc"], now)
    need(posttime <= ntime and clock(t["observed_utc"]) < ntime, "ta_generation_clock")
    need(
        nr["schema"] == "tender.arc-review-readiness/4"
        and nr["state"] == "ARC_REVIEW_READY"
        and same(nr, r, ARC_FIXED)
        and same(nr, shared, tuple(shared))
        and nr["prior_arc_readiness_sha256"] == prior["arc"].sha256
        and nr["ta_readiness_sha256"] == new_ta.sha256
        and nr["ta_source_commit"] == current
        and nr["ta_source_tree"] == tree
        and nr["ta_application_source_manifest_sha256"]
        == d["candidate_manifest_sha256"],
        "successor_arc",
    )
    rtime = fresh(nr["observed_utc"], now)
    need(ntime <= rtime and clock(r["observed_utc"]) < rtime, "arc_clock")
    if v8:
        need(V8._amc_matches(nm, d, pk, shared, new_ta, new_arc), "successor_amc_v8")
    else:
        need(
            nm["schema"] == "amc.v7.schema133-source-only-readiness/1"
            and nm["state"] == "AMC_V7_MATCHED"
            and same(nm, shared, tuple(shared))
            and nm["ta_readiness_sha256"] == new_ta.sha256
            and nm["arc_readiness_sha256"] == new_arc.sha256
            and all(
                nm[k] == d[k]
                for k in (
                    "amc_v7_manifest_sha256",
                    "amc_v7_authorization_sha256",
                    "amc_v7_independent_sha256",
                    "prior_amc_plist_sha256",
                    "prior_amc_launcher_sha256",
                )
            )
            and same(
                nm, pk, ("amc_successor_plist_sha256", "amc_successor_launcher_sha256")
            )
            and positive(nm["pid"])
            and nm["owner_registry_http"] == 200
            and nm["owner_analysis_http"] == 200
            and nm["direct_http"] == 403
            and flags(nm, "actual_get_only", "no_test_mutation")
            and zero(nm["provider_calls"]),
            "successor_amc_v7",
        )
    need(rtime <= fresh(nm["observed_utc"], now), "amc_clock")
    return {
        "state": "MATCHED_EVIDENCE_ONLY_NOT_AUTHORITY",
        "source_release_binding_sha256": binding.sha256,
        "ta_readiness_sha256": new_ta.sha256,
        "arc_readiness_sha256": new_arc.sha256,
        "amc_readiness_sha256": new_amc.sha256,
        "provider_authority": False,
        "deployment_authority": False,
    }
