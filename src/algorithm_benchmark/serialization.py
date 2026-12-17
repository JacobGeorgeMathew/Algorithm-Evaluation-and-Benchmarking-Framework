from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from pydantic import BaseModel

from .errors import BenchmarkError

CANONICAL_JSON_PROFILE = "canonical-json-v1"


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise BenchmarkError(f"Duplicate JSON key: {key!r}")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise BenchmarkError(f"Non-finite JSON number: {value}")


def _normalize(value: object) -> object:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise BenchmarkError("JSON strings must contain valid Unicode scalar values") from exc
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise BenchmarkError("JSON numbers must be finite")
        return 0.0 if value == 0.0 else value
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise BenchmarkError("JSON object keys must be strings")
        return {_normalize(key): _normalize(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_normalize(item) for item in value]
    raise BenchmarkError(f"Unsupported JSON value: {type(value).__name__}")


def validate_json_value(value: object) -> object:
    return _normalize(value)


def load_json(data: bytes | str) -> object:
    """Load strict UTF-8 JSON, including duplicate-key and finite-number checks."""
    try:
        text = data.decode("utf-8") if isinstance(data, bytes) else data
        value = json.loads(text, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
        return _normalize(value)
    except BenchmarkError:
        raise
    except (ValueError, RecursionError) as exc:
        raise BenchmarkError(f"Invalid JSON: {exc}") from exc


def canonical_json(value: object) -> bytes:
    """Encode a validated model or JSON value using canonical-json-v1."""
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    try:
        return json.dumps(
            _normalize(value), sort_keys=True, ensure_ascii=False, allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (ValueError, RecursionError) as exc:
        raise BenchmarkError(f"Cannot encode canonical JSON: {exc}") from exc


def sha256_json(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def decode_model[ModelT: BaseModel](model: type[ModelT], data: bytes | str) -> ModelT:
    """Validate the JSON envelope and preserve JSON-mode semantics for typed records."""
    value = load_json(data)
    if "schema_version" in model.model_fields and isinstance(value, dict) and "schema_version" not in value:
        raise BenchmarkError(f"{model.__name__} requires schema_version")
    return model.model_validate_json(canonical_json(value), strict=True)


def read_model[ModelT: BaseModel](model: type[ModelT], path: Path) -> ModelT:
    return decode_model(model, path.read_bytes())
