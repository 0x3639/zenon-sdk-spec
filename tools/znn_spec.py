#!/usr/bin/env python3
"""Validate and compare language-neutral Zenon SDK conformance artifacts."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = ROOT / "spec"
VECTOR_DIR = ROOT / "conformance" / "vectors"


class SpecError(ValueError):
    pass


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SpecError(f"missing file: {path}") from exc
    except json.JSONDecodeError as exc:
        raise SpecError(f"invalid JSON in {path}: {exc}") from exc


def require(condition: bool, message: str, errors: list[str]) -> None:
    if not condition:
        errors.append(message)


def duplicates(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    repeated: set[str] = set()
    for value in values:
        if value in seen:
            repeated.add(value)
        seen.add(value)
    return sorted(repeated)


def _leaf_claim_ids(prefix: str, value: Any) -> list[str]:
    if isinstance(value, dict):
        result: list[str] = []
        for key, child in value.items():
            result.extend(_leaf_claim_ids(f"{prefix}.{key}" if prefix else key, child))
        return result
    return [prefix]


def provenance_claim_ids(
    spec: dict[str, Any], rpc: dict[str, Any], abi: dict[str, Any],
    models_doc: dict[str, Any], builders_doc: dict[str, Any],
    protocol_doc: dict[str, Any], api_surface: dict[str, Any],
) -> set[str]:
    ids = {f"requirement.{item}" for item in spec.get("requirements", {})}
    ids.update(
        f"api.{operation['id']}"
        for namespace in api_surface.get("namespaces", [])
        for operation in namespace.get("operations", [])
    )
    ids.update(method["id"] for method in rpc.get("methods", []))
    for model in models_doc.get("models", []):
        ids.add(f"model.{model['name']}")
        ids.update(f"model.{model['name']}.{field['name']}" for field in model.get("fields", []))
    ids.update(f"enum.{enum['name']}" for enum in models_doc.get("enums", []))
    for contract in abi.get("contracts", []):
        for entry in contract.get("entries", []):
            if entry.get("type") == "function":
                signature = f"{entry['name']}({','.join(item['type'] for item in entry.get('inputs', []))})"
                ids.add(f"abi.{contract['name']}.{signature}")
    ids.update(builder["id"] for builder in builders_doc.get("builders", []))
    ids.update(_leaf_claim_ids("root", {
        "wire": spec.get("wire"), "primitives": spec.get("primitives"),
        "constants": spec.get("constants"), "abi": spec.get("abi"),
        "wallet": spec.get("wallet"), "accountBlock": spec.get("accountBlock"),
    }))
    ids.update(_leaf_claim_ids("protocol", {
        key: value for key, value in protocol_doc.items() if key != "format"
    }))
    ids.update(behavior["id"] for behavior in spec.get("behaviors", []))
    return ids


def object_has_path(value: Any, path: str) -> bool:
    if path == "":
        return True
    current = value
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    return True


def validate_repository() -> list[str]:
    errors: list[str] = []
    spec = load_json(SPEC_DIR / "znn-sdk.json")
    rpc = load_json(SPEC_DIR / "rpc.json")
    abi = load_json(SPEC_DIR / "embedded-abi.json")
    models_doc = load_json(SPEC_DIR / "models.json")
    builders_doc = load_json(SPEC_DIR / "builders.json")
    protocol_doc = load_json(SPEC_DIR / "protocol.json")
    divergences_doc = load_json(SPEC_DIR / "reference-divergences.json")
    profiles_doc = load_json(SPEC_DIR / "profiles.json")
    provenance_doc = load_json(SPEC_DIR / "provenance.json")
    api_surface = load_json(SPEC_DIR / "api-surface.json")

    for key in ("specVersion", "source", "conformance", "wire", "requirements"):
        require(key in spec, f"spec/znn-sdk.json: missing {key}", errors)
    require(spec.get("status") in {"draft", "stable", "deprecated"},
            "spec/znn-sdk.json: invalid status", errors)
    require(spec.get("source", {}).get("commit") not in (None, "", "HEAD"),
            "spec source must be pinned to a commit", errors)

    methods = rpc.get("methods", [])
    require(isinstance(methods, list) and bool(methods),
            "spec/rpc.json: methods must be a non-empty array", errors)
    for index, method in enumerate(methods):
        prefix = f"spec/rpc.json methods[{index}]"
        for key in ("id", "sdkMethod", "wireMethod", "params", "result"):
            require(key in method, f"{prefix}: missing {key}", errors)
        require(method.get("id", "").startswith("rpc."),
                f"{prefix}: id must start with rpc.", errors)
        require(isinstance(method.get("params"), list),
                f"{prefix}: params must be an array", errors)
    for repeated in duplicates(m.get("id", "") for m in methods):
        errors.append(f"duplicate RPC id: {repeated}")
    for repeated in duplicates(m.get("wireMethod", "") for m in methods):
        errors.append(f"duplicate RPC wireMethod: {repeated}")

    contracts = abi.get("contracts", [])
    require(isinstance(contracts, list) and bool(contracts),
            "spec/embedded-abi.json: contracts must be a non-empty array", errors)
    for repeated in duplicates(contract.get("name", "") for contract in contracts):
        errors.append(f"duplicate embedded ABI contract: {repeated}")
    for contract in contracts:
        require(bool(contract.get("name")), "embedded ABI contract missing name", errors)
        require("addressConstant" in contract,
                f"embedded ABI {contract.get('name')}: missing addressConstant", errors)
        entries = contract.get("entries")
        require(isinstance(entries, list),
                f"embedded ABI {contract.get('name')}: entries must be an array", errors)
        signatures = [
            f"{entry.get('type')}:{entry.get('name')}({','.join(item.get('type', '') for item in entry.get('inputs', []))})"
            for entry in entries if isinstance(entry, dict)
        ]
        for repeated in duplicates(signatures):
            errors.append(f"embedded ABI {contract.get('name')}: duplicate entry {repeated}")

    models = models_doc.get("models", [])
    require(models_doc.get("format") == "znn-sdk-models/1",
            "spec/models.json: unsupported format", errors)
    require(isinstance(models, list) and bool(models),
            "spec/models.json: models must be a non-empty array", errors)
    for repeated in duplicates(model.get("name", "") for model in models):
        errors.append(f"duplicate model name: {repeated}")
    enum_names = [enum.get("name", "") for enum in models_doc.get("enums", [])]
    for repeated in duplicates(enum_names):
        errors.append(f"duplicate enum name: {repeated}")
    for model in models:
        for field in model.get("fields", []):
            require("wire" in field and "key" in field.get("wire", {}),
                    f"model {model.get('name')} field {field.get('name')}: missing wire mapping", errors)

    builders = builders_doc.get("builders", [])
    require(builders_doc.get("format") == "znn-sdk-builders/1",
            "spec/builders.json: unsupported format", errors)
    require(isinstance(builders, list) and bool(builders),
            "spec/builders.json: builders must be a non-empty array", errors)
    for repeated in duplicates(builder.get("id", "") for builder in builders):
        errors.append(f"duplicate builder id: {repeated}")
    abi_functions = {
        (contract["name"], entry["name"])
        for contract in contracts
        for entry in contract.get("entries", [])
        if entry.get("type") == "function"
    }
    for builder in builders:
        key = (builder.get("abiContract"), builder.get("abiFunction"))
        require(key in abi_functions,
                f"builder {builder.get('id')}: ABI function not found: {key}", errors)
        require(builder.get("id", "").startswith("builder."),
                f"builder id must start with builder.: {builder.get('id')}", errors)

    require(protocol_doc.get("format") == "znn-sdk-protocol/1",
            "spec/protocol.json: unsupported format", errors)
    require(divergences_doc.get("format") == "znn-sdk-reference-divergences/1",
            "spec/reference-divergences.json: unsupported format", errors)
    divergence_items = divergences_doc.get("items", [])
    for repeated in duplicates(item.get("id", "") for item in divergence_items):
        errors.append(f"duplicate reference divergence id: {repeated}")

    known_affected = {builder["id"] for builder in builders}
    known_affected.update(f"model.{model['name']}" for model in models)
    known_affected.update({"primitive.Hash", "abi.selector", "proofOfWork"})
    # Removed reference-only surfaces may still need a reviewed divergence entry.
    known_affected.update({
        "reference.rpc.stats.extraData",
        "reference.model.ExtraData",
    })
    for divergence in divergence_items:
        for affected in divergence.get("affected", []):
            require(affected in known_affected,
                    f"divergence {divergence.get('id')}: unknown affected id {affected}", errors)

    require(api_surface.get("format") == "znn-sdk-api-surface/1",
            "spec/api-surface.json: unsupported format", errors)
    namespaces = api_surface.get("namespaces", [])
    require(isinstance(namespaces, list) and bool(namespaces),
            "spec/api-surface.json: namespaces must be a non-empty array", errors)
    for repeated in duplicates(namespace.get("id", "") for namespace in namespaces):
        errors.append(f"duplicate API namespace id: {repeated}")
    operation_ids = [
        operation.get("id", "")
        for namespace in namespaces
        for operation in namespace.get("operations", [])
    ]
    require(all(operation_ids), "spec/api-surface.json: operation ids must be non-empty", errors)
    for repeated in duplicates(operation_ids):
        errors.append(f"duplicate API operation id: {repeated}")

    require(profiles_doc.get("format") == "znn-sdk-profiles/1",
            "spec/profiles.json: unsupported format", errors)
    profile_requirements = set(profiles_doc.get("requirements", {}))
    declared_requirements = set(spec.get("requirements", {}))
    for missing in sorted(declared_requirements - profile_requirements):
        errors.append(f"requirement missing authority profile: {missing}")
    for extra in sorted(profile_requirements - declared_requirements):
        errors.append(f"authority profile has unknown requirement: {extra}")
    profile_operations = set(profiles_doc.get("operations", {}))
    declared_operations = set(operation_ids)
    for missing in sorted(declared_operations - profile_operations):
        errors.append(f"API operation missing authority profile: {missing}")
    for extra in sorted(profile_operations - declared_operations):
        errors.append(f"authority profile has unknown API operation: {extra}")

    require(provenance_doc.get("format") == "znn-sdk-provenance/1",
            "spec/provenance.json: unsupported format", errors)
    provenance_items = provenance_doc.get("items", [])
    require(isinstance(provenance_items, list) and bool(provenance_items),
            "spec/provenance.json: items must be a non-empty array", errors)
    provenance_ids = [item.get("id", "") for item in provenance_items]
    for repeated in duplicates(provenance_ids):
        errors.append(f"duplicate provenance id: {repeated}")
    expected_provenance = provenance_claim_ids(
        spec, rpc, abi, models_doc, builders_doc, protocol_doc, api_surface,
    )
    actual_provenance = set(provenance_ids)
    for missing in sorted(expected_provenance - actual_provenance):
        errors.append(f"normative claim missing provenance: {missing}")
    for extra in sorted(actual_provenance - expected_provenance):
        errors.append(f"provenance has unknown normative claim: {extra}")
    allowed_classes = {"node-proven", "standard-proven", "cross-checked", "sdk-policy"}
    allowed_profiles = {"protocol", "interoperability", "sdk-policy"}
    required_sources = {
        "node-proven": "go-zenon",
        "standard-proven": "external-standard",
        "sdk-policy": "spec-policy",
    }
    for item in provenance_items:
        item_id = item.get("id", "")
        classification = item.get("classification")
        profile = item.get("profile")
        evidence = item.get("evidence", [])
        require(classification in allowed_classes,
                f"provenance {item_id}: invalid classification {classification}", errors)
        require(profile in allowed_profiles,
                f"provenance {item_id}: invalid profile {profile}", errors)
        require(isinstance(evidence, list) and bool(evidence),
                f"provenance {item_id}: evidence must be non-empty", errors)
        sources = {entry.get("source") for entry in evidence if isinstance(entry, dict)}
        required_source = required_sources.get(classification)
        if required_source:
            require(required_source in sources,
                    f"provenance {item_id}: {classification} lacks {required_source} evidence", errors)
        if classification == "cross-checked":
            require(len(sources) >= 2,
                    f"provenance {item_id}: cross-checked claim needs two source classes", errors)

    source_by_id = {
        source.get("id"): source
        for source in provenance_doc.get("sources", [])
        if isinstance(source, dict)
    }
    node_commit = spec.get("source", {}).get("canonicalProtocol", {}).get("commit")
    require(source_by_id.get("go-zenon", {}).get("commit") == node_commit,
            "provenance go-zenon commit does not match canonicalProtocol commit", errors)
    require(source_by_id.get("typescript-sdk", {}).get("commit") == spec.get("source", {}).get("commit"),
            "provenance TypeScript commit does not match spec source commit", errors)
    dart_crosscheck = next((
        item for item in divergences_doc.get("crossChecks", [])
        if item.get("repository") == "https://github.com/zenon-network/znn_sdk_dart"
    ), {})
    require(source_by_id.get("dart-sdk", {}).get("commit") == dart_crosscheck.get("commit"),
            "provenance Dart commit does not match reference-divergences cross-check", errors)

    known_vector_ids: list[str] = []
    model_vector_cases: list[dict[str, Any]] = []
    vector_groups: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(VECTOR_DIR.glob("*.json")):
        vector_file = load_json(path)
        require(vector_file.get("format") == "znn-sdk-vectors/1",
                f"{path}: unsupported vector format", errors)
        for case in vector_file.get("cases", []):
            case_id = case.get("id", "")
            require(bool(case_id), f"{path}: vector missing id", errors)
            known_vector_ids.append(case_id)
        if vector_file.get("group") == "models":
            model_vector_cases.extend(vector_file.get("cases", []))
        vector_groups.setdefault(vector_file.get("group", ""), []).extend(vector_file.get("cases", []))
    for repeated in duplicates(known_vector_ids):
        errors.append(f"duplicate vector id: {repeated}")

    fixtures_by_model = {
        case.get("input", {}).get("model"): case
        for case in model_vector_cases
        if case.get("operation") == "model.wire"
    }
    require(len(model_vector_cases) == len(models),
            f"model vectors must contain exactly one case per model: got {len(model_vector_cases)}, want {len(models)}", errors)
    for model in models:
        model_name = model.get("name")
        case = fixtures_by_model.get(model_name)
        require(case is not None, f"model {model_name}: missing wire fixture", errors)
        if case is None:
            continue
        require(case.get("id") == f"model.wire.{model_name}",
                f"model {model_name}: invalid fixture id", errors)
        require(case.get("expected") == case.get("input", {}).get("json"),
                f"model {model_name}: fixture input and expected JSON differ", errors)
        expected = case.get("expected")
        paths = model.get("observedJsonPaths") or [field.get("wire", {}).get("key") for field in model.get("fields", [])]
        for wire_path in paths:
            valid_root_path = bool(wire_path) or model.get("wireRoot") == "array"
            require(valid_root_path and object_has_path(expected, wire_path),
                    f"model {model_name}: fixture missing wire path {wire_path}", errors)

    declared = declared_requirements
    for namespace in namespaces:
        require(namespace.get("id") in declared,
                f"API namespace has no matching requirement: {namespace.get('id')}", errors)
    for level, data in spec.get("conformance", {}).get("levels", {}).items():
        for capability in data.get("requires", []):
            require(capability in declared,
                    f"conformance level {level}: unknown requirement {capability}", errors)
        try:
            required_capabilities(spec, [level])
        except SpecError as exc:
            errors.append(str(exc))

    if spec.get("status") == "stable":
        require(len(provenance_items) == len(expected_provenance),
                "stable gate: provenance must cover every normative claim exactly", errors)
        require(len(vector_groups.get("abi-boundaries", [])) == 491,
                "stable gate: exhaustive 491-case ABI matrix is required", errors)
        required_transport = {
            "transport.json-rpc.positional-read",
            "transport.error.normalization",
            "transport.publish.success-null",
            "transport.pagination.page-size-error",
            "transport.subscription.address",
            "transport.subscription.notification",
            "transport.websocket.reconnect",
        }
        actual_transport = {case.get("id") for case in vector_groups.get("transport", [])}
        require(required_transport <= actual_transport,
                "stable gate: HTTP/WebSocket transport transcript cases are incomplete", errors)
        for required_file in (
            ROOT / "tools" / "transport_fixture.py",
            ROOT / "conformance" / "go" / "nodeconformance" / "node_test.go",
            ROOT / "conformance" / "vectors" / "models.json",
        ):
            require(required_file.exists(), f"stable gate: missing executable artifact {required_file}", errors)
    return errors


def _strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def _balanced(source: str, start: int, opening: str, closing: str) -> tuple[str, int]:
    depth = 0
    quote: str | None = None
    escaped = False
    for index in range(start, len(source)):
        char = source[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"`":
            quote = char
        elif char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return source[start + 1:index], index + 1
    raise SpecError(f"unbalanced {opening}{closing}")


def _split_top_level(value: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depths = {"(": 0, "[": 0, "{": 0, "<": 0}
    pairs = {")": "(", "]": "[", "}": "{", ">": "<"}
    quote: str | None = None
    escaped = False
    for index, char in enumerate(value):
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"`":
            quote = char
        elif char in depths:
            depths[char] += 1
        elif char in pairs and depths[pairs[char]]:
            depths[pairs[char]] -= 1
        elif char == "," and not any(depths.values()):
            parts.append(value[start:index].strip())
            start = index + 1
    tail = value[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_params(signature: str) -> list[dict[str, Any]]:
    params: list[dict[str, Any]] = []
    for raw in _split_top_level(signature):
        raw = re.sub(r"^(public|private|protected|readonly)\s+", "", raw.strip())
        match = re.match(r"(?P<name>[A-Za-z_$][\w$]*)(?P<optional>\?)?\s*:\s*(?P<type>.+?)(?:\s*=\s*(?P<default>.+))?$", raw, re.S)
        if not match:
            inferred = re.match(
                r"(?P<name>[A-Za-z_$][\w$]*)\s*=\s*(?P<default>.+)$", raw, re.S
            )
            if inferred:
                default = " ".join(inferred.group("default").split())
                source_type = "number" if (
                    default.isdigit() or default in {"RPC_MAX_PAGE_SIZE", "MEMORY_POOL_PAGE_SIZE"}
                ) else "unknown"
                params.append({
                    "name": inferred.group("name"),
                    "sourceType": source_type,
                    "required": False,
                    "sourceDefault": default,
                })
            else:
                params.append({"source": raw})
            continue
        item: dict[str, Any] = {
            "name": match.group("name"),
            "sourceType": " ".join(match.group("type").split()),
            "required": not bool(match.group("optional") or match.group("default")),
        }
        if match.group("default"):
            item["sourceDefault"] = " ".join(match.group("default").split())
        params.append(item)
    return params


def extract_rpc(source_root: Path) -> list[dict[str, Any]]:
    api_root = source_root / "src" / "api"
    if not api_root.is_dir():
        raise SpecError(f"not a znn TypeScript SDK source tree: {source_root}")
    found: list[dict[str, Any]] = []
    # A declaration starts at indentation and has no receiver (`this.`). This
    # deliberately excludes ordinary calls such as `this.validateMax(...)`.
    method_pattern = re.compile(
        r"^[ \t]+(?:public\s+|private\s+|protected\s+)?(?:static\s+)?(?:async\s+)?"
        r"([A-Za-z_$][\w$]*)\s*\(",
        re.M,
    )
    rpc_pattern = re.compile(r"(?:this\.)?client\.sendRequest\(\s*[\"']([^\"']+)[\"']")
    for path in sorted(api_root.rglob("*.ts")):
        source = _strip_comments(path.read_text(encoding="utf-8"))
        for rpc_match in rpc_pattern.finditer(source):
            candidates = list(method_pattern.finditer(source, 0, rpc_match.start()))
            if not candidates:
                continue
            method_match = candidates[-1]
            signature, after = _balanced(source, method_match.end() - 1, "(", ")")
            between = source[after:rpc_match.start()]
            result_match = re.search(r":\s*Promise\s*<(.+?)>\s*\{", between, re.S)
            result = " ".join(result_match.group(1).split()) if result_match else "unknown"
            params = _parse_params(signature)
            found.append({
                "sdkMethod": method_match.group(1),
                "wireMethod": rpc_match.group(1),
                "params": params,
                "resultSourceType": result,
                "source": str(path.relative_to(source_root)),
            })
    return sorted(found, key=lambda item: item["wireMethod"])


def extract_embedded_abi(source_root: Path) -> list[dict[str, Any]]:
    embedded_root = source_root / "src" / "embedded"
    if not embedded_root.is_dir():
        raise SpecError(f"not a znn TypeScript SDK source tree: {source_root}")
    contracts: list[dict[str, Any]] = []
    pattern = re.compile(
        r"export\s+class\s+(\w+)\s+extends\s+EmbeddedContract.*?definition\s*:\s*string\s*=\s*`(.*?)`",
        re.S,
    )
    for path in sorted(embedded_root.glob("*.ts")):
        source = path.read_text(encoding="utf-8")
        match = pattern.search(source)
        if not match:
            continue
        try:
            entries = json.loads(match.group(2))
        except json.JSONDecodeError as exc:
            raise SpecError(f"invalid embedded ABI JSON in {path}: {exc}") from exc
        contracts.append({
            "name": match.group(1),
            "entries": entries,
            "source": str(path.relative_to(source_root)),
        })
    return sorted(contracts, key=lambda item: item["name"])


def _wire_type(source_type: str) -> dict[str, Any]:
    compact = source_type.replace(" ", "")
    optional = "undefined" in compact or "null" in compact or compact.endswith("?")
    compact = compact.replace("|undefined", "").replace("|null", "")
    result: dict[str, Any] = {"type": compact, "nullable": optional}
    if compact in {"bigint", "BigNumberish"}:
        result.update(type="decimal-string", encoding="base-10")
    elif compact == "Address":
        result.update(type="string", encoding="bech32-address")
    elif compact == "Hash":
        result.update(type="string", encoding="hex-32")
    elif compact == "TokenStandard":
        result.update(type="string", encoding="bech32-token-standard")
    elif compact == "Buffer":
        result.update(type="string", encoding="model-specific-binary")
    elif compact in {"number", "string", "boolean"}:
        result["type"] = compact
    elif compact.endswith("[]") or compact.startswith("Array<"):
        result["type"] = "array"
        if compact.endswith("[]"):
            result["items"] = compact[:-2]
        else:
            result["items"] = compact[6:-1]
    elif compact.startswith("{") or compact.startswith("Record<"):
        result["type"] = "object"
    else:
        result["type"] = "model"
        result["model"] = compact
    return result


def extract_models(source_root: Path) -> dict[str, Any]:
    model_root = source_root / "src" / "model"
    if not model_root.is_dir():
        raise SpecError(f"not a znn TypeScript SDK source tree: {source_root}")
    models: list[dict[str, Any]] = []
    enums: list[dict[str, Any]] = []

    class_pattern = re.compile(
        r"export\s+(?:abstract\s+)?class\s+(\w+)(?:\s+extends\s+(\w+))?\s*\{"
    )
    enum_pattern = re.compile(r"export\s+enum\s+(\w+)\s*\{")

    for path in sorted(model_root.rglob("*.ts")):
        source = _strip_comments(path.read_text(encoding="utf-8"))
        for enum_match in enum_pattern.finditer(source):
            body, _ = _balanced(source, enum_match.end() - 1, "{", "}")
            values: dict[str, Any] = {}
            next_value = 0
            for entry in _split_top_level(body):
                if not entry:
                    continue
                if "=" in entry:
                    name, raw = (part.strip() for part in entry.split("=", 1))
                    if re.fullmatch(r"-?\d+", raw):
                        value: Any = int(raw)
                        next_value = value + 1
                    else:
                        value = raw.strip("\"'")
                else:
                    name = entry.strip()
                    value = next_value
                    next_value += 1
                values[name] = value
            enums.append({
                "name": enum_match.group(1),
                "values": values,
                "source": str(path.relative_to(source_root)),
            })

        for class_match in class_pattern.finditer(source):
            body, _ = _balanced(source, class_match.end() - 1, "{", "}")
            name = class_match.group(1)
            fields: list[dict[str, Any]] = []

            for field_match in re.finditer(
                r"^[ \t]*(?:public\s+)?(?:readonly\s+)?([A-Za-z_$][\w$]*)(\?)?\s*:\s*([^;\n]+);",
                body,
                re.M,
            ):
                field = {
                    "name": field_match.group(1),
                    "sourceType": " ".join(field_match.group(3).split()),
                    "required": not bool(field_match.group(2)),
                }
                fields.append(field)

            constructor = re.search(r"\bconstructor\s*\(", body)
            constructor_fields: list[dict[str, Any]] = []
            constructor_params: list[tuple[dict[str, Any], bool]] = []
            if constructor:
                signature, _ = _balanced(body, constructor.end() - 1, "(", ")")
                raw_params = _split_top_level(signature)
                for raw, parsed in zip(raw_params, _parse_params(signature)):
                    is_public = bool(re.match(
                        r"\s*(?:public|readonly\s+public|public\s+readonly)\b", raw
                    ))
                    constructor_params.append((parsed, is_public))
                    if is_public and "name" in parsed:
                        constructor_fields.append(parsed)
            known = {field["name"] for field in fields}
            for field in constructor_fields:
                if field["name"] not in known:
                    fields.append(field)
                    known.add(field["name"])

            mappings: dict[str, str] = {}
            constructor_argument_mappings: list[dict[str, Any]] = []
            constructor_call = re.search(rf"return\s+new\s+{re.escape(name)}\s*\(", body)
            if constructor_call and constructor_params:
                arguments, _ = _balanced(body, constructor_call.end() - 1, "(", ")")
                argument_list = _split_top_level(arguments)
                for index, (param, is_public) in enumerate(constructor_params):
                    if "name" not in param or index >= len(argument_list):
                        continue
                    expression = argument_list[index]
                    path_match = re.search(
                        r"json((?:\.[A-Za-z_$][\w$]*|\[['\"][^'\"]+['\"]\])+)",
                        expression,
                    )
                    if path_match:
                        segments = re.findall(
                            r"\.([A-Za-z_$][\w$]*)|\[['\"]([^'\"]+)['\"]\]",
                            path_match.group(1),
                        )
                        normalized_segments = [a or b for a, b in segments]
                        while normalized_segments and normalized_segments[-1] in {
                            "toString", "map", "filter", "forEach"
                        }:
                            normalized_segments.pop()
                        wire_path = ".".join(normalized_segments)
                    else:
                        wire_path = param["name"]
                    constructor_argument_mappings.append({
                        "name": param["name"],
                        "sourceType": param.get("sourceType", "unknown"),
                        "publicField": is_public,
                        "wirePath": wire_path,
                    })
                    if is_public:
                        mappings[param["name"]] = wire_path

            json_paths: set[str] = set()
            for match in re.finditer(
                r"json((?:\.[A-Za-z_$][\w$]*|\[['\"][^'\"]+['\"]\])+)", body
            ):
                segments = re.findall(
                    r"\.([A-Za-z_$][\w$]*)|\[['\"]([^'\"]+)['\"]\]",
                    match.group(1),
                )
                normalized_segments = [a or b for a, b in segments]
                while normalized_segments and normalized_segments[-1] in {
                    "toString", "map", "filter", "forEach"
                }:
                    normalized_segments.pop()
                json_paths.add(".".join(normalized_segments))
            for field in fields:
                field["wire"] = {
                    "key": mappings.get(field["name"], field["name"]),
                    **_wire_type(field["sourceType"]),
                }
            models.append({
                "name": name,
                "extends": class_match.group(2),
                "fields": fields,
                "wireConstructor": constructor_argument_mappings,
                "observedJsonPaths": sorted(json_paths),
                "source": str(path.relative_to(source_root)),
            })
    return {
        "models": sorted(models, key=lambda item: item["name"]),
        "enums": sorted(enums, key=lambda item: item["name"]),
    }


def _compact_expression(value: str) -> str:
    return " ".join(value.replace("\n", " ").split())


def extract_builders(source_root: Path) -> list[dict[str, Any]]:
    api_root = source_root / "src" / "api" / "embedded"
    if not api_root.is_dir():
        raise SpecError(f"not a znn TypeScript SDK source tree: {source_root}")
    builders: list[dict[str, Any]] = []
    method_pattern = re.compile(
        r"^[ \t]+(?:public\s+|private\s+|protected\s+)?(?:static\s+)?(?:async\s+)?"
        r"([A-Za-z_$][\w$]*)\s*\(",
        re.M,
    )
    call_pattern = re.compile(r"AccountBlockTemplate\.callContract\s*\(")
    for path in sorted(api_root.glob("*.ts")):
        source = _strip_comments(path.read_text(encoding="utf-8"))
        for call_match in call_pattern.finditer(source):
            declarations = list(method_pattern.finditer(source, 0, call_match.start()))
            if not declarations:
                continue
            declaration = declarations[-1]
            signature, after_signature = _balanced(
                source, declaration.end() - 1, "(", ")"
            )
            between = source[after_signature:call_match.start()]
            if "AccountBlockTemplate" not in between:
                continue
            call_content, _ = _balanced(source, call_match.end() - 1, "(", ")")
            call_args = _split_top_level(call_content)
            if len(call_args) != 4:
                raise SpecError(
                    f"expected four callContract arguments in {path}:{declaration.group(1)}"
                )
            encode_match = re.search(
                r"([A-Za-z_$][\w$]*)(?:\.abi)?\.(?:encodeCall|encodeFunctionData)"
                r"\s*\(\s*['\"]([^'\"]+)['\"]",
                call_args[3],
            )
            if not encode_match:
                raise SpecError(
                    f"missing encodeCall in {path}:{declaration.group(1)}"
                )
            encode_open = call_args[3].find("(", encode_match.start())
            encode_content, _ = _balanced(call_args[3], encode_open, "(", ")")
            encode_parts = _split_top_level(encode_content)
            abi_arguments: list[str] = []
            if len(encode_parts) > 1:
                values = encode_parts[1].strip()
                if values.startswith("["):
                    array_content, _ = _balanced(values, 0, "[", "]")
                    abi_arguments = [
                        _compact_expression(argument)
                        for argument in _split_top_level(array_content)
                    ]
            abi_contract = re.sub(r"Contract$", "", encode_match.group(1))
            target_contract = path.stem[:1].upper() + path.stem[1:]
            method = declaration.group(1)
            builders.append({
                "id": f"builder.{path.stem}.{method}",
                "contract": target_contract,
                "abiContract": abi_contract,
                "sdkMethod": method,
                "params": _parse_params(signature),
                "addressConstant": _compact_expression(call_args[0]),
                "tokenStandard": _compact_expression(call_args[1]),
                "amount": _compact_expression(call_args[2]),
                "abiFunction": encode_match.group(2),
                "abiArguments": abi_arguments,
                "source": str(path.relative_to(source_root)),
            })
    return sorted(builders, key=lambda item: item["id"])


def normative_builders(extracted: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Apply protocol corrections where the pinned SDK has a known defect."""
    builders = json.loads(json.dumps(extracted))
    by_id = {builder["id"]: builder for builder in builders}

    create_project = by_id["builder.accelerator.createProject"]
    create_project["referenceDivergence"] = {
        "referenceAmount": create_project["amount"],
        "reason": "v1.0.5 uses 10 base units; go-zenon ProjectCreationAmount is 1 ZNN (100000000 base units).",
    }
    create_project["amount"] = "100000000n"

    set_tuple = by_id["builder.liquidity.setTokenTuple"]
    set_tuple["referenceDivergence"] = {
        "referenceParams": set_tuple["params"],
        "referenceAbiArguments": set_tuple["abiArguments"],
        "reason": "v1.0.5 declares scalars and stringifies minAmounts; the ABI and canonical Dart SDK require four arrays.",
    }
    set_tuple["params"] = [
        {"name": "tokenStandards", "sourceType": "string[]", "required": True},
        {"name": "znnPercentages", "sourceType": "number[]", "required": True},
        {"name": "qsrPercentages", "sourceType": "number[]", "required": True},
        {"name": "minAmounts", "sourceType": "bigint[]", "required": True},
    ]
    set_tuple["abiArguments"] = [
        "tokenStandards",
        "znnPercentages",
        "qsrPercentages",
        "minAmounts.map(base-10 string)",
    ]

    for builder_id in (
        "builder.pillar.depositQsr",
        "builder.sentinel.depositQsr",
    ):
        builder = by_id[builder_id]
        builder["referenceDivergence"] = {
            "referenceTokenStandard": builder["tokenStandard"],
            "reason": "v1.0.5 sends ZNN; go-zenon requires QSR for DepositQsr and the canonical Dart and Go SDKs send QSR.",
        }
        builder["tokenStandard"] = "QSR_ZTS"

    cancel_fuse = by_id["builder.plasma.cancel"]
    cancel_fuse["referenceDivergence"] = {
        "referenceTokenStandard": cancel_fuse["tokenStandard"],
        "reason": "v1.0.5 sends QSR; the canonical Dart and Go SDKs use ZNN for the zero-amount CancelFuse call.",
    }
    cancel_fuse["tokenStandard"] = "ZNN_ZTS"
    return builders


def normative_models(extracted: dict[str, Any]) -> dict[str, Any]:
    """Apply canonical node wire encodings and precision corrections."""
    result = json.loads(json.dumps(extracted))
    result["models"] = [
        model for model in result["models"] if model["name"] != "ExtraData"
    ]
    by_name = {model["name"]: model for model in result["models"]}

    def field(model_name: str, field_name: str) -> dict[str, Any]:
        return next(
            item for item in by_name[model_name]["fields"] if item["name"] == field_name
        )

    for model_name, field_names in {
        "AccountBlockTemplate": ["data", "publicKey", "signature"],
        "Momentum": ["data", "publicKey", "signature"],
        "HtlcInfo": ["hashLock"],
        "GetRequiredPowParam": ["data"],
    }.items():
        for field_name in field_names:
            target = field(model_name, field_name)
            target["wire"].update(type="string", encoding="base64")

    momentum = by_name["Momentum"]
    momentum["referenceDivergence"] = {
        "fields": ["data", "content"],
        "reason": "v1.0.5 parses momentum data as hex and serializes content entries as JSON strings; go-zenon emits base64 bytes and object entries.",
    }
    for name in ("publicKey", "signature"):
        field("Momentum", name)["wire"].update(type="string", encoding="base64")

    account_block = by_name["AccountBlock"]
    account_block["referenceDivergence"] = {
        "fields": ["publicKey", "signature"],
        "reason": "v1.0.5 decodes response strings as UTF-8; canonical []byte JSON fields are base64.",
    }

    stake_list = by_name["StakeList"]
    stake_list["referenceDivergence"] = {
        "fields": ["totalAmount", "totalWeightedAmount"],
        "reason": "v1.0.5 uses JavaScript number; canonical RPC values are arbitrary-precision decimal strings.",
    }
    for name in ("totalAmount", "totalWeightedAmount"):
        target = field("StakeList", name)
        target["sourceType"] = "bigint"
        target["wire"].update(type="decimal-string", encoding="base-10")

    fusion = by_name["FusionEntry"]
    fusion["referenceDivergence"] = {
        "fields": ["isRevocable"],
        "reason": "v1.0.5 expects isRevocable, but go-zenon never emits that field; the canonical Dart SDK also leaves it absent from JSON.",
    }
    fusion["fields"] = [
        item for item in fusion["fields"] if item["name"] != "isRevocable"
    ]
    fusion["wireConstructor"] = [
        item for item in fusion["wireConstructor"]
        if item["name"] != "isRevocable"
    ]
    fusion["observedJsonPaths"] = [
        item for item in fusion["observedJsonPaths"] if item != "isRevocable"
    ]

    time_challenge = by_name["TimeChallengeInfo"]
    time_challenge["referenceDivergence"] = {
        "fields": ["methodName", "paramsHash", "challengeStartHeight"],
        "reason": "go-zenon uses exported struct field names without JSON tags, so the wire keys are MethodName, ParamsHash, and ChallengeStartHeight; the canonical Dart SDK matches them.",
    }
    challenge_keys = {
        "methodName": "MethodName",
        "paramsHash": "ParamsHash",
        "challengeStartHeight": "ChallengeStartHeight",
    }
    for item in time_challenge["fields"]:
        item["wire"]["key"] = challenge_keys[item["name"]]
    for item in time_challenge["wireConstructor"]:
        item["wirePath"] = challenge_keys[item["name"]]
    time_challenge["observedJsonPaths"] = sorted(challenge_keys.values())

    accelerator = by_name["AcceleratorProject"]
    field("AcceleratorProject", "statusInt")["wire"]["key"] = "status"
    field("AcceleratorProject", "voteBreakdown")["wire"]["key"] = "votes"
    accelerator["wireNotes"] = (
        "Project exposes status and votes directly; Phase nests its phase fields "
        "under phase and exposes votes beside that object."
    )

    by_name["SwapAssetList"]["wireRoot"] = "object-map"
    by_name["SwapLegacyPillarList"]["wireRoot"] = "array"
    by_name["SwapAssetEntry"]["observedJsonPaths"] = [
        "keyIdHash", "qsr", "znn"
    ]
    return result


def inventory(source_root: Path) -> dict[str, Any]:
    return {
        "format": "znn-typescript-sdk-inventory/1",
        "rpc": extract_rpc(source_root),
        "embeddedAbi": extract_embedded_abi(source_root),
        "modelInventory": extract_models(source_root),
        "builders": extract_builders(source_root),
    }


def _neutral_type(source_type: str) -> str:
    compact = source_type.replace(" ", "")
    without_null = compact.replace("|null", "")
    if without_null in {"number"}:
        return "integer"
    if without_null in {"string"}:
        return "string"
    if without_null in {"boolean"}:
        return "boolean"
    if without_null in {"bigint", "BigNumberish"}:
        return "decimal-string"
    if without_null in {"Address", "Hash", "TokenStandard"}:
        return without_null
    if without_null.endswith("[]") or without_null.startswith("Array<"):
        return "array"
    if without_null in {"void"}:
        return "null"
    return without_null or "unknown"


def normalized_rpc_methods(extracted_rpc: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert the reference API inventory into the language-neutral RPC form."""
    defaults: dict[str, Any] = {
        "RPC_MAX_PAGE_SIZE": 1024,
        "MEMORY_POOL_PAGE_SIZE": 50,
    }
    methods: list[dict[str, Any]] = []
    for item in extracted_rpc:
        # This convenience endpoint exists only in the pinned TypeScript SDK.
        # It is absent from the canonical node and both independent SDKs.
        if item["wireMethod"] == "stats.extraData":
            continue
        params: list[dict[str, Any]] = []
        for param in item["params"]:
            source_type = param.get("sourceType", "any")
            converted: dict[str, Any] = {
                "name": param.get("name", "params"),
                "type": _neutral_type(source_type),
                "required": param.get("required", True),
            }
            if "sourceDefault" in param:
                raw_default = param["sourceDefault"]
                converted["default"] = defaults.get(raw_default, int(raw_default) if raw_default.isdigit() else raw_default)
            params.append(converted)
        result_source = item["resultSourceType"]
        compact_result = result_source.replace(" ", "")
        result = {
            "type": _neutral_type(result_source),
            "nullable": compact_result.endswith("|null") or compact_result.startswith("null|"),
        }
        if "null" in compact_result and result["type"] == "array":
            result["elementNullable"] = True
        wire_method = item["wireMethod"]
        if wire_method == "ledger.subscribe":
            params = [
                {"name": "topic", "type": "string", "required": True},
                {"name": "filter", "type": "string", "required": False},
            ]
            result = {"type": "subscription-id", "nullable": False}
        elif wire_method == "ledger.publishRawTransaction":
            result = {
                "type": "null",
                "nullable": True,
                "sdkReturn": "published AccountBlockTemplate input"
            }
        methods.append({
            "id": f"rpc.{wire_method}",
            "sdkMethod": item["sdkMethod"],
            "wireMethod": wire_method,
            "transport": ["websocket"] if wire_method == "ledger.subscribe" else ["http", "websocket"],
            "params": params,
            "result": result,
        })
    return methods


def render_reference_specs(source_root: Path, destination: Path) -> None:
    """Generate reviewable snapshots; semantic rules remain hand-maintained."""
    extracted = inventory(source_root)
    methods = normalized_rpc_methods(extracted["rpc"])

    address_constants = {
        "Common": None,
        "Accelerator": "ACCELERATOR_ADDRESS",
        "Bridge": "BRIDGE_ADDRESS",
        "Htlc": "HTLC_ADDRESS",
        "Liquidity": "LIQUIDITY_ADDRESS",
        "Pillar": "PILLAR_ADDRESS",
        "Plasma": "PLASMA_ADDRESS",
        "Sentinel": "SENTINEL_ADDRESS",
        "Spork": "SPORK_ADDRESS",
        "Stake": "STAKE_ADDRESS",
        "Swap": "SWAP_ADDRESS",
        "Token": "TOKEN_ADDRESS",
    }
    contracts = [
        {
            "name": item["name"],
            "addressConstant": address_constants[item["name"]],
            "kind": "mixin" if item["name"] == "Common" else "contract",
            "entries": item["entries"],
        }
        for item in extracted["embeddedAbi"]
    ]
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "rpc.json").write_text(
        json.dumps({
            "format": "znn-sdk-rpc/1",
            "parameterStyle": "positional",
            "methods": methods,
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    (destination / "embedded-abi.json").write_text(
        json.dumps({
            "format": "znn-sdk-embedded-abi/1",
            "wordSizeBytes": 32,
            "byteOrder": "big-endian",
            "contracts": contracts,
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    normative_model_inventory = normative_models(extracted["modelInventory"])
    (destination / "models.json").write_text(
        json.dumps({
            "format": "znn-sdk-models/1",
            "models": normative_model_inventory["models"],
            "enums": normative_model_inventory["enums"],
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    (destination / "builders.json").write_text(
        json.dumps({
            "format": "znn-sdk-builders/1",
            "builders": normative_builders(extracted["builders"]),
        }, indent=2) + "\n",
        encoding="utf-8",
    )


def audit_reference(source_root: Path) -> list[str]:
    errors: list[str] = []
    extracted = inventory(source_root)
    specified_rpc = load_json(SPEC_DIR / "rpc.json").get("methods", [])
    specified_abi = load_json(SPEC_DIR / "embedded-abi.json").get("contracts", [])
    specified_models = load_json(SPEC_DIR / "models.json")
    specified_builders = load_json(SPEC_DIR / "builders.json").get("builders", [])

    normalized_rpc = normalized_rpc_methods(extracted["rpc"])
    actual_wire = {item["wireMethod"] for item in normalized_rpc}
    expected_wire = {item["wireMethod"] for item in specified_rpc}
    for name in sorted(expected_wire - actual_wire):
        errors.append(f"RPC specified but not found in source: {name}")
    for name in sorted(actual_wire - expected_wire):
        errors.append(f"RPC found in source but not specified: {name}")
    actual_rpc_by_wire = {item["wireMethod"]: item for item in normalized_rpc}
    expected_rpc_by_wire = {item["wireMethod"]: item for item in specified_rpc}
    for name in sorted(actual_wire & expected_wire):
        if actual_rpc_by_wire[name] != expected_rpc_by_wire[name]:
            errors.append(f"RPC definition differs from source: {name}")

    actual_contracts = {item["name"]: item["entries"] for item in extracted["embeddedAbi"]}
    expected_contracts = {item["name"]: item["entries"] for item in specified_abi}
    for name in sorted(expected_contracts.keys() - actual_contracts.keys()):
        errors.append(f"embedded ABI specified but not found in source: {name}")
    for name in sorted(actual_contracts.keys() - expected_contracts.keys()):
        errors.append(f"embedded ABI found in source but not specified: {name}")
    for name in sorted(actual_contracts.keys() & expected_contracts.keys()):
        if actual_contracts[name] != expected_contracts[name]:
            errors.append(f"embedded ABI differs from source: {name}")

    normalized_models = normative_models(extracted["modelInventory"])
    if normalized_models.get("models") != specified_models.get("models"):
        errors.append("normalized model definitions differ from source")
    if normalized_models.get("enums") != specified_models.get("enums"):
        errors.append("enum definitions differ from source")

    normalized_builders = normative_builders(extracted["builders"])
    if normalized_builders != specified_builders:
        errors.append("normalized builder definitions differ from source")

    package = load_json(source_root / "package.json")
    expected_version = load_json(SPEC_DIR / "znn-sdk.json")["source"]["packageVersion"]
    if package.get("version") != expected_version:
        errors.append(
            f"reference package version differs: expected {expected_version}, got {package.get('version')}"
        )
    return errors


def required_capabilities(spec: dict[str, Any], levels: list[str]) -> set[str]:
    definitions = spec["conformance"]["levels"]
    required: set[str] = set()
    visiting: set[str] = set()

    def visit(level: str) -> None:
        if level in visiting:
            raise SpecError(f"cyclic conformance level dependency: {level}")
        if level not in definitions:
            raise SpecError(f"unknown conformance level: {level}")
        visiting.add(level)
        for inherited in definitions[level].get("includes", []):
            visit(inherited)
        for capability in definitions[level].get("requires", []):
            definition = spec["requirements"].get(capability, {})
            members = definition.get("members", {})
            source = members.get("source")
            if source == "rpc":
                excluded = set(members.get("exclude", []))
                required.update(
                    method["id"]
                    for method in load_json(SPEC_DIR / "rpc.json")["methods"]
                    if method["id"] not in excluded
                )
            elif source == "models":
                excluded = set(members.get("exclude", []))
                required.update(
                    f"model.{model['name']}"
                    for model in load_json(SPEC_DIR / "models.json")["models"]
                    if f"model.{model['name']}" not in excluded
                )
            elif source == "builders":
                required.update(
                    builder["id"]
                    for builder in load_json(SPEC_DIR / "builders.json")["builders"]
                )
            elif source == "abi-functions":
                for contract in load_json(SPEC_DIR / "embedded-abi.json")["contracts"]:
                    for entry in contract["entries"]:
                        if entry["type"] != "function":
                            continue
                        signature = ",".join(item["type"] for item in entry["inputs"])
                        required.add(f"abi.{contract['name']}.{entry['name']}({signature})")
            else:
                required.add(capability)
        visiting.remove(level)

    for requested in levels:
        visit(requested)
    return required


def check_manifest(path: Path) -> list[str]:
    manifest = load_json(path)
    spec = load_json(SPEC_DIR / "znn-sdk.json")
    errors: list[str] = []
    require(manifest.get("format") == "znn-sdk-manifest/1",
            "manifest format must be znn-sdk-manifest/1", errors)
    levels = manifest.get("levels", [])
    require(isinstance(levels, list) and bool(levels),
            "manifest levels must be a non-empty array", errors)
    if errors:
        return errors
    required = required_capabilities(spec, levels)
    capabilities = manifest.get("capabilities", {})
    for capability in sorted(required):
        mapping = capabilities.get(capability)
        if mapping is None:
            errors.append(f"missing required capability: {capability}")
        elif not isinstance(mapping, dict) or not mapping.get("symbol"):
            errors.append(f"capability {capability}: mapping must contain symbol")
    known = set(spec["requirements"])
    known.update(method["id"] for method in load_json(SPEC_DIR / "rpc.json")["methods"])
    known.update(
        f"model.{model['name']}"
        for model in load_json(SPEC_DIR / "models.json")["models"]
    )
    known.update(
        builder["id"]
        for builder in load_json(SPEC_DIR / "builders.json")["builders"]
    )
    for contract in load_json(SPEC_DIR / "embedded-abi.json")["contracts"]:
        for entry in contract["entries"]:
            if entry["type"] == "function":
                signature = ",".join(item["type"] for item in entry["inputs"])
                known.add(f"abi.{contract['name']}.{entry['name']}({signature})")
    unknown = set(capabilities) - known
    for capability in sorted(unknown):
        errors.append(f"unknown capability: {capability}")
    return errors


def check_results(path: Path) -> list[str]:
    document = load_json(path)
    errors: list[str] = []
    require(document.get("format") == "znn-sdk-results/1",
            "results format must be znn-sdk-results/1", errors)
    actual_results = document.get("results", [])
    require(isinstance(actual_results, list), "results must be an array", errors)
    expected: dict[str, Any] = {}
    for vector_path in sorted(VECTOR_DIR.glob("*.json")):
        for case in load_json(vector_path).get("cases", []):
            expected[case["id"]] = case["expected"]
    seen: set[str] = set()
    for result in actual_results if isinstance(actual_results, list) else []:
        case_id = result.get("id")
        if case_id not in expected:
            errors.append(f"unknown vector result: {case_id}")
            continue
        seen.add(case_id)
        if "error" in result:
            errors.append(f"{case_id}: adapter error: {result['error']}")
        elif result.get("actual") != expected[case_id]:
            errors.append(
                f"{case_id}: expected {json.dumps(expected[case_id], sort_keys=True)}, "
                f"got {json.dumps(result.get('actual'), sort_keys=True)}"
            )
    if document.get("complete", False):
        for case_id in sorted(set(expected) - seen):
            errors.append(f"missing vector result: {case_id}")
    return errors


def report(errors: list[str], success: str) -> int:
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        print(f"failed with {len(errors)} error(s)", file=sys.stderr)
        return 1
    print(success)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate", help="validate the checked-in spec and vectors")
    inventory_parser = sub.add_parser("inventory", help="extract reference SDK inventory")
    inventory_parser.add_argument("source", type=Path)
    audit_parser = sub.add_parser("audit-reference", help="check reference source for spec drift")
    audit_parser.add_argument("source", type=Path)
    snapshot_parser = sub.add_parser(
        "snapshot-reference", help="regenerate RPC and embedded ABI snapshots for review"
    )
    snapshot_parser.add_argument("source", type=Path)
    snapshot_parser.add_argument("--output", type=Path, default=SPEC_DIR)
    manifest_parser = sub.add_parser("check-manifest", help="check a target SDK manifest")
    manifest_parser.add_argument("manifest", type=Path)
    results_parser = sub.add_parser("check-results", help="compare adapter results to vectors")
    results_parser.add_argument("results", type=Path)
    args = parser.parse_args(argv)

    try:
        if args.command == "validate":
            return report(validate_repository(), "spec and vectors are valid")
        if args.command == "inventory":
            print(json.dumps(inventory(args.source.resolve()), indent=2))
            return 0
        if args.command == "audit-reference":
            return report(audit_reference(args.source.resolve()), "reference source matches spec inventory")
        if args.command == "snapshot-reference":
            render_reference_specs(args.source.resolve(), args.output.resolve())
            print(f"wrote reference snapshots to {args.output.resolve()}")
            return 0
        if args.command == "check-manifest":
            return report(check_manifest(args.manifest), "target manifest satisfies claimed levels")
        if args.command == "check-results":
            return report(check_results(args.results), "all submitted vector results match")
    except SpecError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
