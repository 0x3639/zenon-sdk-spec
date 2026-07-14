#!/usr/bin/env python3
"""Generate exhaustive ABI scalar boundary and rejection vectors."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "conformance" / "vectors" / "abi-boundaries.json"
WORD_BITS = 256


def word(value: int) -> str:
    if value < 0:
        value += 1 << WORD_BITS
    return "0x" + value.to_bytes(32, "big").hex()


def encode_case(case_id: str, type_name: str, value: Any, expected: str) -> dict[str, Any]:
    return {
        "id": case_id, "operation": "abi.encode",
        "input": {"types": [type_name], "values": [value]}, "expected": expected,
    }


def reject_case(case_id: str, types: list[str], values: list[Any]) -> dict[str, Any]:
    return {
        "id": case_id, "operation": "abi.reject",
        "input": {"types": types, "values": values}, "expected": True,
    }


def decode_case(case_id: str, type_name: str, data: str, expected: Any) -> dict[str, Any]:
    return {
        "id": case_id, "operation": "abi.decode",
        "input": {"type": type_name, "data": data}, "expected": expected,
    }


def generate() -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    for size in range(1, 33):
        type_name = f"bytes{size}"
        value = bytes((index % 251) + 1 for index in range(size))
        cases.append(encode_case(
            f"abi.boundary.{type_name}.exact", type_name, "0x" + value.hex(),
            "0x" + value.hex() + "00" * (32 - size),
        ))
        cases.append(reject_case(f"abi.reject.{type_name}.short", [type_name], ["0x" + value[:-1].hex()]))
        cases.append(reject_case(f"abi.reject.{type_name}.long", [type_name], ["0x" + (value + b"\xff").hex()]))

    for width in range(8, 257, 8):
        unsigned = f"uint{width}"
        umax = (1 << width) - 1
        cases.extend([
            encode_case(f"abi.boundary.{unsigned}.min", unsigned, "0", word(0)),
            encode_case(f"abi.boundary.{unsigned}.max", unsigned, str(umax), word(umax)),
            reject_case(f"abi.reject.{unsigned}.negative", [unsigned], ["-1"]),
            reject_case(f"abi.reject.{unsigned}.overflow", [unsigned], [str(1 << width)]),
            decode_case(f"abi.decode.{unsigned}.min", unsigned, word(0), "0"),
            decode_case(f"abi.decode.{unsigned}.max", unsigned, word(umax), str(umax)),
        ])

        signed = f"int{width}"
        imin = -(1 << (width - 1))
        imax = (1 << (width - 1)) - 1
        cases.extend([
            encode_case(f"abi.boundary.{signed}.min", signed, str(imin), word(imin)),
            encode_case(f"abi.boundary.{signed}.max", signed, str(imax), word(imax)),
            reject_case(f"abi.reject.{signed}.underflow", [signed], [str(imin - 1)]),
            reject_case(f"abi.reject.{signed}.overflow", [signed], [str(imax + 1)]),
            decode_case(f"abi.decode.{signed}.min", signed, word(imin), str(imin)),
            decode_case(f"abi.decode.{signed}.max", signed, word(imax), str(imax)),
        ])

    cases.extend([
        encode_case("abi.boundary.bool.false", "bool", False, word(0)),
        encode_case("abi.boundary.bool.true", "bool", True, word(1)),
        decode_case("abi.decode.bool.false", "bool", word(0), False),
        decode_case("abi.decode.bool.true", "bool", word(1), True),
        reject_case("abi.reject.bool.numeric-zero", ["bool"], [0]),
        reject_case("abi.reject.bool.numeric-one", ["bool"], [1]),
        reject_case("abi.reject.bool.string", ["bool"], ["true"]),
        reject_case("abi.reject.arity.missing", ["uint8"], []),
        reject_case("abi.reject.arity.extra", ["uint8"], ["1", "2"]),
        {
            "id": "abi.decode-reject.bool.two", "operation": "abi.decode-reject",
            "input": {"type": "bool", "data": word(2)}, "expected": True,
        },
        {
            "id": "abi.decode-reject.bool.high-byte", "operation": "abi.decode-reject",
            "input": {"type": "bool", "data": "0x01" + "00" * 31}, "expected": True,
        },
    ])
    return {
        "format": "znn-sdk-vectors/1", "group": "abi-boundaries",
        "provenance": {
            "generator": "tools/generate_abi_vectors.py",
            "rule": "Independent 32-byte-word oracle for all integer widths and fixed-byte lengths in the SDK-policy ABI profile.",
        },
        "cases": cases,
    }


def main() -> int:
    document = generate()
    OUTPUT.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(document['cases'])} ABI boundary vectors to {OUTPUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
