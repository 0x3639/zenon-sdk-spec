# Go SDK audit against the stable Zenon SDK spec

Audit date: 2026-07-14

## Verdict

`0x3639/znn-sdk-go` v0.1.19 is strong on canonical protocol behavior but is not
fully conformant. It matches all 76 RPC names and parameter orders, all 68
corrected builders, primitives, wallet derivation, account-block hashing and
signing, and PoW. The principal protocol-facing defect is that 11 functions are
missing from concrete contract ABI catalogs. Its largest interoperability gap
is the public key-file format, while its largest SDK-policy gap is strict ABI
validation.

The stabilized corpus contains 764 cases. The Go adapter matched 541, returned
123 errors, and returned 100 mismatching values. Of those failures, 72 are
explicit `model.wire` adapter omissions: model source/tag coverage was audited
separately and found no wire-key mismatch, but the Go adapter still needs
per-model executable decode/encode plumbing.

Results are interpreted by profile. An SDK-policy omission is not reported as
a consensus failure, and a target failure does not make the evidence-backed
spec inaccurate.

## Pinned inputs

| Input | Revision |
|---|---|
| Go SDK | `0x3639/znn-sdk-go` v0.1.19, `f1c07f638dcfe82a311da1149199e042c61f98a6` |
| TypeScript witness | `digitalSloth/znn-typescript-sdk` v1.0.5, `f56d62e9942821a7d5685ba832fa121af3784f0f` |
| Canonical node | `zenon-network/go-zenon`, `667a69d9e9a418edf7580b08492ba5dcb9efd63a` |
| Spec | 1.0.0 stable working tree, 2026-07-14 |

## Current test results

| Surface | Result |
|---|---|
| Portable corpus | 541/764 matched |
| ABI boundary profile | 360/491 matched; 31 valid fixed-byte errors and 100 rejection mismatches |
| RPC source audit | 76/76 present; no parameter count/order mismatch |
| Models | 44 same-name structs tag-compared; 28 dependency/idiomatic/abstract types mapped; no wire-key mismatch |
| Model executable adapter | 0/72 implemented |
| Builders | 68/68 matched |
| Embedded ABI functions | 73/84 matched in their concrete catalogs |
| Wallet, blocks, crypto and PoW | Deterministic vectors matched |
| Transport normalization | 0/7 portable operations exposed by the adapter |
| Canonical-node focused suite | 7/7 tests passed |
| Native Go suite | 614 tests and 89 examples passed; race and vet runs passed in the original audit |

## Findings

### G-01 — High, interoperability: public key files are not cross-SDK compatible

Low-level `EncryptedFile.Decrypt` opens both legacy vectors, but
`wallet.FromEncryptedFile` rejects their raw 16/32-byte entropy because it
expects a Go-specific JSON payload. Files produced by Go encrypt that JSON
payload and omit self-describing Argon2 cost parameters. `needsUpgrade` is not
exposed, and a tampered `metadata.baseAddress` is accepted instead of being
re-derived and verified.

Evidence: [behavior-probe.json](../conformance/go/behavior-probe.json).

### G-02 — High, SDK policy: ABI validation is incomplete

The exhaustive matrix shows:

- valid `bytes1` through `bytes31` are unsupported; only `bytes32` exists;
- all 64 signed underflow/overflow rejection cases are accepted;
- all 32 unsigned overflow cases are accepted, while negative unsigned values
  are correctly rejected;
- one `bytes32` wrong-length case is accepted;
- non-boolean encoding and both non-canonical boolean decode words are accepted.

Tuple support is not a finding: canonical `go-zenon` rejects tuple and
multi-dimensional-array syntax, so those TS extensions were removed from the
protocol profile.

Evidence: [vector-results.json](../conformance/go/vector-results.json) and
[behavior-probe.json](../conformance/go/behavior-probe.json).

### G-03 — Medium, protocol API: 11 concrete ABI functions are missing

Missing entries are Accelerator `Update`; Pillar `Update`, `DepositQsr`,
`WithdrawQsr`, `CollectReward`; Sentinel `DepositQsr`, `WithdrawQsr`, `Update`,
`CollectReward`; and Stake `CollectReward`, `Update`. Shared `Common` definitions
allow many high-level builders to work, but a concrete catalog is incomplete.

Evidence: [source-audit.json](../conformance/go/source-audit.json).

### G-04 — Medium, SDK policy: HTTP and normalized transport contracts are absent

The lifecycle accepts only `ws`/`wss`. The underlying client constructs correct
JSON-RPC and subscription requests, but the SDK exposes no HTTP/HTTPS lifecycle,
no normalized error carrying method/parameters, no public normalized
`{subscriptionId, updates}` event, and no portable publish-null, pagination, or
reconnect result. These account for seven unsupported transport cases; they do
not imply that ordinary WebSocket request construction is wrong.

### G-05 — Medium, SDK policy: publish and pagination checks are delegated

`PublishRawTransaction` accepts any non-error result rather than requiring
`null`, and endpoint page/count maxima are not rejected before the call. The
node can still reject invalid requests.

### G-06 — Low, SDK policy: negative amount conversion is rejected

The amount helper rejects `-1.239` instead of applying the specified
toward-zero conversion to `-123` at two decimals. Positive and exact negative
formatting cases pass.

### G-07 — Coverage: executable model adapters are still missing

All 72 model fixtures are present and all 344 wire paths have pinned node
provenance. The Go source audit found no tag mismatch, but the target adapter
does not instantiate each SDK model and therefore reports 72 unsupported
operations. This is an audit-adapter coverage gap, not 72 established model
defects.

## Spec corrections established during the audit

The cross-check removed dead `stats.extraData`/`ExtraData`, removed the
non-node `FusionEntry.isRevocable` field, corrected uppercase
`TimeChallengeInfo` keys, corrected Accelerator/Swap model metadata, required
QSR for Pillar/Sentinel deposits, and selected the cross-SDK ZNN convention for
zero-amount `CancelFuse`. It also removed tuple/multi-dimensional ABI syntax
from the protocol profile after direct canonical-node verification.

## Reproduction artifacts

- [Go adapter and commands](../conformance/go/README.md)
- [Complete vector results](../conformance/go/vector-results.json)
- [Source audit](../conformance/go/source-audit.json)
- [Focused behavior probe](../conformance/go/behavior-probe.json)
- [Canonical-node tests](../conformance/go/nodeconformance/node_test.go)
- [Stable-spec authority policy](authority.md)
