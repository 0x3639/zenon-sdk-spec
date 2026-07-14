# Coverage

The project reports incomplete areas explicitly. A checked box means the item is
specified in a language-neutral artifact and covered by the repository checker;
it does not mean every target SDK implements it.

## Normative coverage in 1.0

- [x] pinned reference repository, tag, and commit
- [x] all 76 canonical JSON-RPC wire method names
- [x] RPC parameter order, defaults, transport, and result model names
- [x] all embedded ABI definitions (11 addressed contracts and shared mixin)
- [x] all 72 canonical model classes and 6 enums, including nested wire paths
- [x] all 68 embedded transaction builders
- [x] primitive encodings and network constants
- [x] language-neutral lifecycle and public protocol operation inventory
- [x] amount conversion and precision behavior
- [x] wallet derivation path, Ed25519 key/address behavior, and vectors
- [x] account block JSON and hash-preimage rules
- [x] account block hash and Ed25519 signature vectors
- [x] PoW threshold, verification, and generation rules with valid nonces
- [x] Argon2id/AES-256-GCM key-file format and legacy decrypt vectors
- [x] executable HTTP/WebSocket request, error, publish, pagination,
  subscription, disconnect, and reconnect transcript fixtures
- [x] 68 builder vectors and all 84 embedded ABI function vectors
- [x] one fixture per model, covering all 344 inventoried wire paths
- [x] 491 ABI width, boundary, decode, and rejection vectors
- [x] exact provenance for all 852 normative claims
- [x] focused canonical-node tests for ABI catalogs, constants, primitives,
  account-block hashing, PoW, embedded token validation, and disputed JSON keys
- [x] reviewed and corrected reference/protocol divergences
- [x] capability-manifest and vector-result checking
- [x] source drift auditing for RPC, ABI, models, builders, and package version

## Optional ecosystem work

- [ ] opt-in live-node test profile
- [x] adapters for the official Dart SDK and the independent Go SDK
- [ ] CI matrix that runs independently maintained target adapters

## Known reference quirks to resolve

- The source constant `ZNN_SDK_VERSION` is `0.0.8` while package version is
  `1.0.5`; the package version is used for provenance.
- `Crypto.keccak256` in the reference implementation actually computes
  standardized SHA3-256, not legacy Ethereum Keccak-256. The spec calls the
  algorithm SHA3-256.
- The implementation's derivation path is `m/44'/73404'/<account>'`. Some prose
  in the reference repository describes a longer path. The deterministic source
  behavior and vectors are used here.
- The reference docs and package metadata disagree on minimum Node.js versions;
  runtime packaging is not part of this language-neutral protocol spec.
- Protocol-breaking discrepancies are no longer listed only as prose; they are
  normative corrections in `spec/reference-divergences.json` and are exercised
  by conformance vectors.
