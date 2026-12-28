"""Bounded caller-facing validation hints; never serialize exception input or text."""

from pydantic import ValidationError

_CODES = {
    "UNKNOWN_CATALOG_FIELD",
    "FIELD_VALUE_TYPE",
    "REPEATED_FIELD_NEEDS_OCCURRENCE",
    "SCALAR_HAS_OCCURRENCE",
    "DUPLICATE_FIELD_OCCURRENCE",
    "DUPLICATE_SOURCE_LINES",
    "QUALIFIED_EVIDENCE_SHAPE",
    "ASSERTION_SHAPE",
}
_KINDS = {
    "TEXT",
    "ID",
    "URI",
    "BOOLEAN",
    "INTEGER",
    "DECIMAL",
    "MONEY",
    "DATE",
    "DATETIME",
    "ENUM",
}
_PATH_NAMES = {
    "correlation_id",
    "deal_id",
    "expected_revision",
    "expected_registry_revision",
    "idempotency_key",
    "interpretation",
    "prepared_batch_id",
    "prepared_batch_sha256",
    "law",
    "procedure_id",
    "source_revision",
    "evidence_table",
    "candidates",
    "field_id",
    "fact",
    "state",
    "value",
    "evidence",
    "evidence_ids",
    "note",
    "occurrence_ref",
    "occurrence_evidence_id",
    "occurrence_index",
    "document_id",
    "locator",
    "text_sha256",
}
_ERROR_TYPES = {
    "missing",
    "extra_forbidden",
    "literal_error",
    "string_type",
    "int_type",
    "bool_type",
    "list_type",
    "dict_type",
    "too_long",
    "too_short",
    "string_pattern_mismatch",
    "string_too_long",
    "string_too_short",
    "greater_than_equal",
    "less_than_equal",
    "value_error",
    "json_invalid",
    "model_type",
    "model_attributes_type",
    "none_required",
}


class InterpretationValidationError(ValueError):
    """An internal validation failure with explicitly safe catalogue metadata."""

    def __init__(self, code, candidate_index, *, spec=None):
        super().__init__("interpretation validation failed")
        self.code = code if code in _CODES else "VALIDATION_FAILED"
        self.candidate_index = candidate_index
        self.field_id = spec.field_id if spec is not None else None
        self.expected_kind = str(spec.kind) if spec is not None else None


def safe_analysis_diagnostic(exc, *, stage, catalog):
    """One bounded hint, only after authenticated ingress; no raw error values."""
    if isinstance(exc, InterpretationValidationError):
        result = {"stage": "INTERPRETATION_VALIDATION", "code": exc.code}
        if type(exc.candidate_index) is int and 0 <= exc.candidate_index < 500:
            result["candidate_index"] = exc.candidate_index
        if exc.field_id in catalog.fields:
            result["field_id"] = exc.field_id
        if exc.expected_kind in _KINDS:
            result["expected_kind"] = exc.expected_kind
        return result
    result = {
        "stage": stage
        if stage in {"REQUEST_SCHEMA", "ANALYSIS_VALIDATION"}
        else "ANALYSIS_VALIDATION",
        "code": "INVALID_REQUEST",
    }
    if stage == "REQUEST_SCHEMA" and isinstance(exc, ValidationError):
        errors = exc.errors(
            include_input=False, include_context=False, include_url=False
        )
        if errors:
            first = errors[0]
            error_type = first.get("type")
            result["error_type"] = (
                error_type if error_type in _ERROR_TYPES else "validation_error"
            )
            path = []
            for part in first.get("loc", ())[:12]:
                if (type(part) is int and 0 <= part < 512) or (
                    type(part) is str
                    and part in _PATH_NAMES
                    and path != ["interpretation", "evidence_table"]
                ):
                    path.append(part)
                else:
                    # Dynamic evidence aliases, forbidden keys and other
                    # caller-supplied labels must never be reflected.
                    path.append("<key>")
            result["schema_path"] = path
            if (
                len(path) >= 3
                and path[0] == "interpretation"
                and path[1] == "candidates"
                and type(path[2]) is int
                and path[2] < 500
            ):
                result["candidate_index"] = path[2]
    return result
