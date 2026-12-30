"""Server-only exact batch coordinator; existing coverage service is sole writer.

No transport route, approval creation, receipt minting, commit, retry, or
deployment. Caller owns fresh outer transaction and independent authorizers.
All new receipts must already be admitted in one exact private resolver.
"""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from . import analysis_service as analysis
from .analysis_catalog import Catalog
from .analysis_coverage import ReviewTarget
from .analysis_schemas import SHA
from .chat_schemas import DealID
from .chat_service import _json_bytes, _sha
from .coverage_receipt_readback import (
    CoverageReceiptExpectation,
    CoverageReceiptReadRequest,
    get_coverage_receipt_readback,
    ordered_coverage_receipt_digest,
)
from .coverage_requalification import _record, check_requalified_receipt
from .coverage_service import (
    MAX_RECEIPTS,
    CoverageCommand,
    _field_target,
    _projection,
    _stream,
    apply_coverage_review,
)
from .positive_review_custody import PositiveReviewResolver
from .schemas import StrictModel
from .service import RegisterConflict, _authorized


class RequalificationBatchRow(StrictModel):
    target: ReviewTarget
    historical_review_sha256: SHA
    historical_coverage_receipt_sha256: SHA
    old_field_sha256: SHA
    current_field_sha256: SHA
    field_plan_sha256: SHA
    new_review_sha256: SHA


class RequalificationBatchManifest(StrictModel):
    schema_name: Literal["ta.owner-coverage-requalification-batch/1"] = Field(
        alias="schema"
    )
    organization_id: Literal["arvectum"]
    deal_id: DealID
    catalog_sha256: SHA
    source_revision: SHA
    expected_registry_revision: Annotated[int, Field(ge=1)]
    expected_analysis_revision: Annotated[int, Field(ge=0)]
    expected_coverage_revision: Annotated[int, Field(ge=0, le=MAX_RECEIPTS)]
    historical_stream_receipt_sha256s: Annotated[
        list[SHA], Field(min_length=1, max_length=MAX_RECEIPTS)
    ]
    inactive_plan_sha256: SHA
    source_candidate_acceptance_sha256: SHA
    bundle_independent_acceptance_sha256: SHA
    owner_authorization_sha256: SHA
    current_source_admission_sha256: SHA
    rows: Annotated[list[RequalificationBatchRow], Field(min_length=1, max_length=18)]

    @model_validator(mode="after")
    def exact_scope(self):
        prior = self.historical_stream_receipt_sha256s
        if (
            len(
                {
                    self.inactive_plan_sha256,
                    self.source_candidate_acceptance_sha256,
                    self.bundle_independent_acceptance_sha256,
                    self.owner_authorization_sha256,
                    self.current_source_admission_sha256,
                }
            )
            != 5
            or len(set(prior)) != len(prior)
            or self.expected_coverage_revision > len(prior)
            or len(prior) + len(self.rows) > MAX_RECEIPTS
            or len({(x.target.field_id, x.target.item_id) for x in self.rows})
            != len(self.rows)
            or len({x.historical_review_sha256 for x in self.rows}) != len(self.rows)
            or len({x.historical_coverage_receipt_sha256 for x in self.rows})
            != len(self.rows)
            or len({x.new_review_sha256 for x in self.rows}) != len(self.rows)
            or len({x.target.actor_id for x in self.rows}) != 1
        ):
            raise ValueError("exact unique requalification batch scope required")
        for row in self.rows:
            t = row.target
            if (
                (
                    t.organization_id,
                    t.deal_id,
                    t.catalog_sha256,
                    t.registry_revision,
                    t.analysis_revision,
                )
                != (
                    self.organization_id,
                    self.deal_id,
                    self.catalog_sha256,
                    self.expected_registry_revision,
                    self.expected_analysis_revision,
                )
                or row.old_field_sha256 != row.current_field_sha256
                or row.historical_coverage_receipt_sha256 not in prior
                or row.historical_review_sha256 == row.new_review_sha256
            ):
                raise ValueError("changed or unbound requalification target")
        return self


def _need(ok):
    if not ok:
        raise RegisterConflict("exact requalification batch precondition held")


def stage_requalification_batch(
    session,
    owner,
    manifest,
    *,
    catalog,
    now,
    resolver,
    authorize_batch,
    authorize_review,
    compose_plan_inputs,
):
    """Stage an entire exact approved batch under existing owner anchor lock.

    Trusted server composition: authorize_batch verifies actual independent
    current source and owner approval pinned to the full package, exact
    inactive plan (18 for Positive18), and all rows. compose_plan_inputs
    supplies independently authenticated old/current readbacks and actual
    canonical source/actor/history callbacks, never request data. The
    caller still owns transaction commit and independent post-commit readback.
    A savepoint rolls back the entire stage on any denial or conflict.
    """
    _authorized(owner)
    if (
        type(manifest) is not RequalificationBatchManifest
        or type(catalog) is not Catalog
        or type(resolver) is not PositiveReviewResolver
        or resolver.owner != owner
        or not all(
            callable(f)
            for f in (authorize_batch, authorize_review, compose_plan_inputs)
        )
    ):
        raise PermissionError("trusted exact requalification composition required")
    manifest = RequalificationBatchManifest.model_validate(
        manifest.model_dump(mode="json", by_alias=True)
    )
    now = analysis._clock(now)
    batch_sha = _sha(manifest.model_dump(mode="json", by_alias=True))
    _need(
        owner.organization_id == manifest.organization_id
        and catalog.sha256 == manifest.catalog_sha256
        and all(r.target.actor_id == owner.actor_id for r in manifest.rows)
        and resolver.admitted_receipts
        == tuple(r.new_review_sha256 for r in manifest.rows)
        and session.in_transaction()
        and not session.in_nested_transaction()
        and not (session.new or session.dirty or session.deleted)
    )

    def batch_ok():
        return (
            _sha(manifest.model_dump(mode="json", by_alias=True)) == batch_sha
            and authorize_batch(owner, manifest, batch_sha, now) is True
            and _sha(manifest.model_dump(mode="json", by_alias=True)) == batch_sha
        )

    if not batch_ok():
        raise PermissionError("exact separate batch authorization required")
    _need(not (session.new or session.dirty or session.deleted))
    # Same owner anchor lock as the canonical review/lifecycle/analysis writers.
    analysis._anchor(
        session, owner.organization_id, manifest.deal_id, lock=True, mutable=True
    )
    prior = list(manifest.historical_stream_receipt_sha256s)
    expected = CoverageReceiptExpectation(
        registry_revision=manifest.expected_registry_revision,
        analysis_revision=manifest.expected_analysis_revision,
        coverage_revision=manifest.expected_coverage_revision,
        receipt_count=len(prior),
        ordered_receipt_chain_sha256=ordered_coverage_receipt_digest(
            manifest.deal_id, prior
        ),
    )
    request = CoverageReceiptReadRequest(
        correlation_id="coverage-requal-preflight",
        deal_id=manifest.deal_id,
        expectation=expected,
    )
    actual = get_coverage_receipt_readback(
        session, owner, request, catalog=catalog, now=now
    )
    _need(
        actual["expectation_state"] == "EXACT_MATCH"
        and not actual["archived"]
        and actual["actor_binding"] == "ALL_RECEIPTS_MATCH_CURRENT_OWNER"
    )
    staged = []
    with session.begin_nested():
        current = analysis.get_analysis(
            session, owner, manifest.deal_id, catalog=catalog
        )
        old_stream, old_revision, old_tail, _ = _stream(
            session, owner.organization_id, manifest.deal_id
        )
        _need(
            [r.receipt_sha256 for r in old_stream] == prior
            and old_revision == manifest.expected_coverage_revision
            and old_tail == prior[-1]
        )
        old_by_pin = {r.receipt_sha256: r for r in old_stream}
        prevalidated = []
        for i, row in enumerate(manifest.rows):
            record = resolver._read(row.new_review_sha256)
            _need(
                record.target == row.target
                and record.source_revision == manifest.source_revision
                and record.field_review_plan_sha256 == row.field_plan_sha256
                and record.owner_authorization_sha256
                == manifest.owner_authorization_sha256
                and record.independent_acceptance_sha256
                == manifest.bundle_independent_acceptance_sha256
                and record.source_admission_sha256
                == manifest.current_source_admission_sha256
            )
            raw = _json_bytes(record.model_dump(mode="json", by_alias=True)) + b"\n"
            args = compose_plan_inputs(session, owner, manifest, row, now)
            _need(
                type(args) is dict
                and args.get("owner") == owner
                and args.get("catalog") is catalog
                and args.get("now") == now
                and args.get("receipt_sha256") == row.historical_review_sha256
                and args.get("historical_coverage_receipt_sha256")
                == row.historical_coverage_receipt_sha256
                and args.get("current_snapshot") == current
            )
            historical_record = _record(
                args["receipt_raw"], row.historical_review_sha256
            )
            historical_row = old_by_pin[row.historical_coverage_receipt_sha256]
            historical_command = CoverageCommand.model_validate(historical_row.request)
            _need(
                historical_row.change_kind == "REVIEW"
                and historical_record.source_revision == manifest.source_revision
                and historical_record.source_admission_sha256
                != manifest.current_source_admission_sha256
                and historical_row.actor_id == owner.actor_id
                and historical_command.target == historical_record.target
                and historical_command.review_receipt_sha256
                == row.historical_review_sha256
                and (
                    historical_record.target.field_id,
                    historical_record.target.item_id,
                )
                == (row.target.field_id, row.target.item_id)
            )
            checked = check_requalified_receipt(
                new_receipt_raw=raw,
                new_receipt_sha256=row.new_review_sha256,
                verify_new_admission=lambda who, record, sha, plan, when: (
                    record.field_review_plan_sha256 == plan
                    and resolver.verify_admission(who, record, sha, when) is True
                ),
                plan_inputs=args,
            )
            _need(
                checked["target"] == row.target.model_dump(mode="json")
                and checked["requalification_plan_sha256"] == row.field_plan_sha256
                and checked["new_receipt_admission_verified"] is True
            )
            field = next(
                f
                for f in current["fields"]
                if (f["field_id"], f["item_id"])
                == (row.target.field_id, row.target.item_id)
            )
            fresh, fact = _field_target(owner, current, field)
            _need(fresh == row.target and _sha(field) == row.current_field_sha256)
            projection = _projection(
                owner=owner,
                catalog=catalog,
                target=fresh,
                fact=fact,
                receipt_sha=row.new_review_sha256,
                now=now,
                resolve_review=resolver.resolve_review,
                verify_receipt=resolver.verify_receipt,
                qualify_refs=resolver.qualify_refs,
                source_current=resolver.source_current,
            )
            command = CoverageCommand(
                target=fresh,
                expected_coverage_revision=manifest.expected_coverage_revision + i,
                idempotency_key="coverage-requal:"
                + _sha([batch_sha, row.new_review_sha256]),
                review_receipt_sha256=row.new_review_sha256,
            )
            command_sha = _sha(command.model_dump(mode="json"))
            _need(
                authorize_review(owner, command) is True
                and _sha(command.model_dump(mode="json")) == command_sha
            )
            prevalidated.append((command, projection, record, command_sha))
        _need(
            batch_ok()
            and not (session.new or session.dirty or session.deleted)
            and get_coverage_receipt_readback(
                session, owner, request, catalog=catalog, now=now
            )
            == actual
        )
        for command, expected_projection, record, command_sha in prevalidated:

            def authorize(
                who, cmd, command=command, record=record, command_sha=command_sha
            ):
                return (
                    who == owner
                    and cmd == command
                    and _sha(cmd.model_dump(mode="json")) == command_sha
                    and batch_ok()
                    and authorize_review(who, cmd) is True
                    and resolver.verify_admission(
                        who, record, cmd.review_receipt_sha256, now
                    )
                    is True
                    and _sha(cmd.model_dump(mode="json")) == command_sha
                )

            result = apply_coverage_review(
                session,
                owner,
                command,
                catalog=catalog,
                now=now,
                authorize_review=authorize,
                resolve_review=resolver.resolve_review,
                verify_receipt=resolver.verify_receipt,
                qualify_refs=resolver.qualify_refs,
                source_current=resolver.source_current,
            )
            rec = result["receipt"]
            _need(
                not result["replayed"]
                and rec["change_kind"] == "REVIEW"
                and rec["projection"] == expected_projection
                and result["current_coverage_revision"]
                == command.expected_coverage_revision + 1
            )
            staged.append(rec["receipt_sha256"])
        receipts, revision, tail, _ = _stream(
            session, owner.organization_id, manifest.deal_id
        )
        _need(
            [r.receipt_sha256 for r in receipts] == prior + staged
            and tail == staged[-1]
            and revision == manifest.expected_coverage_revision + len(staged)
            and batch_ok()
            and analysis.get_analysis(session, owner, manifest.deal_id, catalog=catalog)
            == current
        )
    return {
        "schema": "ta.owner-coverage-requalification-staged/1",
        "state": "STAGED_AWAIT_OUTER_COMMIT_AND_READBACK",
        "batch_sha256": batch_sha,
        "coverage_revision": revision,
        "receipt_count": len(receipts),
        "new_receipt_sha256s": staged,
        "ordered_receipt_chain_sha256": ordered_coverage_receipt_digest(
            manifest.deal_id, prior + staged
        ),
        "registry_revision": manifest.expected_registry_revision,
        "analysis_revision": manifest.expected_analysis_revision,
        "no_fact_or_lifecycle_write": True,
        "committed": False,
    }
