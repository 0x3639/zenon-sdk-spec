# Porting guide

Implement in dependency order:

1. exact byte/integer helpers and SHA3-256;
2. `Hash`, `Address`, `TokenStandard`, and `HashHeight`;
3. JSON models, keeping large amounts out of floating-point types;
4. positional JSON-RPC transport and read APIs;
5. 32-byte-word ABI encoding and embedded contract builders;
6. BIP39, SLIP-0010 Ed25519 derivation, signing, and key files;
7. account block preparation, PoW, signing, publishing, and subscriptions.

Use `spec/models.json` for field and wire-path mappings. Inheritance is explicit;
`wireConstructor` captures nested cases such as accelerator phases. Use
`spec/builders.json` rather than translating TypeScript source expressions—the
two reviewed reference defects already have corrected normative entries.

Use idiomatic public names in the target language. The canonical IDs in the
manifest are the cross-language correspondence layer.

The most common compatibility failures are using Keccak-256 instead of
SHA3-256, losing precision in JSON amounts, encoding numeric values in native
endianness, treating RPC parameters as named objects, or signing a block before
its PoW fields are final.

Run core vectors as soon as primitives exist. Add a target manifest gradually;
claim a level only after every requirement expanded by that level is mapped and
its deterministic vectors pass.
