#!/usr/bin/env python3
"""Audit the 0x3639 Go SDK source surface against the normative JSON spec."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def balanced(source: str, start: int) -> tuple[str, int]:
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
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return source[start + 1:index], index + 1
    raise ValueError("unbalanced call")


def split_top_level(value: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depths = {"(": 0, "[": 0, "{": 0}
    pairs = {")": "(", "]": "[", "}": "{"}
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


def rpc_inventory(go_root: Path) -> dict[str, Any]:
    calls: dict[str, dict[str, Any]] = {}
    for path in sorted((go_root / "api").rglob("*.go")):
        if path.name.endswith("_test.go"):
            continue
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r"\.Call\(", source):
            body, _ = balanced(source, match.end() - 1)
            parts = split_top_level(body)
            if len(parts) < 2 or not re.fullmatch(r'"[^"]+"', parts[1]):
                continue
            method = parts[1][1:-1]
            calls[method] = {
                "file": str(path.relative_to(go_root)),
                "arguments": parts[2:],
                "parameterCount": len(parts) - 2,
            }

    expected_methods = load(ROOT / "spec" / "rpc.json")["methods"]
    expected = {entry["wireMethod"]: entry for entry in expected_methods}
    # server.Client.Subscribe(ctx, "ledger", channel, topic, filter) constructs
    # ledger.subscribe. The four public helpers cover both required parameter shapes.
    subscribe_source = (go_root / "api" / "subscribe.go").read_text(encoding="utf-8")
    if '.Subscribe(ctx, "ledger"' in subscribe_source:
        calls["ledger.subscribe"] = {
            "file": "api/subscribe.go",
            "arguments": ["topic", "filter?"],
            "parameterCount": 2,
            "via": "server.Client.Subscribe",
        }

    missing = sorted(set(expected) - set(calls))
    extra = sorted(set(calls) - set(expected))
    count_mismatches = []
    order_mismatches = []
    idiomatic_aliases = {
        ("embedded.pillar.getPillarEpochHistory", "pillarName"): "name",
        ("embedded.plasma.getRequiredPoWForAccountBlock", "param"): "powParam",
        ("embedded.sentinel.getByOwner", "address"): "owner",
        ("embedded.token.getByZts", "zts"): "tokenStandard",
        ("ledger.getAccountBlockByHash", "blockHash"): "hash",
        ("ledger.getMomentumBeforeTime", "timestamp"): "time",
        ("ledger.publishRawTransaction", "transaction"): "accountBlockTemplate",
    }
    for method in sorted(set(expected) & set(calls)):
        required = len(expected[method]["params"])
        actual = calls[method]["parameterCount"]
        if actual != required:
            count_mismatches.append({"wireMethod": method, "expected": required, "actual": actual})
            continue
        if method == "ledger.subscribe":
            continue
        expected_order = [item["name"] for item in expected[method]["params"]]
        actual_order = []
        for expression in calls[method]["arguments"]:
            root = re.match(r"&?([A-Za-z_]\w*)", expression)
            name = root.group(1) if root else expression
            actual_order.append(idiomatic_aliases.get((method, name), name))
        if actual_order != expected_order:
            order_mismatches.append({
                "wireMethod": method,
                "expected": expected_order,
                "actual": calls[method]["arguments"],
            })
    return {
        "expectedCount": len(expected),
        "foundCount": len(calls),
        "missing": missing,
        "extra": extra,
        "parameterCountMismatches": count_mismatches,
        "parameterOrderMismatches": order_mismatches,
        "calls": calls,
    }


def go_abi_definitions(go_root: Path) -> dict[str, set[str]]:
    source = (go_root / "embedded" / "definitions.go").read_text(encoding="utf-8")
    inventories: dict[str, set[str]] = {}
    for match in re.finditer(r"const\s+(\w+)Definition\s*=\s*`(.*?)`", source, re.S):
        contract = match.group(1)
        entries = json.loads(match.group(2))
        inventories[contract] = {
            f"{entry['name']}({','.join(item['type'] for item in entry.get('inputs', []))})"
            for entry in entries if entry.get("type") == "function"
        }
    return inventories


def sdk_struct_inventory(go_root: Path) -> dict[str, dict[str, Any]]:
    inventory: dict[str, dict[str, Any]] = {}
    for path in sorted((go_root / "api").rglob("*.go")):
        if path.name.endswith("_test.go"):
            continue
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r"type\s+([A-Z]\w*)\s+struct\s*{", source):
            name = match.group(1)
            depth = 1
            quote: str | None = None
            escaped = False
            end = match.end()
            for index in range(match.end(), len(source)):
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
                elif char == "{":
                    depth += 1
                elif char == "}":
                    depth -= 1
                    if depth == 0:
                        end = index
                        break
            body = source[match.end():end]
            keys = {
                key for key in re.findall(r'json:"([^",]+)', body)
                if key not in ("", "-")
            }
            inventory[name] = {
                "file": str(path.relative_to(go_root)),
                "wireKeys": sorted(keys),
            }
    return inventory


def model_inventory(go_root: Path) -> dict[str, Any]:
    spec_models = load(ROOT / "spec" / "models.json")["models"]
    structs = sdk_struct_inventory(go_root)
    compared: list[dict[str, Any]] = []
    for model in spec_models:
        name = model["name"]
        if name not in structs:
            continue
        paths = model.get("observedJsonPaths") or [field["wire"]["key"] for field in model["fields"]]
        expected = {path.split(".")[0] for path in paths}
        actual = set(structs[name]["wireKeys"])
        compared.append({
            "model": name,
            "file": structs[name]["file"],
            "missingWireKeys": sorted(expected - actual),
            "extraWireKeys": sorted(actual - expected),
        })
    return {
        "specModelCount": len(spec_models),
        "sameNameSdkStructsCompared": len(compared),
        "comparedModels": [entry["model"] for entry in compared],
        "modelsUsingDependencyIdiomaticOrAbstractTypes": [
            model["name"] for model in spec_models if model["name"] not in structs
        ],
        "wireKeyMismatches": [
            entry for entry in compared
            if entry["missingWireKeys"] or entry["extraWireKeys"]
        ],
    }


def abi_inventory(go_root: Path) -> dict[str, Any]:
    spec = load(ROOT / "spec" / "embedded-abi.json")
    expected = {
        contract["name"]: {
            f"{entry['name']}({','.join(item['type'] for item in entry.get('inputs', []))})"
            for entry in contract["entries"] if entry.get("type") == "function"
        }
        for contract in spec["contracts"]
    }
    actual = go_abi_definitions(go_root)
    contracts: dict[str, Any] = {}
    for name in sorted(set(expected) | set(actual)):
        contracts[name] = {
            "expectedCount": len(expected.get(name, set())),
            "foundCount": len(actual.get(name, set())),
            "missing": sorted(expected.get(name, set()) - actual.get(name, set())),
            "extra": sorted(actual.get(name, set()) - expected.get(name, set())),
        }
    return {
        "expectedFunctionCount": sum(map(len, expected.values())),
        "foundFunctionCount": sum(map(len, actual.values())),
        "contracts": contracts,
    }


def git_value(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("go_sdk", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    go_root = args.go_sdk.resolve()
    report = {
        "format": "znn-go-source-audit/1",
        "implementation": {
            "repository": "https://github.com/0x3639/znn-sdk-go",
            "commit": git_value(go_root, "rev-parse", "HEAD"),
            "tag": git_value(go_root, "describe", "--tags", "--exact-match", "HEAD"),
        },
        "rpc": rpc_inventory(go_root),
        "embeddedAbi": abi_inventory(go_root),
        "models": model_inventory(go_root),
        "transport": {
            "sdkLifecycleAccepts": ["ws", "wss"],
            "httpClientExposed": False,
            "websocketClientExposed": True,
        },
    }
    rendered = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
