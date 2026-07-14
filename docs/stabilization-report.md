# Zenon SDK spec stabilization findings

Date: 2026-07-14

Outcome: **stable**

## Accuracy decision

No SDK was selected as the gold standard. The final decision rule is:

1. canonical `go-zenon` execution/source for node-facing behavior;
2. published standards for cryptography and derivation;
3. independent SDK agreement for persisted ecosystem conventions;
4. explicitly labeled SDK policy where the node is silent.

The resulting 852 normative claims are classified as 767 node-proven, 16
standard-proven, 36 cross-checked, and 33 SDK-policy. The validator requires
exact claim coverage and rejects a `node-proven` claim without pinned node
evidence, a `standard-proven` claim without a standard, a single-source
`cross-checked` claim, or an unlabeled policy claim.

## Stable-gate evidence

- 76 canonical RPC methods, 72 models, 6 enums, 68 builders, and 84 embedded
  functions are inventoried.
- One model fixture exists for every model and covers all 344 inventoried wire
  paths.
- The ABI matrix has 491 cases covering every `bytes1…bytes32` length and every
  signed/unsigned width from 8 through 256 bits, plus arity and canonical bools.
- Seven canonical-node tests directly verify the complete embedded ABI catalog,
  constants, primitives, account-block hashing, PoW, contract token rules, and
  disputed JSON keys.
- A real local HTTP/WebSocket fixture executes read/error/publish/pagination
  calls, subscription responses/notifications, disconnect, and reconnect in a
  14-message transcript.
- The complete portable corpus has 764 cases. Generated provenance and
  TypeScript-reference artifacts reproduce byte-for-byte.
- Repository validation, 15 Python tests, and the canonical-node Go suite pass.

## Spec defects corrected

The audit corrected the specification rather than blaming target SDKs when the
original TS-derived expectation was wrong:

- removed dead `stats.extraData` and the `ExtraData` model;
- removed `FusionEntry.isRevocable`, which the node never emits;
- corrected `TimeChallengeInfo` to `MethodName`, `ParamsHash`, and
  `ChallengeStartHeight`;
- corrected Accelerator status/votes and Swap asset metadata;
- required QSR for Pillar/Sentinel `DepositQsr`;
- selected the Dart/Go ZNN convention for zero-amount `CancelFuse` (the node
  accepts any token standard when amount is zero);
- removed tuple and multi-dimensional-array syntax from the protocol ABI
  profile after the canonical node rejected both. Strict scalar bounds remain
  an explicitly labeled SDK-policy requirement.

## Cross-SDK findings

| Implementation | Submitted | Matched | Main gaps |
|---|---:|---:|---|
| Go v0.1.19 | 764 | 541 | key-file interoperability, 11 concrete ABI entries, fixed bytes/range/bool validation, HTTP/normalized transport, model adapter dispatch |
| Official Dart v1.0.0 | 764 | 477 | ABI rejection/signed decode, model serializers, modern key-file validation, 11 concrete ABI entries, RPC/transport/API gaps, model adapter dispatch |
| TypeScript v1.0.5 ABI witness | 491 | 486 | accepts three non-boolean encode inputs and two non-canonical boolean words |

Target failures are preserved in the checked-in result artifacts and reported
by profile. Detailed evidence is in [Go SDK findings](go-sdk-audit.md) and
[Dart SDK findings](dart-sdk-audit.md).

## Remaining optional work

Stable status does not assert that every SDK passes, and it does not freeze
mutable network state. Useful follow-up work includes implementing all 72 model
operations in each target adapter, adding a CI matrix for external SDKs, and an
opt-in live-node profile that records node version, network/chain identifiers,
and observation time.
