"""Complete-cohort coverage conjunction over actual owner analysis snapshots.

Source-only query port, not mounted. Coverage is separate from value state.
"""

import hashlib
import json
from collections import defaultdict
from typing import Annotated, Literal

from pydantic import Field
from sqlalchemy import select

from . import analysis_service as analysis
from .analysis_catalog import Catalog
from .analysis_coverage import Coverage, CoverageState
from .analysis_schemas import FIELD_ID, FilterPredicate, FilterQuery
from .coverage_models import OwnerCoverageReceipt
from .coverage_service import (
    _address,
    _field_target,
    _need,
    _read_current_review,
    _validate_stream,
    get_analysis_with_coverage,
)
from .schemas import StrictModel
from .service import RegisterConflict, _authorized

MAX_QUERY_RECEIPTS = 100_000


class CoveragePredicate(StrictModel):
    field_id: FIELD_ID
    operator: Literal["COVERAGE"]
    value: CoverageState
    include_inferred: Literal[False] = False
    unit: None = None


class CoverageFilterQuery(FilterQuery):
    criteria: Annotated[
        list[FilterPredicate | CoveragePredicate], Field(max_length=32)
    ] = Field(default_factory=list)


def _match(spec, predicate, expected, value, unit_value):
    if type(predicate) is CoveragePredicate:
        # A missing optional sibling in an observed repeat group is an edit
        # placeholder, not an actual reviewed address. Catalogue scalars have
        # explicit stubs; repeated coverage requires an actual stored field.
        if spec.group is not None and (
            value.get("field_id") != spec.field_id or value.get("item_id") is None
        ):
            return False
        return value.get("coverage", {}).get("state", "UNRECORDED") == predicate.value
    return analysis._effective_match(spec, predicate, expected, value, unit_value)


def _streams(session, org, ids):
    grouped = defaultdict(list)
    if ids:
        rows = session.scalars(
            select(OwnerCoverageReceipt)
            .where(
                OwnerCoverageReceipt.organization_id == org,
                OwnerCoverageReceipt.deal_id.in_(ids),
            )
            .order_by(OwnerCoverageReceipt.deal_id, OwnerCoverageReceipt.sequence)
            .limit(MAX_QUERY_RECEIPTS + 1)
            .execution_options(populate_existing=True)
        ).all()
        if len(rows) > MAX_QUERY_RECEIPTS:
            raise RegisterConflict("coverage query requires narrower owner cohort")
        for row in rows:
            grouped[row.deal_id].append(row)
    return {deal: _validate_stream(grouped[deal], org, deal) for deal in ids}


def _pins(snapshots):
    return {
        s["deal_id"]: (s["analysis_revision"], s["registry_revision"])
        for s in snapshots
    }


def _tails(session, org, ids):
    # One bounded aggregate check after qualification, not N per-deal reads.
    from sqlalchemy import and_, func

    if not ids:
        return {}
    latest = (
        select(
            OwnerCoverageReceipt.deal_id,
            func.max(OwnerCoverageReceipt.sequence).label("seq"),
        )
        .where(
            OwnerCoverageReceipt.organization_id == org,
            OwnerCoverageReceipt.deal_id.in_(ids),
        )
        .group_by(OwnerCoverageReceipt.deal_id)
        .subquery()
    )
    rows = session.execute(
        select(OwnerCoverageReceipt.deal_id, OwnerCoverageReceipt.receipt_sha256)
        .join(
            latest,
            and_(
                latest.c.deal_id == OwnerCoverageReceipt.deal_id,
                latest.c.seq == OwnerCoverageReceipt.sequence,
            ),
        )
        .where(OwnerCoverageReceipt.organization_id == org)
    ).all()
    result = dict(rows)
    _need(len(result) == len(rows))
    return {deal: result.get(deal) for deal in ids}


def coverage_view_sha256(snapshot):
    """Bind full materialized field addresses and effective review projection."""
    fields = [
        {
            k: field[k]
            for k in ("field_id", "item_id", "effective", "coverage", "provenance")
        }
        for field in snapshot["fields"]
    ]
    fields.sort(key=lambda f: (f["field_id"], f["item_id"] or ""))
    if len({(f["field_id"], f["item_id"]) for f in fields}) != len(fields):
        raise RegisterConflict("duplicate coverage address; refresh")
    payload = {
        k: snapshot[k]
        for k in (
            "deal_id",
            "registry_revision",
            "analysis_revision",
            "coverage_revision",
            "catalog_sha256",
        )
    }
    payload["fields"] = fields
    return hashlib.sha256(
        json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def search_analysis_with_coverage(
    session,
    owner,
    query,
    *,
    catalog,
    now,
    resolve_review,
    verify_receipt,
    qualify_refs,
    source_current,
):
    _authorized(owner)
    if type(query) is not CoverageFilterQuery or type(catalog) is not Catalog:
        raise TypeError("typed coverage filter query required")
    if not all(
        callable(f)
        for f in (resolve_review, verify_receipt, qualify_refs, source_current)
    ):
        raise PermissionError("trusted coverage reader required")
    now = analysis._clock(now)
    prepared = []
    wanted = set()
    coverage_fields = set()
    for predicate in query.criteria:
        spec = catalog.fields.get(predicate.field_id)
        if spec is None:
            raise ValueError("unknown catalog field")
        if type(predicate) is CoveragePredicate:
            prepared.append((spec, predicate, ()))
            coverage_fields.add(spec.field_id)
        else:
            prepared.append(
                (spec, predicate, analysis._query_values(spec, predicate, catalog))
            )
        wanted.add(spec.field_id)
        relative = analysis._related_unit(spec)
        if relative:
            wanted.add(relative)
        if spec.group:
            wanted.update(
                f.field_id for f in catalog.fields.values() if f.group == spec.group
            )
    sort = analysis._sort_policy(query, catalog)
    if sort:
        wanted.add(sort.field_id)
        relative = analysis._related_unit(sort)
        if relative:
            wanted.add(relative)
    org = owner.organization_id
    snapshots = analysis._search_snapshots(session, org, query, catalog, wanted)
    pins = _pins(snapshots)
    streams = _streams(session, org, list(pins))
    current_proofs = []
    for snapshot in snapshots:
        _, rev, _, latest = streams[snapshot["deal_id"]]
        snapshot["coverage_revision"] = rev
        snapshot["catalog_sha256"] = catalog.sha256
        # The optimized old read omits missing scalar rows. Actual scalar
        # addresses exist by catalogue; absent repeated occurrences do not.
        found = {(f["field_id"], f["item_id"]) for f in snapshot["fields"]}
        for fid in coverage_fields:
            spec = catalog.fields[fid]
            if spec.group is None and (fid, None) not in found:
                snapshot["fields"].append(analysis._field_view(spec))
        for f in snapshot["fields"]:
            if f["field_id"] not in coverage_fields:
                continue
            target, fact = _field_target(owner, snapshot, f)
            reviewed = _read_current_review(
                latest.get(_address(target)),
                owner=owner,
                fresh=target,
                fact=fact,
                catalog=catalog,
                now=now,
                resolve_review=resolve_review,
                verify_receipt=verify_receipt,
                qualify_refs=qualify_refs,
                source_current=source_current,
            )
            if reviewed is None:
                f["coverage"] = Coverage().model_dump(mode="json")
            else:
                projection, binding = reviewed
                f["coverage"] = projection["coverage"]
                if binding is not None:
                    current_proofs.append(binding)
    _need(
        all(
            source_current(owner, target, src, now) is True
            for target, src in current_proofs
        )
    )
    _need(
        _pins(analysis._search_snapshots(session, org, query, catalog, set())) == pins
    )
    _need(_tails(session, org, list(pins)) == {d: t[2] for d, t in streams.items()})
    matches = [
        s for s in snapshots if analysis._matches(s, prepared, catalog, matcher=_match)
    ]
    result = analysis._search_page(matches, query, catalog, sort, include_coverage=True)
    # Only the bounded returned page needs full materialization. Revalidate the
    # exact mixed predicate after source/receipt qualification, not just row CAS.
    for row in result["rows"]:
        snapshot = get_analysis_with_coverage(
            session,
            owner,
            row["deal_id"],
            catalog=catalog,
            now=now,
            resolve_review=resolve_review,
            verify_receipt=verify_receipt,
            qualify_refs=qualify_refs,
            source_current=source_current,
        )
        if any(snapshot[k] != v for k, v in row.items()) or not analysis._matches(
            snapshot, prepared, catalog, matcher=_match
        ):
            raise RegisterConflict("coverage view changed; refresh")
        row["coverage_view_sha256"] = coverage_view_sha256(snapshot)
    return result
