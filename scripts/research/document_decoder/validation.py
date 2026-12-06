"""Draft v1 host trust-boundary validator. No subprocess or I/O to documents."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path

from jsonschema import Draft202012Validator, ValidationError

CONTRACT = Path(__file__).resolve().parent
SCHEMA_PINS = {
    "request.schema.json": "00b153a3ee455f6fa8692fe0535cdbdf995f1b2f2af941b8b2474047ebadb22b",
    "result.schema.json": "f971af81eb6e12d46e0ca1d215ef218c2002fae2e21ac8eebc0bcb9861325a63",
}
MAX_METADATA = 4096
MAX_WIRE = 16 * 1024**2
MAX_INPUT = 25 * 1024**2
MAX_TEXT = 1_000_000
ARCHIVES = frozenset({"zip", "rar", "7z"})
BACKEND = {"pdf": "poppler", "doc": "antiword", "xls": "xlrd",
           "docx": "ooxml", "xlsx": "ooxml", "pptx": "ooxml"}
LOCATORS = {
    "pdf": r"pdf_text_layout", "doc": r"legacy_doc_text",
    "xls": r"legacy_xls_cells", "docx": r"word/document\.xml",
    "xlsx": r"xl/worksheets/sheet[0-9]+\.xml",
    "pptx": r"ppt/slides/slide[0-9]+\.xml",
}


class ContractError(ValueError):
    """Fixed diagnostic, without document data or parser exception text."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def reject(code: str):
    raise ContractError(code)


def schema(name: str):
    data = (CONTRACT / name).read_bytes()
    if sha(data) != SCHEMA_PINS[name]:
        reject("schema_pin")
    document = json.loads(data)
    Draft202012Validator.check_schema(document)
    return Draft202012Validator(document)


REQUEST = schema("request.schema.json")
RESULT = schema("result.schema.json")


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            reject("duplicate_json_key")
        obj[key] = value
    return obj


def strict_json(wire: bytes, cap: int):
    if type(wire) is not bytes or not 0 < len(wire) <= cap:
        reject("wire_size")
    try:
        return json.loads(wire.decode("utf-8", errors="strict"),
                          object_pairs_hook=unique_object,
                          parse_constant=lambda _: reject("nonfinite_json"))
    except ContractError:
        raise
    except (UnicodeError, ValueError, RecursionError):
        reject("invalid_json")


def check_schema(value, validator):
    try:
        validator.validate(value)
    except (ValidationError, RecursionError):
        reject("schema_invalid")


def validate_request(metadata: bytes, original: bytes):
    value = strict_json(metadata, MAX_METADATA)
    check_schema(value, REQUEST)
    if type(value["source_bytes"]) is not int:
        reject("integer_required")
    if type(original) is not bytes or not 0 < len(original) <= MAX_INPUT:
        reject("input_size")
    if len(original) != value["source_bytes"]:
        reject("input_size_mismatch")
    if sha(original) != value["source_sha256"]:
        reject("input_sha256_mismatch")
    return value


def name_key(name: str):
    if (not name or name.startswith(("/", "-"))
            or any(c in "\\:*?[]" or unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in name)
            or any(p in ("", ".", "..") for p in name.split("/"))):
        reject("unsafe_member")
    return unicodedata.normalize("NFC", name).casefold()


def format_and_locator(part, declared: str, original: bytes):
    fmt = declared
    if part["member"] is not None:
        name = part["member"].rsplit("/", 1)[-1]
        if "." not in name or (name.startswith(".") and name.count(".") == 1):
            reject("member_format")
        fmt = name.rsplit(".", 1)[-1].lower()
    # Existing mislabeled OOXML behavior is explicit, never a general
    # decoder fallback. For archive members we cannot inspect the bytes
    # at this boundary; a legacy/OOXML mismatch stays rejected.
    if (part["member"] is None and fmt in {"doc", "xls"}
            and part["decoder"] == "ooxml" and original.startswith(b"PK\x03\x04")):
        fmt = {"doc": "docx", "xls": "xlsx"}[fmt]
    if BACKEND.get(fmt) != part["decoder"]:
        reject("format_backend_mismatch")
    if not re.fullmatch(LOCATORS[fmt], part["locator"]):
        reject("locator_mismatch")


def validate_result(metadata: bytes, original: bytes, response: bytes, approved_versions):
    """Validate wire and consistency, NOT independently prove extracted semantics.

    approved_versions is trusted launcher configuration, not worker metadata.
    Archive member SHA consistency is checked, but authenticity still depends
    on qualified isolated extraction. Never extract an archive in the host.
    """
    request = validate_request(metadata, original)
    value = strict_json(response, MAX_WIRE)
    check_schema(value, RESULT)
    if value["source_sha256"] != request["source_sha256"]:
        reject("source_binding")
    is_archive = request["format"] in ARCHIVES
    if value["status"] == "empty" and request["format"] in {"pdf", "doc", "xls"}:
        reject("empty_legacy_document")
    members = {}
    member_names = {}
    locators = set()
    total = 0
    for part in value["parts"]:
        if type(part["chars"]) is not int:
            reject("integer_required")
        if part["chars"] != len(part["text"]):
            reject("text_length")
        total += part["chars"]
        if total > MAX_TEXT:
            reject("aggregate_text")
        try:
            text_bytes = part["text"].encode("utf-8", errors="strict")
        except UnicodeError:
            reject("invalid_unicode")
        if sha(text_bytes) != part["text_sha256"]:
            reject("text_hash")
        version = approved_versions.get(part["decoder"])
        if not isinstance(version, str) or part["decoder_version"] != version:
            reject("unapproved_decoder_version")
        member = part["member"]
        if is_archive != (member is not None):
            reject("member_binding")
        if member is None:
            if part["member_sha256"] != value["source_sha256"]:
                reject("member_hash")
            key = None
        else:
            key = name_key(member)
            identity = (member, part["member_sha256"])
            if key in members and members[key] != identity:
                reject("member_identity_conflict")
            members[key] = identity
            member_names[key] = member
        format_and_locator(part, request["format"], original)
        if part["decoder"] != "ooxml" and not part["text"].strip():
            reject("empty_text_layer")
        locator = (key, part["locator"])
        if locator in locators:
            reject("duplicate_part")
        locators.add(locator)
    reviews = set()
    for item in value["review"]:
        key = None
        member = item["member"]
        if member is not None:
            if not is_archive:
                reject("member_binding")
            key = name_key(member)
            if key in member_names and member_names[key] != member:
                reject("member_identity_conflict")
            member_names[key] = member
        identity = (key, item["reason"])
        if identity in reviews:
            reject("duplicate_review")
        reviews.add(identity)
    return value
