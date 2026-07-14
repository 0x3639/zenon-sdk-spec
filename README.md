# Zenon SDK Specification and Conformance Kit

This repository is a language-neutral specification of the Zenon Network of
Momentum SDK. Its reference implementation is
[`digitalSloth/znn-typescript-sdk`](https://github.com/digitalSloth/znn-typescript-sdk),
pinned to the exact revision recorded in [`spec/znn-sdk.json`](spec/znn-sdk.json).

The project has two jobs:

1. describe what a Zenon SDK must do, without prescribing TypeScript-shaped APIs;
2. check another SDK's claimed surface and observable behavior.

## What is normative

- `spec/znn-sdk.json` defines protocol-wide primitives, serialization rules,
  constants, capability levels, and behavior requirements.
- `spec/rpc.json` defines positional JSON-RPC calls and result model names.
- `spec/embedded-abi.json` defines the embedded-contract ABI.
- `spec/models.json` defines all reference wire models and enums.
- `spec/builders.json` defines every embedded transaction builder.
- `spec/protocol.json` defines transaction preparation, PoW, key files, and transport behavior.
- `spec/api-surface.json` defines language-neutral SDK lifecycle, primitive,
  wallet, block, amount, ABI, and PoW operations.
- `spec/reference-divergences.json` records reviewed cases where canonical protocol behavior differs from the pinned SDK.
- `conformance/vectors/*.json` contains implementation-independent test vectors.
- `schema/*.schema.json` defines the accepted shape of spec, manifest, and result
  files.

Documentation and generated source inventories are informative. If the
reference SDK and this specification disagree, that is a spec issue to resolve;
it should not be silently treated as a target SDK failure.

## Quick start

Requires Python 3.10 or newer; the checker uses only the standard library.

```sh
python3 tools/znn_spec.py validate
python3 tools/znn_spec.py inventory /path/to/znn-typescript-sdk
python3 tools/znn_spec.py audit-reference /path/to/znn-typescript-sdk
python3 tools/znn_spec.py check-manifest examples/target-manifest.example.json
python3 tools/znn_spec.py check-results examples/results.example.json
```

`audit-reference` is a drift detector: it compares the pinned spec with the RPC,
model, enum, builder, and embedded ABI inventories extracted from a checkout of
the TypeScript SDK.

## Checking another language SDK

A target implementation supplies two portable JSON artifacts:

1. a capability manifest mapping its idiomatic symbols to canonical spec IDs;
2. vector results produced by a thin adapter in the target language.

The adapter is intentionally not standardized as an in-process plugin. It can be
written in any language and run in that SDK's normal build environment. See
[`conformance/README.md`](conformance/README.md).

## Scope and maturity

Version `1.0` covers the complete language-neutral protocol surface of the
pinned SDK: 77 RPC methods, 73 model classes, 6 enums, 68 embedded builders, 84
embedded ABI functions, transaction hashing/signing, PoW verification, key-file
interoperability, transports, and subscriptions. Deterministic vectors include
reviewed corrections for known reference defects. Live-node tests are optional
because their results depend on mutable network state. See
[`docs/coverage.md`](docs/coverage.md).

## Design rules

- Canonical IDs are stable even when language-specific symbol names differ.
- Wire values are specified separately from in-memory values.
- Large integers use decimal strings at JSON boundaries.
- Conformance levels let a read-only SDK pass without pretending to support
  wallet, transaction, or subscription behavior.
- Every generated inventory remains tied to a source repository and commit.

## License

The specification and tooling in this repository are released under MIT; see
[`LICENSE`](LICENSE). The reference SDK is a separate project with its own
license and copyright.
