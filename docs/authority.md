# Authority and accuracy policy

## No SDK is the gold standard

The TypeScript and Dart SDKs are implementations, not protocol authorities.
Either can be stale, incomplete, or wrong. “Official” establishes ownership,
not correctness, and recency establishes maintenance activity, not protocol
conformance.

The spec is accurate only when each normative claim has evidence appropriate
to the kind of claim. Agreement between SDKs raises confidence but never
overrides behavior accepted, rejected, or serialized by the canonical node.

## Evidence hierarchy

Use this order when sources disagree:

1. **Canonical node execution and consensus rules.** Transaction validity,
   embedded-contract validation, account-block hashing, PoW acceptance, RPC
   availability, and node-produced JSON are controlled by `go-zenon`. A
   deterministic integration test against a pinned local node is the strongest
   evidence; pinned source plus focused unit tests is next.
2. **Published external standards.** JSON-RPC 2.0, SHA3-256, Ed25519, BIP39,
   SLIP-0010, Bech32, Argon2id, and AES-GCM define their own algorithms and
   encodings. The node or network can select parameters, but an SDK cannot
   redefine the standard.
3. **Network configuration and genesis constants.** Use the canonical node
   configuration and, where practical, confirm it against a running node on the
   intended network. Mutable chain data is evidence only for that network and
   observation time.
4. **Independent SDK agreement.** TypeScript, official Dart, and Go are useful
   witnesses. Agreement by two implementations is corroboration; it is not
   authority when the node says otherwise.
5. **SDK API policy.** Naming, convenience helpers, memory-clearing methods,
   HTTP availability, custom PoW providers, and return-object ergonomics are
   not consensus rules. These belong in an SDK profile and must be labeled as
   required, recommended, or optional policy rather than presented as node
   protocol facts.

## Conflict rules

- If an SDK builder creates a block rejected by the node, the SDK is wrong.
- If SDK JSON disagrees with JSON emitted by the node, the SDK is wrong.
- If an SDK exposes an RPC absent from the node, it is not a normative RPC.
- If the node accepts several equivalent representations, the spec may select
  one canonical SDK convention, but it must label that choice as policy.
- If the node is silent because a behavior is entirely client-side, agreement
  with one SDK is insufficient. Use the external standard or label the rule as
  SDK policy.
- Every intentional difference from the pinned reference belongs in
  `spec/reference-divergences.json` with pinned evidence.

## Required provenance classes

Every normative requirement should ultimately carry one of these labels:

| Class | Meaning |
|---|---|
| `node-proven` | Directly traced to pinned node source and preferably exercised against a local node |
| `standard-proven` | Defined by a cited external standard and covered by known-answer tests |
| `cross-checked` | Agrees across independent SDKs but is not independently authoritative |
| `sdk-policy` | Deliberate language-neutral SDK design requirement, not a protocol rule |
| `unverified` | Extracted or inferred but not yet supported strongly enough to be normative |

An SDK audit report must not count `sdk-policy` omissions as protocol failures,
and it must not treat `cross-checked` claims as node-proven.

## Current evidence snapshot

Repository refs were refreshed on 2026-07-14:

| Source | Current default-branch commit | Commit date | Role |
|---|---|---|---|
| `zenon-network/go-zenon` | `667a69d9e9a418edf7580b08492ba5dcb9efd63a` | 2025-05-15 | Canonical node |
| `zenon-network/znn_sdk_dart` | `b21f0f866f4a0d5ae15d86c76b7ae414ca0b973a` | 2026-03-05 | Official independent SDK witness |
| `digitalSloth/znn-typescript-sdk` | `f56d62e9942821a7d5685ba832fa121af3784f0f` | 2026-06-15 | Reference SDK witness and vector source |

The stabilization audit completed claim-level provenance, canonical-node
focused tests, one fixture per model, the exhaustive ABI boundary matrix, and
real local HTTP/WebSocket transcripts. Target SDK failures remain findings
against the appropriate protocol, interoperability, or SDK-policy profile; they
do not reduce the accuracy status of the specification itself.

## Stable-status gate

Stable status requires all of the following; the 2026-07-14 stabilization run
passes this gate:

1. every RPC, model field, ABI entry, builder rule, primitive, block rule, PoW
   rule, and key-file rule has explicit provenance;
2. node-facing claims are traced to the current pinned node and disputed rules
   have focused node tests;
3. all concrete models have decode and encode/round-trip fixtures;
4. ABI valid and invalid boundary matrices cover every declared type family;
5. a local HTTP/WebSocket server fixture executes requests, errors,
   subscriptions, reconnect/disconnect, pagination, and publish behavior;
6. the protocol profile and SDK-policy profile are reported separately;
7. the TypeScript, Dart, and Go adapters are rerun against the resulting
   vectors, with every divergence classified rather than silently overridden.

Passing one SDK's test suite is not part of this gate. The gate is based on
traceable claims and externally observable behavior.
