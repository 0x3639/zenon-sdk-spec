# Official Dart SDK audit adapter

This directory contains the adapter and focused probes used to compare the
normative spec with `zenon-network/znn_sdk_dart` v1.0.0 at commit
`b21f0f866f4a0d5ae15d86c76b7ae414ca0b973a`.

Resolve the official SDK dependencies in its checkout, then run all 764
deterministic vectors from this repository:

```sh
cd /path/to/znn_sdk_dart
dart pub get
cd /path/to/znn-ts-sdk-spec
dart --packages=/path/to/znn_sdk_dart/.dart_tool/package_config.json \
  run conformance/dart/adapter.dart conformance/vectors \
  > /tmp/znn-dart-results.json
python3 tools/znn_spec.py check-results /tmp/znn-dart-results.json
```

Run the focused behavior probe from the SDK root so its native PoW library can
be discovered:

```sh
cd /path/to/znn_sdk_dart
dart --packages=.dart_tool/package_config.json \
  run /path/to/znn-ts-sdk-spec/conformance/dart/probe.dart
```

Generate the source-surface inventory from the spec repository:

```sh
python3 tools/audit_dart_sdk.py /path/to/znn_sdk_dart \
  --output conformance/dart/source-audit.json
```

The adapter intentionally asks each concrete contract ABI catalog to encode
its own functions. The 11 catalog omissions are therefore visible even though
the high-level builders successfully use the shared `Definitions.common` ABI.

The complete interpretation is in
[`docs/dart-sdk-audit.md`](../../docs/dart-sdk-audit.md).

The current checked-in rerun matched 477 cases. The remaining target errors and
mismatches are intentionally retained as evidence, including unsupported model
adapter operations and SDK-policy validation gaps.
