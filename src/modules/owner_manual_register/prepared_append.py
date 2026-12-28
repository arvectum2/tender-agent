"""Immutable prepared append references; no caller path or alternate write path."""

import os
import re
import stat
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, field_validator, model_validator

from . import chat_service as chat
from . import service as register
from .analysis_prefill_batch import command_payloads
from .analysis_schemas import FIELD_ID, ITEM_ID, AnalysisCommand, utc_text
from .append_schemas import AppendAnalysisRequest, PreparedBatchID
from .chat_interpretation import prepare_interpretation
from .chat_ipc import _private_dir
from .chat_schemas import DealID, Digest, StructuredInterpretation
from .schemas import Key, Revision, StrictModel

MAX_PREPARED_BYTES = 512_000
MAX_TTL = timedelta(hours=24)


def _time(value):
    return datetime.fromisoformat(utc_text(value))


class PreparedTarget(StrictModel):
    field_id: FIELD_ID
    item_id: ITEM_ID | None


class PreparedAppendManifest(StrictModel):
    """Safe hash-committed targets for independent gateway result verification."""

    schema_version: Literal["ta.owner-prepared-append-manifest/1"] = Field(
        alias="schema"
    )
    batch_id: PreparedBatchID
    deal_id: DealID
    expected_revision: Revision
    expected_registry_revision: Annotated[int, Field(ge=1)]
    payload_sha256: Digest
    scope_sha256: Digest
    targets: Annotated[list[PreparedTarget], Field(min_length=1, max_length=500)]

    @model_validator(mode="after")
    def unique_targets(self):
        if len({(t.field_id, t.item_id) for t in self.targets}) != len(self.targets):
            raise ValueError("unique prepared targets required")
        return self


class PreparedAppendScope(StrictModel):
    organization_id: Literal["arvectum"]
    actor_id: Annotated[str, Field(min_length=1, max_length=128)]
    idempotency_key: Key
    catalog_sha256: Digest
    policy_sha256: Digest
    registered_at_utc: str
    expires_at_utc: str

    @field_validator("registered_at_utc", "expires_at_utc")
    @classmethod
    def utc_clock(cls, value):
        return utc_text(value)

    @model_validator(mode="after")
    def bounded_ttl(self):
        ttl = _time(self.expires_at_utc) - _time(self.registered_at_utc)
        if not timedelta(0) < ttl <= MAX_TTL:
            raise ValueError("bounded prepared evidence lifetime required")
        return self


class PreparedAppendBatch(StrictModel):
    manifest: PreparedAppendManifest
    scope: PreparedAppendScope
    interpretation: StructuredInterpretation

    @model_validator(mode="after")
    def exact_contents(self):
        if (
            chat._sha(self.scope.model_dump(mode="json")) != self.manifest.scope_sha256
            or chat._sha(self.interpretation.model_dump(mode="json"))
            != self.manifest.payload_sha256
        ):
            raise ValueError("prepared evidence commitment mismatch")
        return self


def _canonical(batch):
    return chat._json_bytes(batch.model_dump(mode="json", by_alias=True)) + b"\n"


def _identity(s):
    return (
        s.st_dev,
        s.st_ino,
        s.st_mode,
        s.st_uid,
        s.st_nlink,
        s.st_size,
        s.st_mtime_ns,
        s.st_ctime_ns,
    )


def targets_of(prepared):
    return [
        {"field_id": row["field_id"], "item_id": row["item_id"]}
        for row in prepared["extraction_candidates"]
    ]


def verify_manifest(request, raw):
    """Validate immutable safe manifest on first execution AND historical replay."""
    try:
        manifest = PreparedAppendManifest.model_validate(raw)
        if (
            manifest.batch_id != request.prepared_batch_id
            or manifest.deal_id != request.deal_id
            or manifest.expected_revision != request.expected_revision
            or manifest.expected_registry_revision != request.expected_registry_revision
            or chat._sha(manifest.model_dump(mode="json", by_alias=True))
            != request.prepared_batch_sha256
        ):
            raise ValueError("prepared manifest request binding")
    except (ValueError, TypeError) as exc:
        raise register.RegisterConflict("prepared manifest not confirmed") from exc
    return manifest.model_dump(mode="json", by_alias=True)


@dataclass(frozen=True, slots=True)
class PreparedAppendCustody:
    """Deployment-injected private root. No filesystem location is tool input."""

    root: Path

    def _path(self, batch_id):
        if type(batch_id) is not str or not re.fullmatch(
            r"prepared:[0-9a-f]{32}", batch_id
        ):
            raise PermissionError("opaque prepared reference required")
        root = _private_dir(Path(self.root))
        return root / (batch_id.removeprefix("prepared:") + ".json")

    def register(self, *, service, owner, request, now, expires_at):
        """Trusted registrar; actual source packet admission is separate.

        Registers qualified immutable bytes only. The consumer requalifies
        the source and checks canonical owner identity, revision and history.
        """
        from .append_policy import OwnerAppendService

        register._authorized(owner)
        if (
            type(service) is not OwnerAppendService
            or service.prepared_batches != self
            or owner.organization_id != service.authority.organization_id
            or owner.actor_id != service.authority.actor_id
            or type(request) is not AppendAnalysisRequest
            or request.interpretation is None
            or request.prepared_batch_id is not None
            or type(now) is not datetime
            or now.utcoffset() is None
            or type(expires_at) is not datetime
            or expires_at.utcoffset() is None
        ):
            raise PermissionError("trusted owner prepared registrar required")
        batch_id = "prepared:" + uuid4().hex
        scope = PreparedAppendScope(
            organization_id=owner.organization_id,
            actor_id=owner.actor_id,
            idempotency_key=request.idempotency_key,
            catalog_sha256=service.base.catalog.sha256,
            policy_sha256=service.authority.policy_sha256,
            registered_at_utc=now.astimezone(UTC).isoformat().replace("+00:00", "Z"),
            expires_at_utc=expires_at.astimezone(UTC)
            .isoformat()
            .replace("+00:00", "Z"),
        )
        prepared, _ = prepare_interpretation(
            interpretation=request.interpretation,
            catalog=service.base.catalog,
            source_documents=service.base.source_documents,
            organization_id=owner.organization_id,
            deal_id=request.deal_id,
            actor_id=owner.actor_id,
            now=now,
        )
        commands = command_payloads(
            prepared,
            catalog_raw=service.base.catalog_raw,
            organization_id=owner.organization_id,
            deal_id=request.deal_id,
            batch_id=batch_id,
            expected_revision=request.expected_revision,
        )
        for command in commands:
            AnalysisCommand.model_validate(command)
        manifest = PreparedAppendManifest.model_validate(
            {
                "schema": "ta.owner-prepared-append-manifest/1",
                "batch_id": batch_id,
                "deal_id": request.deal_id,
                "expected_revision": request.expected_revision,
                "expected_registry_revision": request.expected_registry_revision,
                "payload_sha256": chat._sha(
                    request.interpretation.model_dump(mode="json")
                ),
                "scope_sha256": chat._sha(scope.model_dump(mode="json")),
                "targets": targets_of(prepared),
            }
        )
        batch = PreparedAppendBatch(
            manifest=manifest, scope=scope, interpretation=request.interpretation
        )
        raw = _canonical(batch)
        if not 0 < len(raw) <= MAX_PREPARED_BYTES:
            raise ValueError("bounded prepared evidence packet required")
        path = self._path(batch_id)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
        return {
            "prepared_batch_id": batch_id,
            "prepared_batch_sha256": chat._sha(
                manifest.model_dump(mode="json", by_alias=True)
            ),
            "expires_at_utc": scope.expires_at_utc,
        }

    def resolve(self, *, owner, request, catalog, policy_sha256, now):
        register._authorized(owner)
        if (
            request.interpretation is not None
            or request.prepared_batch_id is None
            or request.prepared_batch_sha256 is None
        ):
            raise PermissionError("exact prepared reference required")
        path = self._path(request.prepared_batch_id)
        try:
            s = path.lstat()
            if (
                path.resolve(strict=True) != path
                or not stat.S_ISREG(s.st_mode)
                or stat.S_IMODE(s.st_mode) != 0o600
                or s.st_uid != os.getuid()
                or s.st_nlink != 1
                or not 0 < s.st_size <= MAX_PREPARED_BYTES
            ):
                raise PermissionError("prepared packet custody denied")
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as f:
                before = os.fstat(f.fileno())
                raw = f.read(MAX_PREPARED_BYTES + 1)
                after = os.fstat(f.fileno())
            if (
                not _identity(s)
                == _identity(before)
                == _identity(after)
                == _identity(path.lstat())
                or len(raw) != s.st_size
            ):
                raise PermissionError("prepared packet integrity denied")
            batch = PreparedAppendBatch.model_validate_json(raw)
            if (
                _canonical(batch) != raw
                or chat._sha(batch.manifest.model_dump(mode="json", by_alias=True))
                != request.prepared_batch_sha256
                or (
                    batch.manifest.batch_id,
                    batch.manifest.deal_id,
                    batch.manifest.expected_revision,
                    batch.manifest.expected_registry_revision,
                )
                != (
                    request.prepared_batch_id,
                    request.deal_id,
                    request.expected_revision,
                    request.expected_registry_revision,
                )
                or (
                    batch.scope.organization_id,
                    batch.scope.actor_id,
                    batch.scope.idempotency_key,
                )
                != (owner.organization_id, owner.actor_id, request.idempotency_key)
                or batch.scope.catalog_sha256 != catalog.sha256
                or batch.scope.policy_sha256 != policy_sha256
                or now.utcoffset() is None
                or not _time(batch.scope.registered_at_utc)
                <= now
                < _time(batch.scope.expires_at_utc)
            ):
                raise PermissionError("prepared packet scope or lifetime denied")
        except (OSError, ValueError, TypeError) as exc:
            if isinstance(exc, PermissionError):
                raise
            raise PermissionError("prepared packet unavailable") from exc
        return batch.interpretation, batch.manifest.model_dump(
            mode="json", by_alias=True
        )
