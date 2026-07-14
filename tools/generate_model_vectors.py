#!/usr/bin/env python3
"""Generate one exhaustive wire-shape fixture for every normative model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "spec" / "models.json"
OUTPUT = ROOT / "conformance" / "vectors" / "models.json"


def sample(wire: dict[str, Any]) -> Any:
    wire_type = wire.get("type")
    encoding = wire.get("encoding")
    if wire_type == "decimal-string":
        return "1"
    if wire_type == "string":
        if encoding == "hex-32":
            return "00" * 32
        if encoding == "bech32-address":
            return "z1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqsggv2f"
        if encoding == "bech32-token-standard":
            return "zts1qqqqqqqqqqqqqqqqtq587y"
        if encoding == "base64":
            return ""
        return "fixture"
    if wire_type == "number":
        return 1
    if wire_type == "boolean":
        return True
    if wire_type == "array":
        return []
    if wire_type == "object":
        return {}
    if wire_type == "model":
        return {}
    return "fixture"


def set_path(target: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    current = target
    for part in parts[:-1]:
        child = current.setdefault(part, {})
        if not isinstance(child, dict):
            raise ValueError(f"wire path collision at {path}")
        current = child
    current[parts[-1]] = value


def generate() -> dict[str, Any]:
    models_doc = json.loads(MODELS.read_text(encoding="utf-8"))
    all_fields: dict[str, list[dict[str, Any]]] = {}
    for model in models_doc["models"]:
        for field in model["fields"]:
            all_fields.setdefault(field["wire"]["key"], []).append(field)

    cases = []
    for model in models_doc["models"]:
        own_fields = {field["wire"]["key"]: field for field in model["fields"]}
        paths = model.get("observedJsonPaths") or sorted(own_fields)
        if model.get("wireRoot") == "array":
            expected: Any = []
        else:
            expected = {}
            for path in paths:
                field = own_fields.get(path)
                if field is None:
                    candidates = all_fields.get(path, [])
                    if not candidates and "." in path:
                        candidates = all_fields.get(path.rsplit(".", 1)[-1], [])
                    field = candidates[0] if candidates else None
                set_path(expected, path, sample(field["wire"]) if field else "fixture")
        cases.append({
            "id": f"model.wire.{model['name']}",
            "operation": "model.wire",
            "input": {"model": model["name"], "json": expected},
            "expected": expected,
        })
    return {
        "format": "znn-sdk-vectors/1",
        "group": "models",
        "provenance": {
            "generator": "tools/generate_model_vectors.py",
            "modelSpec": "spec/models.json",
            "rule": "One fixture per model containing every observed JSON path, or every declared wire field when no observation inventory exists.",
        },
        "cases": cases,
    }


def main() -> int:
    document = generate()
    OUTPUT.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(document['cases'])} model fixtures to {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
