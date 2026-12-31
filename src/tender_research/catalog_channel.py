"""Inactive, typed TA catalog channel for a separately admitted AMC transport.

No global router, credentials, owner mapping, or production registration.
An approved server composition must supply current independent owner binding
and source scope resolvers. The ordinary owner registry is not a catalog ACL.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Protocol
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.orm import Session

from src.modules.saas_foundation.service import TenantPrincipal
from src.tender_research.admitted_catalog_service import (
    AdmittedCatalogScope,
    CatalogScopeResolver,
    query_admitted_catalog,
)
from src.tender_research.catalog_query import MAX_SCOPE, CatalogQuery


@dataclass(frozen=True)
class CatalogOwnerBinding:
    organization_id: str
    actor_id: str
    owner_identity_sha256: str
    label: str


class CatalogOwnerResolver(Protocol):
    def resolve_owner(
        self, session: Session, principal: TenantPrincipal
    ) -> CatalogOwnerBinding | None:
        """Server-controlled current mapping; deny absent/revoked/ambiguous."""
        ...


class CatalogReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: str
    query: dict


def _owner_valid(owner: object) -> bool:
    return (
        type(owner) is CatalogOwnerBinding
        and owner.organization_id in ("arvectum", "sionika")
        and type(owner.actor_id) is str
        and 0 < len(owner.actor_id) <= 128
        and owner.actor_id.isprintable()
        and type(owner.label) is str
        and 0 < len(owner.label) <= 128
        and owner.label.isprintable()
        and type(owner.owner_identity_sha256) is str
        and re.fullmatch(r"[0-9a-f]{64}", owner.owner_identity_sha256) is not None
    )


def _principal_sha(principal: TenantPrincipal) -> str:
    # Continuity identity only, neither credential nor signature.
    raw = json.dumps(asdict(principal), sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


class _RecordingResolver:
    """Per-call adapter, never reused across requests or trusted as authority."""

    def __init__(
        self, scope: CatalogScopeResolver, owner: CatalogOwnerResolver
    ) -> None:
        self.scope = scope
        self.owner = owner
        self.binding = None
        self.calls = 0

    def resolve(
        self, session: Session, principal: TenantPrincipal
    ) -> AdmittedCatalogScope | None:
        self.calls += 1
        owner = self.owner.resolve_owner(session, principal)
        if not _owner_valid(owner):
            return None
        scope = self.scope.resolve(session, principal)
        if not isinstance(scope, AdmittedCatalogScope) or scope.principal != principal:
            return None
        ids = scope.admitted_tender_ids
        if (
            type(ids) is not tuple
            or len(ids) > MAX_SCOPE
            or any(type(v) is not str or str(UUID(v)) != v for v in ids)
            or tuple(sorted(set(ids))) != ids
        ):
            return None
        binding = {
            "schema": "amc.catalog-channel-binding/1",
            "owner": asdict(owner),
            "principal_sha256": _principal_sha(principal),
            "admission_sha256": scope.source_grant_envelope_sha256,
            "admitted_ids": list(ids),
        }
        if self.binding is None:
            self.binding = binding
        elif binding != self.binding:
            return None
        return scope


def read_catalog_channel(
    session: Session,
    bearer_token: str | None,
    request: CatalogReadRequest,
    scope_resolver: CatalogScopeResolver | None,
    owner_resolver: CatalogOwnerResolver | None,
) -> dict:
    """Read one validated query through existing tenant/source auth twice."""
    if not isinstance(request, CatalogReadRequest) or not re.fullmatch(
        r"[0-9a-f]{32}", request.request_id
    ):
        raise HTTPException(422, "Invalid catalog request identity")
    try:
        encoded = json.dumps(request.query, allow_nan=False, separators=(",", ":"))
        if len(encoded.encode()) > 65536 or set(request.query) != set(
            CatalogQuery.model_fields
        ):
            raise ValueError("invalid query shape")
        query = CatalogQuery.model_validate(request.query)
    except (TypeError, ValueError, ValidationError):
        raise HTTPException(422, "Invalid catalog query") from None
    if scope_resolver is None or owner_resolver is None:
        raise HTTPException(503, "Catalog channel unavailable")
    recorded = _RecordingResolver(scope_resolver, owner_resolver)
    page = query_admitted_catalog(session, bearer_token, query, recorded)
    if recorded.calls != 2 or recorded.binding is None:
        raise HTTPException(503, "Catalog channel unavailable")
    return {
        "channel": recorded.binding,
        "request_id": request.request_id,
        "query": json.loads(encoded),
        "page": page.model_dump(mode="json"),
    }


def build_catalog_channel_router(
    *,
    session_dependency: Callable,
    enabled: Callable[[], bool],
    scope_resolver: CatalogScopeResolver | None = None,
    owner_resolver: CatalogOwnerResolver | None = None,
) -> APIRouter:
    """Explicit opt-in composition only. Never included by default."""
    router = APIRouter()

    @router.post("/catalog/admitted-read")
    def read(
        request: CatalogReadRequest,
        response: Response,
        session: Session = Depends(session_dependency),  # noqa: B008 - factory-local dependency
        authorization: str | None = Header(default=None),
    ) -> dict:
        if enabled() is not True:
            raise HTTPException(404, "Catalog channel disabled")
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(401, "Tenant Bearer authorization required")
        result = read_catalog_channel(
            session, token, request, scope_resolver, owner_resolver
        )
        response.headers["Cache-Control"] = "no-store"
        return result

    return router
