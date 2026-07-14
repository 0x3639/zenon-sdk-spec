#!/usr/bin/env node
/** Run the SDK-policy ABI boundary matrix against the pinned TypeScript SDK. */

import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const [sourceArg, vectorsArg] = process.argv.slice(2);
if (!sourceArg || !vectorsArg) {
  console.error("usage: node abi-adapter.mjs /path/to/znn-typescript-sdk /path/to/abi-boundaries.json");
  process.exit(2);
}
const source = path.resolve(sourceArg);
const vectors = JSON.parse(fs.readFileSync(path.resolve(vectorsArg), "utf8"));
const moduleUrl = pathToFileURL(path.join(source, "dist/abi/abi-coder.js")).href;
const { defaultAbiCoder } = await import(moduleUrl);

function runtimeValue(type, value) {
  if (/^u?int\d+$/.test(type)) return BigInt(value);
  if (type.endsWith("[]")) {
    const child = type.slice(0, -2);
    return value.map((item) => runtimeValue(child, item));
  }
  return value;
}

function normalize(value) {
  if (typeof value === "bigint") return value.toString();
  if (typeof value === "number") return value.toString();
  if (value && typeof value.toString === "function" && value.constructor?.name === "BigNumber") {
    return value.toString();
  }
  if (Array.isArray(value)) return value.map(normalize);
  return value;
}

function encode(input) {
  return defaultAbiCoder.encode(
    input.types,
    input.values.map((value, index) => runtimeValue(input.types[index], value)),
  );
}

const results = [];
for (const test of vectors.cases) {
  try {
    let actual;
    if (test.operation === "abi.encode") {
      actual = encode(test.input);
    } else if (test.operation === "abi.reject") {
      try {
        encode(test.input);
        actual = false;
      } catch (_) {
        actual = true;
      }
    } else if (test.operation === "abi.decode") {
      actual = normalize(defaultAbiCoder.decode([test.input.type], test.input.data)[0]);
    } else if (test.operation === "abi.decode-reject") {
      try {
        defaultAbiCoder.decode([test.input.type], test.input.data);
        actual = false;
      } catch (_) {
        actual = true;
      }
    } else {
      throw new Error(`unsupported operation ${test.operation}`);
    }
    results.push({ id: test.id, actual });
  } catch (error) {
    results.push({ id: test.id, error: String(error) });
  }
}

console.log(JSON.stringify({
  format: "znn-sdk-results/1",
  implementation: {
    name: "digitalSloth/znn-typescript-sdk",
    version: "v1.0.5",
    language: "TypeScript",
    commit: "f56d62e9942821a7d5685ba832fa121af3784f0f",
  },
  complete: false,
  results,
}, null, 2));
