"""Read-only catalog composition boundary; no production scope resolver yet.

The role/token gate is existing SaaS auth. A separate authoritative resolver
must establish public/tenant source admission and exact current row UUIDs.
This module neither grants those rights nor registers an HTTP endpoint.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from src.modules.saas_foundation.service import (
    ROLES,
    TenantPrincipal,
    legal_required,
    recheck_tenant_principal,
    require_tenant,
    role_required,
)
from src.tender_research.catalog_query import (
    CatalogPage,
    CatalogQuery,
    CatalogRow,
    build_catalog_page,
)
from src.tender_research.repository import TenderRepository


@dataclass(frozen=True)
class AdmittedCatalogScope:
    """Only a trusted resolver may produce this; never deserialize client data.

    The digest identifies the resolver's exact admitted source/grant envelope.
    It is a continuity pin, not a signature or substitute for authority.
    """

    principal: TenantPrincipal
    admitted_tender_ids: tuple[str, ...]
    source_grant_envelope_sha256: str
    # Optional exact finite projection for separately reviewed singleton scopes.
    projection_witness: tuple[CatalogRow, ...] | None = None


class CatalogScopeResolver(Protocol):
    def resolve(
        self, session: Session, principal: TenantPrincipal
    ) -> AdmittedCatalogScope | None:
        """Read current source/grant admission in the same authority contour.

        Resolve public/entitled restricted source identity and exact canonical
        row binding; deny ambiguity, missing/revoked grants and foreign scope.
        None means denied; legitimate admitted empty scope is an explicit
        scope object. No client-supplied UUIDs, profile fallback or writes.
        Re-evaluate on every call, no stale cache.
        """
        ...


def _clean(session: Session) -> None:
    if session.new or session.dirty or session.deleted:
        raise HTTPException(409, "Catalog read requires a clean session")


def _resolve(
    session: Session, principal: TenantPrincipal, resolver: CatalogScopeResolver
) -> AdmittedCatalogScope:
    try:
        scope = resolver.resolve(session, principal)
    except Exception:  # noqa: BLE001 - untrusted resolver diagnostic must not leak
        # Do not expose raw source errors or identifiers from a resolver.
        raise HTTPException(503, "Catalog source scope unavailable") from None
    _clean(session)
    if scope is None:
        raise HTTPException(403, "Catalog source scope denied")
    if (
        not isinstance(scope, AdmittedCatalogScope)
        or scope.principal != principal
        or not isinstance(scope.admitted_tender_ids, tuple)
        or not isinstance(scope.source_grant_envelope_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", scope.source_grant_envelope_sha256)
    ):
        raise HTTPException(403, "Catalog source scope invalid")
    return scope


def query_admitted_catalog(
    session: Session,
    bearer_token: str | None,
    query: CatalogQuery,
    resolver: CatalogScopeResolver | None = None,
) -> CatalogPage:
    """Use server-authenticated identity and current admitted source UUIDs.

    This is an internal source service, not an admitted route. The resolver
    is dependency-injected by the server, never selected by the requester.
    No resolver is wired in production until source→UUID admission is proved.
    Authenticate, resolve, read, recheck current identity and source scope;
    denial/drift yields no rows, facets or counts.
    """
    _clean(session)
    if not isinstance(query, CatalogQuery):
        raise TypeError("typed catalog query required")
    query = CatalogQuery.model_validate(query)
    with session.no_autoflush:
        principal = require_tenant(session, bearer_token)
        role_required(principal, *ROLES)
        legal_required(session, principal)
        if resolver is None:
            raise HTTPException(503, "Catalog source scope unavailable")
        before = _resolve(session, principal, resolver)
        try:
            page = TenderRepository(session).search_admitted_tenders(
                before.admitted_tender_ids, query
            )
        except ValueError:
            raise HTTPException(403, "Catalog source scope invalid") from None
        except SQLAlchemyError:
            raise HTTPException(503, "Catalog projection unavailable") from None
        if before.projection_witness is not None:
            # Reuse producer filtering to prevent an intermediate inconsistent
            # row/read from returning unreviewed metadata or counts.
            witness = before.projection_witness
            if (
                not isinstance(witness, tuple)
                or not all(isinstance(row, CatalogRow) for row in witness)
                or tuple(row.id for row in witness) != before.admitted_tender_ids
                or build_catalog_page(list(witness), before.admitted_tender_ids, query)
                != page
            ):
                raise HTTPException(
                    409, "Catalog projection changed; repeat after authorization"
                )
        _clean(session)
        recheck_tenant_principal(session, principal)
        legal_required(session, principal)
        after = _resolve(session, principal, resolver)
        if after != before:
            raise HTTPException(
                409, "Catalog source scope changed; repeat after authorization"
            )
        return page
