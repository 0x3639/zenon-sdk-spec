# Go SDK conformance adapter

This directory pins `github.com/0x3639/znn-sdk-go` v0.1.19 and contains the
adapter and focused probes used by the Go SDK audit. The source checkout used
for inventory comparison was commit
`f1c07f638dcfe82a311da1149199e042c61f98a6`.

Run the deterministic conformance suite from this directory:

```sh
go run ./adapter ../vectors > /tmp/znn-go-results.json
python3 ../../tools/znn_spec.py check-results /tmp/znn-go-results.json
```

Run the behavior probes and source inventory from the repository root:

```sh
cd conformance/go
go run ./probe ../vectors/keyfile.json > behavior-probe.json
cd ../..
python3 tools/audit_go_sdk.py /path/to/znn-sdk-go \
  --output conformance/go/source-audit.json
```

Run the focused canonical-node suite (the module pins the same node commit):

```sh
GOWORK=off go test ./nodeconformance -v
```

The current stable corpus has 764 cases. The checked-in rerun matched 541;
target errors and mismatches remain preserved in `vector-results.json` for
profile-aware findings rather than being normalized away.

The adapter deliberately uses each contract's concrete ABI object. This makes
missing contract entries visible; using the shared `Common` ABI for every
common method would conceal those catalog gaps.

The complete results and interpretation are in
[`docs/go-sdk-audit.md`](../../docs/go-sdk-audit.md).
