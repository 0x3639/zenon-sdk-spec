# Conformance protocol

Conformance is split into surface coverage and observable behavior.

## 1. Capability manifest

Create a JSON file with format `znn-sdk-manifest/1`. Choose only levels the SDK
actually intends to support. Each capability maps a canonical ID to an idiomatic
symbol in the target SDK; names do not need to match TypeScript.

```json
{
  "format": "znn-sdk-manifest/1",
  "implementation": {"name": "znn-go", "version": "0.2.0", "language": "Go"},
  "levels": ["core"],
  "capabilities": {
    "primitive.address": {"symbol": "types.Address"},
    "primitive.hash": {"symbol": "types.Hash"},
    "primitive.hash-height": {"symbol": "types.HashHeight"},
    "primitive.token-standard": {"symbol": "types.TokenStandard"},
    "serialization.json": {"symbol": "encoding"},
    "amount.decimals": {"symbol": "amount"}
  }
}
```

Aggregate capabilities are expanded before checking: `rpc-read` expands every
non-publishing read RPC and all response models; `contracts` expands every ABI
function and all 68 builders. Each canonical ID must be mapped. This prevents a
partial client from being reported as a complete implementation.

## 2. Vector adapter

Write a small program in the target language that reads the checked-in vector
files, dispatches each `operation`, and emits one result per case. The adapter is
part of the target SDK's test harness, not this repository, so it can use the
normal package manager and runtime for that language.

Result document:

```json
{
  "format": "znn-sdk-results/1",
  "implementation": {"name": "znn-go", "version": "0.2.0"},
  "complete": false,
  "results": [
    {"id": "hash.sha3-256.hello-world", "actual": "644bcc7e..."}
  ]
}
```

Set `complete` to `true` only when the adapter attempted every checked-in vector.
Unsupported vectors may instead report `{"id": "...", "error": "unsupported"}`;
they are failures, but the report explains the missing behavior.

Check the artifacts with:

```sh
python3 tools/znn_spec.py check-manifest target-manifest.json
python3 tools/znn_spec.py check-results results.json
```

## Operation contract

Inputs and expected values are JSON-safe. Adapter-level byte sequences are
lowercase hex; protocol model JSON retains the field-specific base64 encodings.
Integers that may exceed 53 bits are decimal strings. Every adapter must return
exactly the JSON shape in `expected`; language-specific objects must be
normalized first.

Current operation IDs:

- `hash.sha3-256`: hash UTF-8 or hex input and return unprefixed lowercase hex.
- `address.from-core`: encode 20 core bytes as a Zenon address.
- `address.from-public-key`: apply the Zenon public-key address derivation.
- `token-standard.from-core`: encode 10 core bytes as a ZTS.
- `hash-height.to-bytes`: return the 40-byte value as lowercase hex.
- `amount.to-base-units`: multiply by `10^decimals`, truncating toward zero.
- `amount.from-base-units`: format an integer amount without redundant zeros.
- `wallet.from-private-key`: return public key and address.
- `wallet.from-entropy`: return mnemonic and selected derived addresses.
- `abi.selector`: return the lowercase four-byte selector without `0x`.
- `abi.encode`: encode the supplied ABI types and JSON-normalized values.
- `abi.reject`: return `true` only when invalid values are rejected.
- `abi.decode`: decode one ABI word and normalize integers as decimal strings.
- `abi.decode-reject`: return `true` only when a non-canonical word is rejected.
- `model.wire`: decode and re-encode the named model's complete wire fixture.
- `embedded.encode`: encode a named embedded-contract function call.
- `embedded.build`: invoke the canonical builder ID and normalize the resulting block.
- `account-block.hash`: hash a fully populated account-block JSON object.
- `account-block.sign-hash`: sign a 32-byte block hash with Ed25519.
- `pow.verify`: verify the nonce with the threshold algorithm in `spec/protocol.json`.
- `keyfile.decrypt`: decrypt and validate a version-one key file.
- `transport.request`: build a positional JSON-RPC 2.0 request.
- `transport.subscription-params`: build topic parameters.
- `transport.subscription-notification`: normalize an incoming subscription update.
- `transport.error`: preserve structured JSON-RPC error context.
- `transport.publish-null`: require a `null` successful publish result.
- `transport.pagination-error`: preserve the node page-limit error.
- `transport.reconnect`: disconnect, reconnect, resubscribe, and normalize the
  first update after reconnection.

The independent local fixture can be executed without a live Zenon node:

```sh
python3 tools/transport_fixture.py --self-test
```

Live-node tests are a separate profile because node state and network access are
not deterministic. They must record endpoint software/version, network and chain
IDs, and the observation time.
