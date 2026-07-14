# Official Dart SDK audit against the stable Zenon SDK spec

Audit date: 2026-07-14

## Verdict

`zenon-network/znn_sdk_dart` v1.0.0 is a valuable independent witness, not a
protocol authority. It matches all 68 corrected builders, core primitives,
wallet derivation, legacy key-file decryption, account-block hashing/signing,
and 73 of 84 concrete ABI entries. Important gaps remain in strict ABI
validation, model round-tripping, modern key-file validation, transport
ergonomics, and several RPC/API operations.

Across the stabilized 764-case corpus, Dart matched 477, returned 93 errors,
and returned 194 mismatching values. The 72 `model.wire` errors mean the audit
adapter lacks generic per-model dispatch; focused runtime probes and source
inventory provide the concrete model findings below.

## Pinned inputs

| Input | Revision |
|---|---|
| Official Dart SDK | `zenon-network/znn_sdk_dart` v1.0.0, `b21f0f866f4a0d5ae15d86c76b7ae414ca0b973a` |
| TypeScript witness | `digitalSloth/znn-typescript-sdk` v1.0.5, `f56d62e9942821a7d5685ba832fa121af3784f0f` |
| Canonical node | `zenon-network/go-zenon`, `667a69d9e9a418edf7580b08492ba5dcb9efd63a` |
| Spec | 1.0.0 stable working tree, 2026-07-14 |

## Current test results

| Surface | Result |
|---|---|
| Portable corpus | 477/764 matched |
| ABI boundary profile | 297/491 matched; 194 validation/decode mismatches |
| RPC source audit | All 76 canonical methods present; one stale extra and one ignored parameter |
| Models | 69/72 direct names or aliases; two wrappers are idiomatic arrays and `Model` is abstract/absent |
| Model executable adapter | 0/72 implemented; focused model probes identify real defects |
| Builders | 68/68 matched |
| Embedded ABI functions | 73/84 matched in concrete catalogs |
| PoW | Generation at difficulties 1, 2, and 10 verified independently; no public verify operation |
| Transport normalization | 0/7 portable operations exposed by the adapter |
| Official tests | 25 passed; analyzer had no errors in the original audit |

## Findings

### D-01 — High, SDK policy: ABI validation and signed decoding are incorrect

The 491-case matrix shows 194 failures:

- 63 fixed-byte wrong-length values are accepted;
- all 64 signed underflow/overflow and all 32 unsigned overflow values are
  accepted;
- all 32 negative signed-minimum decode cases return unsigned values;
- non-boolean input and both non-canonical boolean words are accepted.

Valid fixed-byte and integer encodings otherwise match. Tuple syntax is not a
protocol requirement; direct node testing showed it is a TS extension.

Evidence: [vector-results.json](../conformance/dart/vector-results.json) and
[behavior-probe.json](../conformance/dart/behavior-probe.json).

### D-02 — High, interoperability: modern key-file validation is incomplete

Dart correctly encrypts raw entropy and decrypts both legacy vectors. New files
store only Argon2 salt rather than self-describing cost parameters, no
`needsUpgrade` operation exists, wallet loading does not re-derive and compare
`baseAddress`, and KDF/cipher/version names are not comprehensively validated.

### D-03 — High, protocol wire: several model serializers are not round-trippable

Focused execution found that `Momentum.toJson` stringifies content headers;
`Phase.toJson` flattens `{phase,votes}`, changes `projectID`, and stringifies
votes; `Project.toJson` stringifies `phaseIds` and omits votes/phases; and
`GetRequiredParam` mishandles numeric `blockType` and nullable fields.
`ProjectList.findProjectByPhaseId` also increments the wrong loop index.

Evidence: [behavior-probe.json](../conformance/dart/behavior-probe.json).

### D-04 — Medium, protocol API: 11 concrete ABI entries are missing

The missing set is identical to Go: Accelerator `Update`; four Pillar common
methods; four Sentinel common methods; and Stake `CollectReward`/`Update`.

### D-05 — Medium, API surface: 10 language-neutral operations are missing

Missing mappings are `abi.decodeCallData`, `hash.id`, `keyFile.needsUpgrade`,
`keyPair.clear`, `pow.verify`, `sdk.clearPowProvider`, `sdk.getNetworkId`,
`sdk.prepareBlock`, `sdk.setNetworkId`, and `sdk.setPowProvider`.

### D-06 — Medium, SDK policy: transport is WebSocket-only and not normalized

There is no HTTP lifecycle, normalized RPC error, normalized subscription event,
callback-clearing disconnect behavior, or portable publish-null/pagination
result. Reconnect defaults to 5 seconds instead of the policy's 1 second. The
ordinary WebSocket positional request and four subscription request shapes are
constructed correctly.

### D-07 — Medium, RPC: one argument is ignored and one dead RPC is exposed

`BridgeApi.getAllNetworks` always sends `rpcMaxPageSize` instead of the caller's
`pageSize`. `embedded.plasma.getRequiredFusionAmount` is absent from the pinned
node. Six zero-argument calls omit `params`; legal JSON-RPC, but inconsistent
with the spec's positional-array policy.

### D-08 — Medium, primitives: rejection boundaries are incomplete

Address parsing accepts a wrong HRP and a 19-byte core, while `HashHeight`
silently serializes negative/overflow heights modulo 64 bits. Hash and
TokenStandard lengths are correctly checked.

### D-09 — Low: contract-receive predicate compares unlike types

`BlockUtils.isReceiveBlock` mixes an enum object with integer indices, so an
integer contract-receive block type is reported false.

### D-10 — Coverage: generic executable model dispatch is absent

The stable spec now supplies 72 fixtures covering 344 wire paths. The Dart
adapter does not yet invoke each model's `fromJson`/`toJson`, so those cases are
reported unsupported. This is separate from the concrete defects established
by the focused probes.

## Spec corrections established during the audit

The Dart/Go/node comparison corrected QSR deposits, zero-amount `CancelFuse`,
dead `stats.extraData`, `FusionEntry`, uppercase `TimeChallengeInfo` keys,
Accelerator/Swap metadata, and the ABI protocol type set. All corrections are
recorded in [reference-divergences.json](../spec/reference-divergences.json)
with pinned provenance.

## Reproduction artifacts

- [Dart adapter and commands](../conformance/dart/README.md)
- [Complete vector results](../conformance/dart/vector-results.json)
- [Source audit](../conformance/dart/source-audit.json)
- [Focused behavior probe](../conformance/dart/behavior-probe.json)
- [Native test results](../conformance/dart/native-tests.jsonl)
- [Analyzer output](../conformance/dart/analyzer.txt)
- [Stable-spec authority policy](authority.md)
