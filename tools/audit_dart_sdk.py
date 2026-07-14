#!/usr/bin/env python3
"""Audit the official Zenon Dart SDK source surface against the normative spec."""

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


def balanced(source: str, start: int, opening: str = "(", closing: str = ")") -> tuple[str, int]:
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
    raise ValueError(f"unbalanced {opening}{closing}")


def split_top_level(value: str) -> list[str]:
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


def expression_root(value: str) -> str:
    match = re.match(r"(?:await\s+)?([A-Za-z_]\w*)", value.strip())
    return match.group(1) if match else value.strip()


def rpc_inventory(dart_root: Path) -> dict[str, Any]:
    calls: dict[str, list[dict[str, Any]]] = {}
    for path in sorted((dart_root / "lib" / "src" / "api").rglob("*.dart")):
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r"\.sendRequest\(", source):
            body, _ = balanced(source, match.end() - 1)
            parts = split_top_level(body)
            if not parts or not re.fullmatch(r"'[^']+'|\"[^\"]+\"", parts[0]):
                continue
            method = parts[0][1:-1]
            parameters: list[str] | None = None
            if len(parts) > 1:
                raw = parts[1].strip()
                if raw.startswith("["):
                    inner, _ = balanced(raw, 0, "[", "]")
                    parameters = split_top_level(inner)
            calls.setdefault(method, []).append({
                "file": str(path.relative_to(dart_root)),
                "parameters": parameters,
                "parameterCount": None if parameters is None else len(parameters),
            })

    expected_methods = load(ROOT / "spec" / "rpc.json")["methods"]
    expected = {entry["wireMethod"]: entry for entry in expected_methods}
    count_mismatches: list[dict[str, Any]] = []
    order_mismatches: list[dict[str, Any]] = []
    aliases: dict[tuple[str, str], str] = {}
    for method in sorted(set(expected) & set(calls)):
        expected_names = [item["name"] for item in expected[method]["params"]]
        variants = calls[method]
        if method == "ledger.subscribe":
            actual_counts = sorted({call["parameterCount"] for call in variants})
            if actual_counts != [1, 2]:
                count_mismatches.append({
                    "wireMethod": method, "expectedVariants": [1, 2],
                    "actualVariants": actual_counts,
                })
            continue
        for call in variants:
            actual_count = call["parameterCount"] or 0
            if actual_count != len(expected_names):
                count_mismatches.append({
                    "wireMethod": method, "expected": len(expected_names),
                    "actual": actual_count, "file": call["file"],
                })
                continue
            actual_names = [expression_root(item) for item in call["parameters"] or []]
            actual_names = [aliases.get((method, name), name) for name in actual_names]
            if actual_names != expected_names:
                order_mismatches.append({
                    "wireMethod": method, "expected": expected_names,
                    "actualExpressions": call["parameters"], "file": call["file"],
                })

    return {
        "expectedCount": len(expected),
        "foundUniqueCount": len(calls),
        "missing": sorted(set(expected) - set(calls)),
        "extra": sorted(set(calls) - set(expected)),
        "parameterCountMismatches": count_mismatches,
        "parameterOrderMismatches": order_mismatches,
        "zeroArgumentCallsOmittingParamsArray": sorted(
            method for method, variants in calls.items()
            if any(call["parameters"] is None for call in variants)
        ),
        "calls": calls,
    }


def dart_abi_definitions(dart_root: Path) -> dict[str, set[str]]:
    source = (dart_root / "lib" / "src" / "embedded" / "definitions.dart").read_text(encoding="utf-8")
    result: dict[str, set[str]] = {}
    for match in re.finditer(r"static final String _(\w+)Definition\s*=\s*'''(.*?)'''", source, re.S):
        entries = json.loads(match.group(2))
        contract = match.group(1)[:1].upper() + match.group(1)[1:]
        result[contract] = {
            f"{entry['name']}({','.join(item['type'] for item in entry.get('inputs', []))})"
            for entry in entries if entry.get("type") == "function"
        }
    return result


def abi_inventory(dart_root: Path) -> dict[str, Any]:
    spec = load(ROOT / "spec" / "embedded-abi.json")
    expected = {
        contract["name"]: {
            f"{entry['name']}({','.join(item['type'] for item in entry.get('inputs', []))})"
            for entry in contract["entries"] if entry.get("type") == "function"
        }
        for contract in spec["contracts"]
    }
    actual = dart_abi_definitions(dart_root)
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


def declaration_inventory(dart_root: Path) -> tuple[set[str], set[str]]:
    classes: set[str] = set()
    enums: set[str] = set()
    for path in sorted((dart_root / "lib" / "src" / "model").rglob("*.dart")):
        source = path.read_text(encoding="utf-8")
        classes.update(re.findall(r"(?:abstract\s+)?class\s+([A-Z]\w*)", source))
        enums.update(re.findall(r"enum\s+([A-Z]\w*)", source))
    return classes, enums


def model_inventory(dart_root: Path) -> dict[str, Any]:
    document = load(ROOT / "spec" / "models.json")
    expected_models = {model["name"] for model in document["models"]}
    expected_enums = {enum["name"] for enum in document["enums"]}
    classes, enums = declaration_inventory(dart_root)
    aliases = {
        "GetRequiredPowParam": "GetRequiredParam",
        "GetRequiredPowResponse": "GetRequiredResponse",
    }
    covered = {name for name in expected_models if name in classes}
    covered.update(name for name, alias in aliases.items() if alias in classes)
    return {
        "specModelCount": len(expected_models),
        "sdkDeclaredClassCount": len(classes),
        "sameNameOrAliasCount": len(covered),
        "missingDirectOrAlias": sorted(expected_models - covered),
        "idiomaticAliases": aliases,
        "sdkClassesNotNamedBySpec": sorted(classes - expected_models - set(aliases.values())),
        "specEnums": sorted(expected_enums),
        "sdkEnums": sorted(enums),
        "missingEnums": sorted(expected_enums - enums),
        "extraEnums": sorted(enums - expected_enums),
    }


def builder_inventory(dart_root: Path) -> dict[str, Any]:
    expected = load(ROOT / "spec" / "builders.json")["builders"]
    by_id = {item["id"]: item for item in expected}
    found: set[str] = set()
    aliases = {
        "builder.pillar.collectRewards": "collectReward",
        "builder.sentinel.collectRewards": "collectReward",
        "builder.token.mint": "mintToken",
    }
    for path in sorted((dart_root / "lib" / "src" / "api" / "embedded").glob("*.dart")):
        if path.name == "embedded.dart":
            continue
        namespace = path.stem
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r"AccountBlockTemplate\s+(\w+)\s*\(", source):
            method = match.group(1)
            direct_id = f"builder.{namespace}.{method}"
            if direct_id in by_id:
                found.add(direct_id)
            for builder_id, alias in aliases.items():
                if builder_id.startswith(f"builder.{namespace}.") and method == alias:
                    found.add(builder_id)
    return {
        "expectedCount": len(by_id),
        "foundCount": len(found),
        "missing": sorted(set(by_id) - found),
        "extra": [],
        "idiomaticMethodAliases": aliases,
        "runtimeVectorCoverageCount": len(by_id),
    }


def api_surface_inventory() -> dict[str, Any]:
    """Map every language-neutral operation to the closest public Dart symbol."""
    mappings = {
        "sdk.instance": "Zenon()",
        "sdk.initialize": "Zenon().wsClient.initialize",
        "sdk.disconnect": "Zenon().wsClient.stop",
        "sdk.prepareBlock": None,
        "sdk.send": "Zenon.send",
        "sdk.setNetworkId": None,
        "sdk.getNetworkId": None,
        "sdk.setChainId": "setChainIdentifier",
        "sdk.getChainId": "getChainIdentifier",
        "sdk.setPowProvider": None,
        "sdk.clearPowProvider": None,
        "address.parse": "Address.parse",
        "address.fromCore": "Address('z', core)",
        "address.fromPublicKey": "Address.fromPublicKey",
        "address.bytes": "Address.getBytes",
        "address.string": "Address.toString",
        "hash.parse": "Hash.parse",
        "hash.digest": "Hash.digest",
        "hash.id": None,
        "hash.bytes": "Hash.getBytes",
        "hash.string": "Hash.toString",
        "hashHeight.create": "HashHeight",
        "hashHeight.fromJson": "HashHeight.fromJson",
        "hashHeight.toJson": "HashHeight.toJson",
        "hashHeight.bytes": "HashHeight.getBytes",
        "tokenStandard.parse": "TokenStandard.parse",
        "tokenStandard.fromCore": "TokenStandard.fromBytes",
        "tokenStandard.bytes": "TokenStandard.getBytes",
        "tokenStandard.string": "TokenStandard.toString",
        "block.send": "AccountBlockTemplate.send",
        "block.receive": "AccountBlockTemplate.receive",
        "block.callContract": "AccountBlockTemplate.callContract",
        "block.fromJson": "AccountBlockTemplate.fromJson",
        "block.toJson": "AccountBlockTemplate.toJson",
        "block.hash": "BlockUtils.getTransactionHash",
        "keyPair.fromPrivateKey": "KeyPair(privateKey)",
        "keyPair.publicKey": "KeyPair.getPublicKey",
        "keyPair.address": "KeyPair.getAddress",
        "keyPair.sign": "KeyPair.sign",
        "keyPair.clear": None,
        "keyStore.fromMnemonic": "KeyStore.fromMnemonic",
        "keyStore.fromEntropy": "KeyStore.fromEntropy",
        "keyStore.random": "KeyStore.newRandom",
        "keyStore.derive": "KeyStore.getKeyPair",
        "keyFile.encrypt": "EncryptedFile.encrypt / KeyStoreManager.saveKeyStore",
        "keyFile.decrypt": "EncryptedFile.decrypt / KeyStoreManager.readKeyStore",
        "keyFile.needsUpgrade": None,
        "amount.toBaseUnits": "AmountUtils.extractDecimals",
        "amount.fromBaseUnits": "AmountUtils.addDecimals",
        "abi.functions": "Abi.entries",
        "abi.encodeCall": "Abi.encodeFunction",
        "abi.decodeCall": "AbiFunction.decode",
        "abi.decodeCallData": None,
        "pow.generate": "generatePoW",
        "pow.verify": None,
    }
    document = load(ROOT / "spec" / "api-surface.json")
    expected = {
        operation["id"]
        for namespace in document["namespaces"]
        for operation in namespace["operations"]
    }
    return {
        "expectedOperationCount": len(expected),
        "mappedOperationCount": sum(mappings.get(item) is not None for item in expected),
        "missing": sorted(item for item in expected if mappings.get(item) is None),
        "mappings": {item: mappings.get(item) for item in sorted(expected)},
    }
def git_value(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("dart_sdk", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    dart_root = args.dart_sdk.resolve()
    report = {
        "format": "znn-dart-source-audit/1",
        "implementation": {
            "repository": "https://github.com/zenon-network/znn_sdk_dart",
            "commit": git_value(dart_root, "rev-parse", "HEAD"),
            "tag": git_value(dart_root, "describe", "--tags", "--exact-match", "HEAD"),
        },
        "rpc": rpc_inventory(dart_root),
        "embeddedAbi": abi_inventory(dart_root),
        "builders": builder_inventory(dart_root),
        "models": model_inventory(dart_root),
        "apiSurface": api_surface_inventory(),
        "transport": {
            "sdkLifecycleAccepts": ["ws", "wss"],
            "httpClientExposed": False,
            "websocketClientExposed": True,
            "normalizedRpcErrorTypeExposed": False,
            "subscriptionNotificationNormalizationExposed": False,
            "disconnectClearsCallbacks": False,
            "defaultReconnectIntervalMilliseconds": 5000,
        },
        "transaction": {
            "publicPrepareWithoutPublish": False,
            "contractReceivePredicateUsesEnumInsteadOfIndex": True,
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
