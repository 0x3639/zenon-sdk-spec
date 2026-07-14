#!/usr/bin/env python3
"""Generate complete, pinned provenance for every normative Zenon spec claim."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "spec"


def load(name: str) -> Any:
    return json.loads((SPEC / name).read_text(encoding="utf-8"))


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True).strip()


def source_line(root: Path, relative: str, pattern: str) -> int:
    path = root / relative
    source = path.read_text(encoding="utf-8")
    match = re.search(pattern, source, re.M)
    if not match:
        raise ValueError(f"evidence pattern not found: {relative}: {pattern}")
    return source.count("\n", 0, match.start()) + 1


def local_evidence(source: str, root: Path, relative: str, pattern: str, symbol: str) -> dict[str, Any]:
    return {
        "source": source,
        "path": relative,
        "line": source_line(root, relative, pattern),
        "symbol": symbol,
    }


def spec_evidence(relative: str, pointer: str) -> dict[str, Any]:
    return {"source": "spec-policy", "path": relative, "jsonPointer": pointer}


def standard_evidence(name: str, reference: str, vectors: Iterable[str] = ()) -> dict[str, Any]:
    result: dict[str, Any] = {"source": "external-standard", "standard": name, "reference": reference}
    selected = sorted(vectors)
    if selected:
        result["vectors"] = selected
    return result


def lower_first(value: str) -> str:
    return value[:1].lower() + value[1:]


def upper_first(value: str) -> str:
    return value[:1].upper() + value[1:]


def rpc_evidence(node: Path, wire: str) -> dict[str, Any]:
    namespace, method = wire.rsplit(".", 1)
    go_method = upper_first(method)
    if wire == "ledger.subscribe":
        return local_evidence(
            "go-zenon", node, "rpc/server/subscription.go",
            r"func \(.*\) CreateSubscription\(", "CreateSubscription",
        )
    if namespace == "ledger":
        relative = "rpc/api/ledger.go"
    elif namespace == "stats":
        relative = "rpc/api/stats.go"
    elif namespace.startswith("embedded."):
        relative = f"rpc/api/embedded/{namespace.split('.', 1)[1]}.go"
    else:
        raise ValueError(f"unknown RPC namespace: {wire}")
    return local_evidence(
        "go-zenon", node, relative,
        rf"func \([^\n]*\) {re.escape(go_method)}\(", go_method,
    )


MODEL_ALIASES: dict[str, tuple[str, str]] = {
    "AcceleratorProject": ("rpc/api/embedded/accelerator.go", "Project"),
    "AccountBlockTemplate": ("chain/nom/account_block.go", "AccountBlock"),
    "Address": ("common/types/address.go", "Address"),
    "BalanceInfoListItem": ("rpc/api/ledger_types.go", "BalanceInfo"),
    "BridgeInfo": ("vm/embedded/definition/bridge.go", "BridgeInfoVariable"),
    "BridgeNetworkInfo": ("vm/embedded/definition/bridge.go", "NetworkInfo"),
    "BridgeNetworkInfoList": ("rpc/api/embedded/bridge.go", "NetworkInfoList"),
    "GetRequiredPowParam": ("rpc/api/embedded/plasma.go", "GetRequiredParam"),
    "GetRequiredPowResponse": ("rpc/api/embedded/plasma.go", "GetRequiredResult"),
    "Hash": ("common/types/hash.go", "Hash"),
    "Model": ("rpc/api/ledger_types.go", "AccountInfo"),
    "OsInfo": ("rpc/api/stats.go", "OsInfoResponse"),
    "PillarEpochStats": ("rpc/api/embedded/pillar.go", "PillarStats"),
    "ProcessInfo": ("rpc/api/stats.go", "ProcessInfoResponse"),
    "SecurityInfo": ("vm/embedded/definition/common.go", "SecurityInfoVariable"),
    "SwapAssetList": ("rpc/api/embedded/swap.go", "GetAssets"),
    "SwapLegacyPillarList": ("rpc/api/embedded/swap.go", "GetLegacyPillars"),
    "SyncInfo": ("protocol/interfaces.go", "SyncInfo"),
    "TokenStandard": ("common/types/tokenstandard.go", "ZenonTokenStandard"),
    "UncollectedReward": ("vm/embedded/definition/common.go", "RewardDeposit"),
}


def go_struct_index(node: Path) -> dict[str, tuple[str, str]]:
    result: dict[str, tuple[str, str]] = {}
    roots = [node / "rpc", node / "vm" / "embedded" / "definition", node / "chain" / "nom", node / "common" / "types"]
    for base in roots:
        for path in sorted(base.rglob("*.go")):
            source = path.read_text(encoding="utf-8", errors="ignore")
            for match in re.finditer(r"type\s+([A-Z]\w*)\s+(?:struct\s*\{|\[[^\n]+)", source):
                result.setdefault(match.group(1), (str(path.relative_to(node)), match.group(1)))
    result.update(MODEL_ALIASES)
    return result


def model_evidence(node: Path, index: dict[str, tuple[str, str]], name: str) -> dict[str, Any]:
    relative, symbol = index[name]
    if symbol in {"GetAssets", "GetLegacyPillars"}:
        pattern = rf"func \([^\n]*\) {symbol}\("
    else:
        pattern = rf"type\s+{re.escape(symbol)}\s+"
    return local_evidence("go-zenon", node, relative, pattern, symbol)


ABI_FILES = {
    "Accelerator": "accelerator.go", "Bridge": "bridge.go", "Common": "common.go",
    "Htlc": "htlc.go", "Liquidity": "liquidity.go", "Pillar": "pillars.go",
    "Plasma": "plasma.go", "Sentinel": "sentinel.go", "Spork": "spork.go",
    "Stake": "stake.go", "Swap": "swap.go", "Token": "token.go",
}


def abi_evidence(node: Path, contract: str, function: str) -> dict[str, Any]:
    relative = f"vm/embedded/definition/{ABI_FILES[contract]}"
    return local_evidence(
        "go-zenon", node, relative,
        rf'"name"\s*:\s*"{re.escape(function)}"', function,
    )


def builder_evidence(node: Path, builder: dict[str, Any]) -> list[dict[str, Any]]:
    result = [abi_evidence(node, builder["abiContract"], builder["abiFunction"])]
    implementation_file = builder["contract"].lower()
    if implementation_file == "accelerator":
        implementation_file = "accelerator"
    relative = f"vm/embedded/implementation/{implementation_file}.go"
    path = node / relative
    if path.exists():
        source = path.read_text(encoding="utf-8")
        function = builder["abiFunction"]
        patterns = [
            rf"type\s+{re.escape(function)}Method\s+struct",
            rf"{re.escape(function)}MethodName",
            rf"{re.escape(function)}",
        ]
        for pattern in patterns:
            if re.search(pattern, source):
                result.append(local_evidence("go-zenon", node, relative, pattern, function))
                break
    return result


def node_domain_evidence(node: Path, domain: str) -> dict[str, Any]:
    """Return a concrete canonical-node anchor for a protocol-facing domain."""
    anchors = {
        "address": ("common/types/address.go", r"func ParseAddress\(", "ParseAddress"),
        "hash": ("common/types/hash.go", r"type Hash\s+", "Hash"),
        "hash-height": ("common/types/hash_height.go", r"func \(b \*HashHeight\) Bytes\(", "HashHeight.Bytes"),
        "token-standard": ("common/types/tokenstandard.go", r"func ParseZTS\(", "ParseZTS"),
        "block": ("chain/nom/account_block.go", r"func \(ab \*AccountBlock\) ComputeHash\(", "AccountBlock.ComputeHash"),
        "block-json": ("chain/nom/account_block.go", r"func \(ab \*AccountBlock\) MarshalJSON\(", "AccountBlock.MarshalJSON"),
        "abi": ("vm/abi/abi.go", r"func \(abi ABIContract\) PackMethod\(", "ABIContract.PackMethod"),
        "abi-types": ("vm/abi/type.go", r"func NewType\(", "NewType"),
        "pow": ("pow/pow.go", r"func CheckPoWNonce\(", "CheckPoWNonce"),
        "rpc": ("rpc/server/json.go", r"type jsonrpcMessage struct", "jsonrpcMessage"),
        "http": ("rpc/server/http.go", r"func \(s \*Server\) ServeHTTP\(", "Server.ServeHTTP"),
        "websocket": ("rpc/server/websocket.go", r"func \(s \*Server\) WebsocketHandler\(", "Server.WebsocketHandler"),
        "subscription": ("rpc/api/subscribe/api.go", r"func \(s \*Api\) subscribe\(", "Api.subscribe"),
        "pagination": ("rpc/api/utils.go", r"RpcMaxPageSize\s+=", "RpcMaxPageSize"),
        "publish": ("rpc/api/ledger.go", r"func \(l \*LedgerApi\) PublishRawTransaction\(", "PublishRawTransaction"),
        "receive": ("verifier/account_block.go", r"func \(abv \*accountBlockVerifier\) blockType\(", "accountBlockVerifier.blockType"),
        "constants": ("vm/constants/embedded.go", r"Decimals\s+=", "embedded constants"),
    }
    relative, pattern, symbol = anchors[domain]
    return local_evidence("go-zenon", node, relative, pattern, symbol)


def requirement_evidence(node: Path, capability: str, classification: str) -> list[dict[str, Any]]:
    if classification == "sdk-policy":
        return [spec_evidence("spec/profiles.json", f"/requirements/{capability.replace('~', '~0').replace('/', '~1')}")]
    if classification == "standard-proven":
        if capability.startswith("wallet"):
            return [standard_evidence("BIP-39", "https://github.com/bitcoin/bips/blob/master/bip-0039.mediawiki")]
        return [standard_evidence("FIPS 202 SHA3-256", "https://doi.org/10.6028/NIST.FIPS.202")]
    domain = {
        "primitive.address": "address", "primitive.hash-height": "hash-height",
        "primitive.token-standard": "token-standard", "serialization.json": "block-json",
        "transport.http": "http", "transport.websocket": "websocket", "model.wire": "block-json",
        "rpc.read": "rpc", "embedded.abi": "abi", "embedded.builders": "abi",
        "transaction.blocks": "block", "transaction.hashing": "block", "transaction.signing": "block",
        "pow.generate": "pow", "rpc.ledger.publishRawTransaction": "publish",
        "rpc.ledger.subscribe": "subscription",
    }.get(capability)
    evidence = [node_domain_evidence(node, domain)] if domain else []
    if classification == "cross-checked":
        if capability == "transaction.signing":
            evidence.append(standard_evidence("Ed25519 (RFC 8032)", "https://www.rfc-editor.org/rfc/rfc8032"))
        elif capability == "wallet.derivation":
            evidence.extend([
                standard_evidence("BIP-44", "https://github.com/bitcoin/bips/blob/master/bip-0044.mediawiki"),
                spec_evidence("spec/protocol.json", "/wallet"),
            ])
        elif capability == "wallet.keyfile":
            evidence.extend([
                standard_evidence("Argon2id (RFC 9106)", "https://www.rfc-editor.org/rfc/rfc9106"),
                spec_evidence("spec/protocol.json", "/keyFile"),
            ])
        else:
            evidence.append(spec_evidence("spec/profiles.json", f"/requirements/{capability}"))
    return evidence


def api_evidence(node: Path, operation: str, classification: str) -> list[dict[str, Any]]:
    if classification == "sdk-policy":
        return [spec_evidence("spec/profiles.json", f"/operations/{operation}")]
    if classification == "standard-proven":
        if operation.startswith("hash."):
            return [standard_evidence("FIPS 202 SHA3-256", "https://doi.org/10.6028/NIST.FIPS.202")]
        if operation.startswith("keyPair."):
            return [standard_evidence("Ed25519 (RFC 8032)", "https://www.rfc-editor.org/rfc/rfc8032")]
        return [standard_evidence("BIP-39", "https://github.com/bitcoin/bips/blob/master/bip-0039.mediawiki")]
    prefix_domains = {
        "address": "address", "hash": "hash", "hashHeight": "hash-height",
        "tokenStandard": "token-standard", "block": "block", "abi": "abi", "pow": "pow",
        "keyPair": "address",
    }
    domain = prefix_domains.get(operation.split(".", 1)[0])
    evidence = [node_domain_evidence(node, domain)] if domain else []
    if classification == "cross-checked":
        evidence.append(spec_evidence("spec/profiles.json", f"/operations/{operation}"))
        if operation.startswith("keyStore."):
            evidence.append(standard_evidence("SLIP-0010", "https://github.com/satoshilabs/slips/blob/master/slip-0010.md"))
        elif operation.startswith("keyFile."):
            evidence.append(standard_evidence("Argon2id (RFC 9106)", "https://www.rfc-editor.org/rfc/rfc9106"))
    return evidence


def leaf_claims(prefix: str, value: Any) -> list[str]:
    if isinstance(value, dict):
        result: list[str] = []
        for key, child in value.items():
            result.extend(leaf_claims(f"{prefix}.{key}" if prefix else key, child))
        return result
    return [prefix]


def root_claim_class(item_id: str, node: Path, ts: Path, dart: Path) -> tuple[str, str, list[dict[str, Any]]]:
    if item_id.startswith("root.wallet."):
        if any(token in item_id for token in ("mnemonic", "seed")):
            return "standard-proven", "interoperability", [standard_evidence("BIP-39", "https://github.com/bitcoin/bips/blob/master/bip-0039.mediawiki")]
        if "keyDerivation" in item_id:
            return "standard-proven", "interoperability", [standard_evidence("SLIP-0010", "https://github.com/satoshilabs/slips/blob/master/slip-0010.md")]
        if "accountPath" in item_id:
            return "cross-checked", "interoperability", [
                local_evidence("typescript-sdk", ts, "src/wallet/derivation.ts", r"derivationPath", "Derivation.derivationPath"),
                local_evidence("dart-sdk", dart, "lib/src/wallet/derivation.dart", r"derivationPath", "Derivation.derivationPath"),
            ]
        return "cross-checked", "interoperability", [
            spec_evidence("spec/znn-sdk.json", "/wallet"),
            standard_evidence("Ed25519 (RFC 8032)", "https://www.rfc-editor.org/rfc/rfc8032"),
        ]
    if item_id.startswith("root.abi."):
        if item_id.startswith("root.abi.validation."):
            return "sdk-policy", "sdk-policy", [spec_evidence("spec/znn-sdk.json", "/abi/validation")]
        return "node-proven", "protocol", [node_domain_evidence(node, "abi-types")]
    if item_id.startswith("root.accountBlock."):
        return "node-proven", "protocol", [node_domain_evidence(node, "block")]
    if item_id.startswith("root.primitives.Hash.digest"):
        return "standard-proven", "protocol", [standard_evidence("FIPS 202 SHA3-256", "https://doi.org/10.6028/NIST.FIPS.202")]
    if item_id.startswith("root.primitives."):
        primitive = item_id.split(".", 2)[2].split(".", 1)[0]
        domain = {"Address": "address", "Hash": "hash", "TokenStandard": "token-standard", "HashHeight": "hash-height"}[primitive]
        return "node-proven", "protocol", [node_domain_evidence(node, domain)]
    if item_id.startswith("root.wire.rpc"):
        if "websocket" in item_id.lower():
            return "node-proven", "protocol", [node_domain_evidence(node, "websocket")]
        return "node-proven", "protocol", [node_domain_evidence(node, "rpc")]
    if item_id.startswith("root.wire.binary") or item_id.startswith("root.wire.integers"):
        return "node-proven", "protocol", [node_domain_evidence(node, "block-json")]
    if item_id.startswith("root.constants"):
        if item_id == "root.constants.powBasePath":
            return "sdk-policy", "sdk-policy", [spec_evidence("spec/znn-sdk.json", "/constants/powBasePath")]
        if item_id.startswith("root.constants.addresses"):
            return "node-proven", "protocol", [node_domain_evidence(node, "address")]
        if item_id.startswith("root.constants.tokenStandards"):
            return "node-proven", "protocol", [node_domain_evidence(node, "token-standard")]
        if item_id.startswith("root.constants.blockTypes"):
            return "node-proven", "protocol", [local_evidence("go-zenon", node, "chain/nom/account_block.go", r"BlockTypeGenesisReceive\s+=", "block type constants")]
        if item_id == "root.constants.rpcMaxPageSize":
            return "node-proven", "protocol", [node_domain_evidence(node, "pagination")]
        if item_id == "root.constants.memoryPoolPageSize":
            return "node-proven", "protocol", [local_evidence("go-zenon", node, "rpc/api/ledger.go", r"unreceivedMaxPageSize\s+=", "unreceivedMaxPageSize")]
        if item_id in {"root.constants.networkId", "root.constants.chainId"}:
            return "node-proven", "protocol", [local_evidence("go-zenon", node, "chain/genesis/embedded_genesis_string.go", r'"ChainIdentifier": 1', "Alphanet ChainIdentifier")]
        if item_id == "root.constants.emptyHash":
            return "node-proven", "protocol", [local_evidence("go-zenon", node, "common/types/hash.go", r"ZeroHash\s*=\s*Hash", "ZeroHash")]
        return "node-proven", "protocol", [node_domain_evidence(node, "constants")]
    raise ValueError(f"unclassified root claim: {item_id}")


def protocol_claim_class(item_id: str, node: Path, ts: Path, dart: Path) -> tuple[str, str, list[dict[str, Any]]]:
    if item_id.startswith("protocol.keyFile"):
        standards = []
        if any(token in item_id for token in ("argon", "kdf")):
            standards.append(standard_evidence("Argon2id (RFC 9106)", "https://www.rfc-editor.org/rfc/rfc9106"))
        if any(token in item_id for token in ("cipher", "aes", "nonce", "authentication")):
            standards.append(standard_evidence("AES-GCM (NIST SP 800-38D)", "https://doi.org/10.6028/NIST.SP.800-38D"))
        evidence = standards or [spec_evidence("spec/protocol.json", "/keyFile")]
        evidence.extend([
            local_evidence("typescript-sdk", ts, "src/wallet/keyFile.ts", r"class KeyFile", "KeyFile"),
            local_evidence("dart-sdk", dart, "lib/src/wallet/encryptedfile.dart", r"class EncryptedFile", "EncryptedFile"),
        ])
        return "cross-checked", "interoperability", evidence
    if item_id.startswith("protocol.transport"):
        if any(token in item_id for token in ("reconnectDefaults", "disconnect")):
            return "sdk-policy", "sdk-policy", [spec_evidence("spec/protocol.json", "/transport/subscriptions")]
        domain = "subscription" if "subscription" in item_id.lower() else "rpc"
        return "node-proven", "protocol", [node_domain_evidence(node, domain)]
    if item_id.startswith("protocol.hashing"):
        return "standard-proven", "protocol", [standard_evidence("FIPS 202 SHA3-256", "https://doi.org/10.6028/NIST.FIPS.202")]
    if item_id.startswith("protocol.proofOfWork") or item_id.startswith("protocol.accountBlockPreparation"):
        domain = "pow" if item_id.startswith("protocol.proofOfWork") else "block"
        return "node-proven", "protocol", [node_domain_evidence(node, domain)]
    if item_id == "protocol.byteOrder":
        return "node-proven", "protocol", [node_domain_evidence(node, "block")]
    raise ValueError(f"unclassified protocol claim: {item_id}")


def generate(node: Path, ts: Path, dart: Path) -> dict[str, Any]:
    root_spec = load("znn-sdk.json")
    profiles = load("profiles.json")
    rpc = load("rpc.json")
    models = load("models.json")
    abi = load("embedded-abi.json")
    builders = load("builders.json")
    protocol = load("protocol.json")
    api = load("api-surface.json")
    model_index = go_struct_index(node)

    items: list[dict[str, Any]] = []

    def add(item_id: str, classification: str, profile: str, evidence: list[dict[str, Any]], note: str | None = None) -> None:
        item = {"id": item_id, "classification": classification, "profile": profile, "evidence": evidence}
        if note:
            item["note"] = note
        items.append(item)

    for capability, profile in sorted(profiles["requirements"].items()):
        classification = profile["authority"].replace("mixed", "cross-checked")
        add(f"requirement.{capability}", classification, profile["profile"], requirement_evidence(node, capability, classification), profile.get("note"))

    for operation, profile in sorted(profiles["operations"].items()):
        classification = profile["authority"].replace("mixed", "cross-checked")
        add(f"api.{operation}", classification, profile["profile"], api_evidence(node, operation, classification), profile.get("note"))

    for method in rpc["methods"]:
        add(method["id"], "node-proven", "protocol", [rpc_evidence(node, method["wireMethod"])])

    for model in models["models"]:
        node_ev = model_evidence(node, model_index, model["name"])
        add(f"model.{model['name']}", "node-proven", "protocol", [node_ev])
        for field in model["fields"]:
            add(f"model.{model['name']}.{field['name']}", "node-proven", "protocol", [node_ev])

    enum_node = {
        "AcceleratorProjectStatus": ("vm/embedded/definition/accelerator.go", "VotingStatus"),
        "AcceleratorProjectVote": ("vm/embedded/definition/common.go", "VoteYes"),
        "BlockTypeEnum": ("chain/nom/account_block.go", "BlockTypeGenesisReceive"),
        "ReceiveBlockTypeEnum": ("chain/nom/account_block.go", "BlockTypeGenesisReceive"),
        "SendBlockTypeEnum": ("chain/nom/account_block.go", "BlockTypeUserSend"),
        "SyncState": ("protocol/interfaces.go", "SyncState"),
    }
    for enum in models["enums"]:
        relative, symbol = enum_node[enum["name"]]
        add(f"enum.{enum['name']}", "node-proven", "protocol", [local_evidence("go-zenon", node, relative, re.escape(symbol), symbol)])

    for contract in abi["contracts"]:
        for entry in contract["entries"]:
            if entry["type"] != "function":
                continue
            signature = f"{entry['name']}({','.join(item['type'] for item in entry.get('inputs', []))})"
            add(f"abi.{contract['name']}.{signature}", "node-proven", "protocol", [abi_evidence(node, contract["name"], entry["name"])])

    for builder in builders["builders"]:
        add(builder["id"], "node-proven", "protocol", builder_evidence(node, builder))

    for item_id in leaf_claims("root", {
        "wire": root_spec["wire"], "primitives": root_spec["primitives"],
        "constants": root_spec["constants"], "abi": root_spec["abi"],
        "wallet": root_spec["wallet"], "accountBlock": root_spec["accountBlock"],
    }):
        classification, profile, evidence = root_claim_class(item_id, node, ts, dart)
        add(item_id, classification, profile, evidence)

    for item_id in leaf_claims("protocol", {key: value for key, value in protocol.items() if key != "format"}):
        classification, profile, evidence = protocol_claim_class(item_id, node, ts, dart)
        add(item_id, classification, profile, evidence)

    for behavior in root_spec.get("behaviors", []):
        domain = {
            "behavior.pagination": "pagination",
            "behavior.prepare-order": "block",
            "behavior.publish-success-null": "publish",
            "behavior.receive-validation": "receive",
        }[behavior["id"]]
        add(behavior["id"], "node-proven", "protocol", [node_domain_evidence(node, domain)])

    duplicate_ids = sorted({item["id"] for item in items if sum(other["id"] == item["id"] for other in items) > 1})
    if duplicate_ids:
        raise ValueError(f"duplicate provenance ids: {duplicate_ids}")

    for item in items:
        sources = {evidence["source"] for evidence in item["evidence"]}
        if item["classification"] == "node-proven" and "go-zenon" not in sources:
            raise ValueError(f"node-proven claim lacks node evidence: {item['id']}")
        if item["classification"] == "standard-proven" and "external-standard" not in sources:
            raise ValueError(f"standard-proven claim lacks standard evidence: {item['id']}")
        if item["classification"] == "sdk-policy" and "spec-policy" not in sources:
            raise ValueError(f"SDK-policy claim lacks policy evidence: {item['id']}")
        if item["classification"] == "cross-checked" and len(sources) < 2:
            raise ValueError(f"cross-checked claim has fewer than two source classes: {item['id']}")

    return {
        "format": "znn-sdk-provenance/1",
        "generatedFrom": "tools/generate_provenance.py",
        "sources": [
            {"id": "go-zenon", "repository": "https://github.com/zenon-network/go-zenon", "commit": git(node, "rev-parse", "HEAD"), "role": "canonical node"},
            {"id": "typescript-sdk", "repository": "https://github.com/digitalSloth/znn-typescript-sdk", "commit": git(ts, "rev-parse", "HEAD"), "role": "reference witness"},
            {"id": "dart-sdk", "repository": "https://github.com/zenon-network/znn_sdk_dart", "commit": git(dart, "rev-parse", "HEAD"), "role": "official independent witness"},
            {"id": "external-standard", "role": "published cryptographic and serialization standards"},
            {"id": "spec-policy", "role": "explicit language-neutral SDK policy"}
        ],
        "items": sorted(items, key=lambda item: item["id"]),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", required=True, type=Path)
    parser.add_argument("--typescript", required=True, type=Path)
    parser.add_argument("--dart", required=True, type=Path)
    parser.add_argument("--output", type=Path, default=SPEC / "provenance.json")
    args = parser.parse_args()
    document = generate(args.node.resolve(), args.typescript.resolve(), args.dart.resolve())
    args.output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(document['items'])} provenance items to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
