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


def validate_repository() -> list[str]:
    errors: list[str] = []
    spec = load_json(SPEC_DIR / "znn-sdk.json")
    rpc = load_json(SPEC_DIR / "rpc.json")
    abi = load_json(SPEC_DIR / "embedded-abi.json")

    for key in ("specVersion", "source", "conformance", "wire", "requirements"):
        require(key in spec, f"spec/znn-sdk.json: missing {key}", errors)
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
    for contract in contracts:
        require(bool(contract.get("name")), "embedded ABI contract missing name", errors)
        require("addressConstant" in contract,
                f"embedded ABI {contract.get('name')}: missing addressConstant", errors)
        entries = contract.get("entries")
        require(isinstance(entries, list),
                f"embedded ABI {contract.get('name')}: entries must be an array", errors)

    known_vector_ids: list[str] = []
    for path in sorted(VECTOR_DIR.glob("*.json")):
        vector_file = load_json(path)
        require(vector_file.get("format") == "znn-sdk-vectors/1",
                f"{path}: unsupported vector format", errors)
        for case in vector_file.get("cases", []):
            case_id = case.get("id", "")
            require(bool(case_id), f"{path}: vector missing id", errors)
            known_vector_ids.append(case_id)
    for repeated in duplicates(known_vector_ids):
        errors.append(f"duplicate vector id: {repeated}")

    declared = set(spec.get("requirements", {}).keys())
    for level, data in spec.get("conformance", {}).get("levels", {}).items():
        for capability in data.get("requires", []):
            require(capability in declared,
                    f"conformance level {level}: unknown requirement {capability}", errors)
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


def inventory(source_root: Path) -> dict[str, Any]:
    return {
        "format": "znn-typescript-sdk-inventory/1",
        "rpc": extract_rpc(source_root),
        "embeddedAbi": extract_embedded_abi(source_root),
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


def render_reference_specs(source_root: Path, destination: Path) -> None:
    """Generate reviewable snapshots; semantic rules remain hand-maintained."""
    extracted = inventory(source_root)
    defaults: dict[str, Any] = {
        "RPC_MAX_PAGE_SIZE": 1024,
        "MEMORY_POOL_PAGE_SIZE": 50,
    }
    methods: list[dict[str, Any]] = []
    for item in extracted["rpc"]:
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
        elif wire_method == "stats.extraData":
            result = {
                "type": "json-string",
                "nullable": False,
                "sdkReturn": "ExtraData"
            }
        methods.append({
            "id": f"rpc.{wire_method}",
            "sdkMethod": item["sdkMethod"],
            "wireMethod": wire_method,
            "transport": ["websocket"] if wire_method == "ledger.subscribe" else ["http", "websocket"],
            "params": params,
            "result": result,
        })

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


def audit_reference(source_root: Path) -> list[str]:
    errors: list[str] = []
    extracted = inventory(source_root)
    specified_rpc = load_json(SPEC_DIR / "rpc.json").get("methods", [])
    specified_abi = load_json(SPEC_DIR / "embedded-abi.json").get("contracts", [])

    actual_wire = {item["wireMethod"] for item in extracted["rpc"]}
    expected_wire = {item["wireMethod"] for item in specified_rpc}
    for name in sorted(expected_wire - actual_wire):
        errors.append(f"RPC specified but not found in source: {name}")
    for name in sorted(actual_wire - expected_wire):
        errors.append(f"RPC found in source but not specified: {name}")

    actual_contracts = {item["name"]: item["entries"] for item in extracted["embeddedAbi"]}
    expected_contracts = {item["name"]: item["entries"] for item in specified_abi}
    for name in sorted(expected_contracts.keys() - actual_contracts.keys()):
        errors.append(f"embedded ABI specified but not found in source: {name}")
    for name in sorted(actual_contracts.keys() - expected_contracts.keys()):
        errors.append(f"embedded ABI found in source but not specified: {name}")
    for name in sorted(actual_contracts.keys() & expected_contracts.keys()):
        if actual_contracts[name] != expected_contracts[name]:
            errors.append(f"embedded ABI differs from source: {name}")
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
            if members.get("source") == "rpc":
                excluded = set(members.get("exclude", []))
                required.update(
                    method["id"]
                    for method in load_json(SPEC_DIR / "rpc.json")["methods"]
                    if method["id"] not in excluded
                )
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
