# TypeScript ABI witness

The TypeScript SDK is a reference witness, not protocol authority. Run the
independent SDK-policy ABI matrix against the pinned build with:

```sh
node conformance/typescript/abi-adapter.mjs /path/to/znn-typescript-sdk \
  conformance/vectors/abi-boundaries.json \
  > conformance/typescript/abi-results.json
```
