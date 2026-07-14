#!/usr/bin/env node
/** Generate deterministic vectors from a built znn-typescript-sdk checkout. */

import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { createHash } from "node:crypto";

const [sourceArg, outputArg] = process.argv.slice(2);
if (!sourceArg || !outputArg) {
  console.error("usage: node tools/generate_reference_vectors.mjs SOURCE OUTPUT");
  process.exit(2);
}

const source = path.resolve(sourceArg);
const output = path.resolve(outputArg);
const importFromSource = (relative) => import(pathToFileURL(path.join(source, relative)).href);

const sdk = await importFromSource("dist/index.js");
const { defaultAbiCoder } = await importFromSource("dist/abi/abi-coder.js");
const { Abi } = await importFromSource("dist/abi/abi.js");
const { getTxHash } = await importFromSource("dist/utilities/block.js");

const EMPTY_ADDRESS = sdk.EMPTY_ADDRESS.toString();
const EMPTY_HASH_HEX = sdk.EMPTY_HASH.toString();
const EMPTY_ZTS = sdk.EMPTY_ZTS.toString();

function jsonValue(type) {
  const arrayMatch = type.match(/^(.*)\[\]$/);
  if (arrayMatch) return [jsonValue(arrayMatch[1])];
  if (/^u?int(?:\d+)?$/.test(type)) return type.startsWith("int") ? "-2" : "2";
  if (type === "address") return EMPTY_ADDRESS;
  if (type === "hash") return `0x${"11".repeat(32)}`;
  if (type === "tokenStandard") return EMPTY_ZTS;
  if (type === "bool") return true;
  if (type === "string") return "Zenon";
  if (type === "bytes") return "0x010203";
  const bytesMatch = type.match(/^bytes(\d+)$/);
  if (bytesMatch) return `0x${"ab".repeat(Number(bytesMatch[1]))}`;
  throw new Error(`no deterministic sample for ABI type ${type}`);
}

function runtimeValue(type) {
  const value = jsonValue(type);
  if (Array.isArray(value)) return value.map((item) => runtimeScalar(type.slice(0, -2), item));
  return runtimeScalar(type, value);
}

function runtimeScalar(type, value) {
  if (/^u?int(?:\d+)?$/.test(type)) return BigInt(value);
  return value;
}

const cases = [];
const abiTypes = [
  "address", "address[]", "bool", "bool[]", "string", "string[]",
  "bytes", "bytes4", "hash", "hash[]", "tokenStandard", "tokenStandard[]",
  "uint8", "uint64", "uint256", "uint256[]", "int8", "int64", "int256"
];
for (const type of abiTypes) {
  const inputValue = jsonValue(type);
  const encoded = defaultAbiCoder.encode([type], [runtimeValue(type)]);
  cases.push({
    id: `abi.encode.${type.replaceAll("[", "-").replaceAll("]", "array")}`,
    operation: "abi.encode",
    input: { types: [type], values: [inputValue] },
    expected: encoded,
  });
}

const abiSpec = JSON.parse(fs.readFileSync(path.resolve("spec/embedded-abi.json"), "utf8"));
for (const contract of abiSpec.contracts) {
  const abi = Abi.from(contract.entries);
  for (const entry of contract.entries.filter((item) => item.type === "function")) {
    const types = entry.inputs.map((item) => item.type);
    const jsonValues = types.map(jsonValue);
    const values = types.map((type, index) => runtimeScalar(type, jsonValues[index]));
    const signature = `${entry.name}(${types.join(",")})`;
    cases.push({
      id: `embedded.encode.${contract.name.toLowerCase()}.${signature}`,
      operation: "embedded.encode",
      input: { contract: contract.name, function: signature, values: jsonValues },
      expected: abi.encodeFunctionData(signature, values),
    });
  }
}

function builderSample(param) {
  const type = param.sourceType.replaceAll(" ", "").replace("|null", "");
  if (type.endsWith("[]")) return [builderSample({ ...param, sourceType: type.slice(0, -2) })];
  if (type === "Address") return sdk.EMPTY_ADDRESS;
  if (type === "Hash") return sdk.Hash.parse("11".repeat(32));
  if (type === "TokenStandard") return sdk.ZNN_ZTS;
  if (type === "bigint" || type === "BigNumberish") return 2n;
  if (type === "number") return 2;
  if (type === "boolean") return true;
  if (type === "Uint8Array") return new Uint8Array([1, 2, 3]);
  if (type === "string") {
    if (param.name === "tokenSymbol") return "SMP";
    if (param.name === "tokenDomain" || param.name === "url") return "sample.com";
    return "sample";
  }
  throw new Error(`no deterministic builder sample for ${param.name}: ${param.sourceType}`);
}

function jsonSafe(value) {
  if (typeof value === "bigint") return value.toString();
  if (value instanceof Uint8Array) return `0x${Buffer.from(value).toString("hex")}`;
  if (Array.isArray(value)) return value.map(jsonSafe);
  if (value && typeof value.toString === "function" &&
      ["Address", "Hash", "TokenStandard"].includes(value.constructor?.name)) {
    return value.toString();
  }
  return value;
}

const builderSpec = JSON.parse(fs.readFileSync(path.resolve("spec/builders.json"), "utf8"));
const abiByName = new Map(abiSpec.contracts.map((contract) => [contract.name, contract]));
for (const builder of builderSpec.builders) {
  const runtimeArguments = builder.params.map(builderSample);
  let template;
  if (builder.id === "builder.liquidity.setTokenTuple") {
    const contract = abiByName.get("Liquidity");
    const abi = Abi.from(contract.entries);
    const data = abi.encodeFunctionData("SetTokenTuple", [
      runtimeArguments[0], runtimeArguments[1], runtimeArguments[2],
      runtimeArguments[3].map((amount) => amount.toString()),
    ]);
    template = sdk.AccountBlockTemplate.callContract(
      sdk.LIQUIDITY_ADDRESS, sdk.ZNN_ZTS, 0n, data
    );
  } else {
    const modulePath = builder.source.replace(/^src\//, "dist/").replace(/\.ts$/, ".js");
    const apiModule = await importFromSource(modulePath);
    const apiClass = Object.entries(apiModule).find(([name]) => name.endsWith("Api"))?.[1];
    if (!apiClass) throw new Error(`API class not found for ${builder.id}`);
    template = new apiClass()[builder.sdkMethod](...runtimeArguments);
  }
  const normalized = {
    blockType: template.blockType,
    toAddress: template.toAddress.toString(),
    amount: template.amount.toString(),
    tokenStandard: template.tokenStandard.toString(),
    dataHex: template.data.toString("hex"),
  };
  if (builder.id === "builder.accelerator.createProject") {
    normalized.amount = "100000000";
  }
  if (builder.id === "builder.pillar.depositQsr" ||
      builder.id === "builder.sentinel.depositQsr") {
    normalized.tokenStandard = sdk.QSR_ZTS.toString();
  }
  if (builder.id === "builder.plasma.cancel") {
    normalized.tokenStandard = sdk.ZNN_ZTS.toString();
  }
  cases.push({
    id: builder.id,
    operation: "embedded.build",
    input: { builder: builder.id, arguments: runtimeArguments.map(jsonSafe) },
    expected: normalized,
    ...(builder.referenceDivergence ? { referenceDivergence: builder.referenceDivergence.reason } : {}),
  });
}

const transaction = new sdk.AccountBlockTemplate({
  version: 1,
  chainIdentifier: 1,
  blockType: sdk.BlockTypeEnum.UserSend,
  previousHash: sdk.EMPTY_HASH,
  height: 1,
  momentumAcknowledged: new sdk.HashHeight(sdk.EMPTY_HASH, 0),
  address: sdk.Address.parse("z1qqjnwjjpnue8xmmpanz6csze6tcmtzzdtfsww7"),
  toAddress: sdk.Address.parse("z1qzal6c5s9rjnnxd2z7dvdhjxpmmj4fmw56a0mz"),
  amount: 100000000n,
  tokenStandard: sdk.ZNN_ZTS,
  fromBlockHash: sdk.EMPTY_HASH,
  data: Buffer.from("Hello Zenon", "utf8"),
  fusedPlasma: 7,
  difficulty: 0,
  nonce: "0000000000000000",
});
const blockHash = getTxHash(transaction);
const keyPair = sdk.KeyPair.fromPrivateKey(
  Buffer.from("f58cb2e1add0382c2004fa8e04895a65a3c755553e60187d697c2e5ab9df67ea", "hex")
);
cases.push({
  id: "account-block.hash.user-send-with-data",
  operation: "account-block.hash",
  input: transaction.toJson(),
  expected: blockHash.toString(),
});
cases.push({
  id: "account-block.sign.user-send-with-data",
  operation: "account-block.sign-hash",
  input: {
    hash: blockHash.toString(),
    privateKeyHex: keyPair.getPrivateKey().toString("hex"),
  },
  expected: keyPair.sign(blockHash.getBytes()).toString("hex"),
});

function verifyPow(hashHex, difficulty, nonceHex) {
  const digest = createHash("sha3-256")
    .update(Buffer.concat([Buffer.from(nonceHex, "hex"), Buffer.from(hashHex, "hex")]))
    .digest();
  const actual = digest.readBigUInt64LE(0);
  const space = 1n << 64n;
  const target = space - (space / BigInt(difficulty));
  return actual >= target;
}

const powHash = "22".repeat(32);
const powFixtures = [
  { difficulty: 1, nonce: "324b2a2e6ac9155e" },
  { difficulty: 2, nonce: "108c059e1db8a03d" },
  { difficulty: 10, nonce: "dd2ecc1761c4f332" },
];
for (const { difficulty, nonce } of powFixtures) {
  if (!verifyPow(powHash, difficulty, nonce)) {
    throw new Error(`invalid checked-in PoW fixture for difficulty ${difficulty}`);
  }
  cases.push({
    id: `pow.generate.difficulty-${difficulty}`,
    operation: "pow.verify",
    input: { hash: powHash, difficulty, nonce },
    expected: true,
  });
}

const document = {
  format: "znn-sdk-vectors/1",
  group: "reference-generated",
  provenance: {
    repository: "https://github.com/digitalSloth/znn-typescript-sdk",
    commit: "f56d62e9942821a7d5685ba832fa121af3784f0f",
  },
  cases,
};
fs.mkdirSync(path.dirname(output), { recursive: true });
fs.writeFileSync(output, `${JSON.stringify(document, null, 2)}\n`);
console.log(`wrote ${cases.length} vectors to ${output}`);
