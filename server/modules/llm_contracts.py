from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from server.registry import deps
from server.modules.json_offsets import decode_at
from server.modules.llm_degeneration import stop_on_degeneration

MAX_RECORDS = 2048
MAX_RECORD_BYTES = 1_048_576
MAX_NESTING = 32


def _array_after_key(content: str, cursor: int, value: Any) -> int | None:
    if value != "records":
        return None
    while cursor < len(content) and content[cursor].isspace():
        cursor += 1
    if cursor >= len(content) or content[cursor] != ":":
        return None
    cursor += 1
    while cursor < len(content) and content[cursor].isspace():
        cursor += 1
    return cursor + 1 if cursor < len(content) and content[cursor] == "[" else None


def strict_object(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    """A closed object schema; every property is required unless a narrower list is given.

    The key order (type, additionalProperties, properties, required) is part of cached prompts and goldens."""
    return {"type": "object", "additionalProperties": False, "properties": properties,
            "required": list(properties) if required is None else required}


def json_schema_response_format(name: str, schema: dict[str, Any]) -> dict[str, Any]:
    """The OpenAI-compatible strict json_schema response_format for one named schema."""
    return {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}


def contract_response_format(contract: Any, optional_fields: bool = False) -> dict[str, Any]:
    """The strict response_format a record contract sends to OpenAI-compatible transports; `optional_fields` for one
    whose strict mode accepts optional properties (the official Anthropic endpoint)."""
    return json_schema_response_format(contract.name.replace("-", "_"), contract.transport_schema(True, optional_fields))


def without_property(schema: dict[str, Any], name: str) -> dict[str, Any]:
    """The object schema without one property (and without requiring it)."""
    return {**schema, "properties": {key: value for key, value in schema["properties"].items() if key != name},
            "required": [key for key in schema["required"] if key != name]}


def relaxed_transport_options(strict_response_schema: dict[str, Any]) -> dict[str, Any]:
    """Tags jobs: strict transports (every key required) get this schema while the contract's own schema stays the
    relaxed one for Ollama's native format; the degeneration stop ends a run of padding."""
    return {"strict_response_schema_override": strict_response_schema, "stream_stop": stop_on_degeneration}


@dataclass(frozen=True)
class LlmTextContract:
    name: str
    version: int
    wrappers: tuple[str, ...] = ("markdown_fence", "harmony")


@dataclass(frozen=True)
class LlmRecordContract:
    name: str
    version: int
    schema: dict[str, Any]
    owner_key: str
    aliases: frozenset[str] = frozenset()
    legacy_suffix: str = ""
    legacy_parser: Callable[[str], Any] | None = None
    merge_by_owner: bool = True
    loop_projection: Callable[[list[dict[str, Any]]], str] | None = None
    # opt-in: the loop detector reads this view of the raw stream instead of loop_projection(records), for an
    # extractor that keeps a repeated record once (the repetition is the loop)
    loop_source: Callable[[str], str] | None = None
    response_schema_override: dict[str, Any] | None = None
    record_extractor: Callable[[str], tuple[list[dict[str, Any]], bool]] | None = None
    # opt-in: the response schema of strict transports (OpenAI-style strict mode needs every property required);
    # response_schema then serves the non-strict ones (Ollama "format"), where fields may be omitted.
    strict_response_schema_override: dict[str, Any] | None = None
    # opt-in: the schema of a strict transport that accepts optional properties (Anthropic, not OpenAI), so a record
    # leaves out its empty fields instead of spelling each one as null
    optional_response_schema_override: dict[str, Any] | None = None
    # opt-in: rewrites the system prompt (text, strict transport) when the call runs in schema mode
    schema_system: Callable[[str, bool], str] | None = None
    stream_stop: Callable[[str], None] | None = None  # opt-in: raises StreamDegenerationStop to end a degenerate stream
    text_only: bool = False  # opt-in: the prompt asks for text rows, so no schema is sent even where the transport takes one
    # opt-out: False sends no Anthropic cache breakpoint, for a call whose prefix no later call of the job reads
    prompt_cache: bool = True

    @property
    def response_schema(self) -> dict[str, Any]:
        if self.response_schema_override is not None:
            return self.response_schema_override
        return {
            "type": "object",
            "properties": {"records": {"type": "array", "items": self.schema}},
            "required": ["records"],
            "additionalProperties": False,
        }

    def transport_schema(self, strict: bool, optional_fields: bool = False) -> dict[str, Any]:
        """The response schema as sent: the strict-transport variant when the contract has one, or its optional-field
        variant for a strict transport that accepts optional properties."""
        if strict and optional_fields and self.optional_response_schema_override is not None:
            return self.optional_response_schema_override
        if strict and self.strict_response_schema_override is not None:
            return self.strict_response_schema_override
        return self.response_schema

    @property
    def fingerprint(self) -> str:
        encoded = json.dumps(self.response_schema, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def extract_contract_records(content: str, contract: LlmRecordContract) -> tuple[list[dict[str, Any]], bool]:
    if contract.record_extractor is not None:
        return contract.record_extractor(content)
    return extract_complete_records(content)


@dataclass(frozen=True)
class LlmTransportResult:
    content: str
    usage: dict[str, int] = field(default_factory=dict)
    finish_reason: str | None = None
    refusal: str | None = None
    response_headers: dict[str, str] = field(default_factory=dict)
    partial: bool = False
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class LlmContractResult:
    records: tuple[dict[str, Any], ...]
    mode: Literal["schema", "legacy"]
    raw_response: str
    manifest: tuple[dict[str, Any], ...]
    transport: LlmTransportResult


def records_array_start(content: str) -> int | None:
    """Find a root object's records array without accepting a nested lookalike."""
    decoder = json.JSONDecoder()
    for root in (index for index, character in enumerate(content) if character == "{"):
        depth, index, in_string, escaped = 1, root + 1, False, False
        while index < len(content) and depth:
            character = content[index]
            if in_string:
                if escaped:
                    escaped = False
                elif character == "\\":
                    escaped = True
                elif character == '"':
                    in_string = False
                index += 1
                continue
            if character == '"' and depth == 1:
                try:
                    value, end = decode_at(decoder, content, index)
                except json.JSONDecodeError:
                    break
                if (array_start := _array_after_key(content, end, value)) is not None:
                    return array_start
                index = end
                continue
            if character == '"':
                in_string = True
            elif character in "{[":
                depth += 1
            elif character in "}]":
                depth -= 1
            index += 1
    return None


def _value_depth(value: Any, depth: int = 0) -> int:
    if depth > MAX_NESTING:
        raise ValueError("LLM record nesting limit exceeded")
    children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    for child in children:
        _value_depth(child, depth + 1)
    return depth


def _skip_element(content: str, index: int) -> int | None:
    """Return the index just past the array element at index, or None when it is unfinished."""
    depth = 0
    in_string = escaped = False
    while index < len(content):
        character = content[index]
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character in "{[":
            depth += 1
        elif character in "}]":
            if depth == 0:
                return index if character == "]" else None
            depth -= 1
        elif character == "," and depth == 0:
            return index
        index += 1
    return None


def extract_complete_records(content: str) -> tuple[list[dict[str, Any]], bool]:
    """Extract every closed root records item, retaining prefix records on truncation."""
    start = records_array_start(content)
    if start is None:
        return [], True
    decoder = json.JSONDecoder()
    records: list[dict[str, Any]] = []
    index = start
    while index < len(content):
        while index < len(content) and (content[index].isspace() or content[index] == ","):
            index += 1
        if index >= len(content) or content[index] == "]":
            return records, index >= len(content)
        try:
            record, end = decode_at(decoder, content, index)
        except json.JSONDecodeError:
            # A malformed or non-object element must not hide later valid siblings.
            skipped = _skip_element(content, index)
            if skipped is None:
                return records, True
            index = skipped
            continue
        raw = content[index:end]
        if len(raw.encode("utf-8")) > MAX_RECORD_BYTES:
            raise ValueError("LLM record size limit exceeded")
        if isinstance(record, dict):
            _value_depth(record)
            records.append(record)
        if len(records) > MAX_RECORDS:
            raise ValueError("LLM record count limit exceeded")
        index = end
    return records, True


def _schema_value_is_valid(value: Any, spec: dict[str, Any], depth: int = 0) -> bool:
    if depth > MAX_NESTING:
        return False
    declared = spec.get("type")
    allowed = [declared] if isinstance(declared, str) else declared if isinstance(declared, list) else []
    if value is None:
        valid = "null" in allowed
    elif type(value) is bool:
        valid = "boolean" in allowed
    elif type(value) is int:
        valid = "integer" in allowed or "number" in allowed
    elif type(value) is float:
        valid = "number" in allowed
    elif isinstance(value, str):
        valid = "string" in allowed
    elif isinstance(value, list):
        valid = "array" in allowed
        item_spec = spec.get("items")
        if valid and isinstance(item_spec, dict):
            valid = all(_schema_value_is_valid(item, item_spec, depth + 1) for item in value)
    elif isinstance(value, dict):
        valid = "object" in allowed
        properties = spec.get("properties", {})
        if valid and spec.get("additionalProperties") is False:
            valid = all(key in properties for key in value)
        required = spec.get("required", [])
        if valid:
            valid = all(key in value for key in required)
        if valid:
            valid = all(
                not isinstance(properties.get(key), dict)
                or _schema_value_is_valid(item, properties[key], depth + 1)
                for key, item in value.items() if key in properties
            )
    else:
        valid = False
    return valid and ("enum" not in spec or value in spec["enum"])


def _pipe_record_owner(record: dict[str, Any], contract: LlmRecordContract) -> dict[str, Any] | None:
    """The record with its owner restored when the model wrote a whole pipe record into the owner field.

    "L1|emoji=😌@語句|rate=0.95" still names its owner L1 at its head; the fields the pipe carries fill only the
    keys the JSON record left out. None when the head is not one of the contract's aliases.
    """
    value = record.get(contract.owner_key)
    if not isinstance(value, str) or "|" not in value or not contract.aliases:
        return None
    owner = value.split("|", 1)[0].strip()
    if owner not in contract.aliases:
        return None
    piped = [item for item in (contract.legacy_parser(value) if contract.legacy_parser else [])
             if isinstance(item, dict) and item.get(contract.owner_key) == owner]
    return {**(piped[0] if piped else {}), **record, contract.owner_key: owner}


def validate_record_fields(record: dict[str, Any], contract: LlmRecordContract) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    properties = contract.schema.get("properties", {})
    manifest: list[dict[str, Any]] = []
    if (restored := _pipe_record_owner(record, contract)) is not None:
        record = restored
        manifest.append({"status": "normalized", "reason": "pipe_record_owner", "field": contract.owner_key})
    owner = record.get(contract.owner_key)
    if not isinstance(owner, str) or (contract.aliases and owner not in contract.aliases):
        return None, [{"status": "rejected", "reason": "unknown_owner", "field": contract.owner_key}]
    accepted: dict[str, Any] = {contract.owner_key: owner}
    for key, value in record.items():
        if key == contract.owner_key:
            continue
        spec = properties.get(key)
        if not isinstance(spec, dict):
            manifest.append({"status": "rejected", "reason": "unknown_field", "owner": owner, "field": key})
            continue
        if _schema_value_is_valid(value, spec):
            accepted[key] = value
            manifest.append({"status": "accepted", "owner": owner, "field": key})
        else:
            manifest.append({"status": "rejected", "reason": "invalid_field", "owner": owner, "field": key})
    if contract.name == "draft-dialogue":
        if not accepted.get("speaker") or not accepted.get("text"):
            return None, manifest
        text = deps.strip_draft_emojis(accepted["text"])
        if text != accepted["text"]:
            manifest.append({"status": "normalized", "reason": "prohibited_emoji", "owner": owner, "field": "text"})
        accepted["text"] = text
        if not text.strip():
            return None, manifest
    return accepted, manifest


def merge_record_fields(records: list[dict[str, Any]], contract: LlmRecordContract) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not contract.merge_by_owner:
        cleaned, manifest = [], []
        for record in records:
            accepted, decisions = validate_record_fields(record, contract)
            manifest.extend(decisions)
            if accepted is not None:
                cleaned.append(accepted)
        return cleaned, manifest
    merged: dict[str, dict[str, Any]] = {}
    conflicted: set[tuple[str, str]] = set()
    manifest: list[dict[str, Any]] = []
    order: list[str] = []
    for record in records:
        clean, decisions = validate_record_fields(record, contract)
        manifest.extend(decisions)
        if clean is None:
            continue
        owner = clean[contract.owner_key]
        if owner not in merged:
            merged[owner] = {contract.owner_key: owner}
            order.append(owner)
        for key, value in clean.items():
            if key == contract.owner_key or (owner, key) in conflicted:
                continue
            if key not in merged[owner] or merged[owner][key] == value:
                merged[owner][key] = value
            else:
                merged[owner].pop(key, None)
                conflicted.add((owner, key))
                manifest.append({"status": "rejected", "reason": "conflicting_field", "owner": owner, "field": key})
    return [merged[owner] for owner in order], manifest


TEXT_CONTRACTS = {
    name: LlmTextContract(name, 1) for name in (
        "theme-suggestion", "script-context-summary", "rewrite-policy", "character-profile",
        "cast-relations", "pronunciation", "image-prompt", "draft-planning", "draft-dialogue",
        "draft-direction", "script-assistant", "instruction",
        "script-assistant-dialogue", "script-assistant-rewrite-plan", "script-assistant-summary",
    )
}


deps.register(__name__, [
    "LlmContractResult", "LlmRecordContract", "LlmTextContract", "LlmTransportResult",
    "TEXT_CONTRACTS", "contract_response_format", "extract_complete_records", "extract_contract_records",
    "json_schema_response_format", "merge_record_fields", "strict_object", "validate_record_fields",
])
