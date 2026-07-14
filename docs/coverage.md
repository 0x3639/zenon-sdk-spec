# Coverage and roadmap

The project reports incomplete areas explicitly. A checked box means the item is
specified in a language-neutral artifact and covered by the repository checker;
it does not mean every target SDK implements it.

## Covered in 0.1

- [x] pinned reference repository, tag, and commit
- [x] all 77 reference JSON-RPC wire method names
- [x] RPC parameter order, defaults, transport, and result model names
- [x] all embedded ABI definitions (11 addressed contracts and shared mixin)
- [x] primitive encodings and network constants
- [x] amount conversion and precision behavior
- [x] wallet derivation path, Ed25519 key/address behavior, and vectors
- [x] account block JSON and hash-preimage rules
- [x] capability-manifest and vector-result checking
- [x] source drift auditing for RPC and embedded ABI inventories

## Gaps before 1.0

- [ ] exact JSON field schemas and nullability for every response model
- [ ] deterministic ABI encode/decode vectors for every supported ABI type
- [ ] embedded builder vectors covering destination, amount, token, and data
- [ ] complete account-block hash and signature vectors
- [ ] PoW validation and generation vectors
- [ ] interoperable encrypted key-file vectors (Argon2id and AES-256-GCM)
- [ ] HTTP/WebSocket protocol transcript fixtures, including errors/reconnects
- [ ] opt-in live-node test profile
- [ ] adapters for at least two non-TypeScript SDKs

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
