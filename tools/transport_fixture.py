#!/usr/bin/env python3
"""Local HTTP/WebSocket JSON-RPC fixture for SDK transport conformance."""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import os
import socket
import socketserver
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


ADDRESS = "z1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqsggv2f"
READ_METHOD = "ledger.getAccountBlocksByPage"
ERROR_METHOD = "ledger.getFrontierMomentum"
SUBSCRIBE_METHOD = "ledger.subscribe"
PUBLISH_METHOD = "ledger.publishRawTransaction"
NOTIFICATION_METHOD = "ledger.subscription"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def rpc_result(request: dict[str, Any], result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request["id"], "result": result}


def rpc_error(request: dict[str, Any]) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0", "id": request["id"],
        "error": {"code": -32000, "message": "node unavailable", "data": {"retry": True}},
    }


class FixtureState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.transcript: list[dict[str, Any]] = []

    def record(self, transport: str, direction: str, message: Any) -> None:
        with self.lock:
            self.transcript.append({"transport": transport, "direction": direction, "message": message})


def make_http_handler(state: FixtureState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            try:
                length = int(self.headers.get("Content-Length", "0"))
                request = json.loads(self.rfile.read(length))
                state.record("http", "request", request)
                if request.get("jsonrpc") != "2.0" or not isinstance(request.get("params"), list):
                    response = {
                        "jsonrpc": "2.0", "id": request.get("id"),
                        "error": {"code": -32600, "message": "invalid request"},
                    }
                elif request.get("method") == ERROR_METHOD:
                    response = rpc_error(request)
                elif request.get("method") == READ_METHOD:
                    if len(request["params"]) >= 3 and request["params"][2] > 1024:
                        response = {
                            "jsonrpc": "2.0", "id": request["id"],
                            "error": {"code": -32000, "message": "page-size parameter is too big"},
                        }
                    else:
                        response = rpc_result(request, {"count": 0, "list": []})
                elif request.get("method") == PUBLISH_METHOD:
                    response = rpc_result(request, None)
                else:
                    response = {
                        "jsonrpc": "2.0", "id": request.get("id"),
                        "error": {"code": -32601, "message": "method not found"},
                    }
                state.record("http", "response", response)
                encoded = json.dumps(response, separators=(",", ":")).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)
            except Exception as error:  # pragma: no cover - defensive server boundary
                self.send_error(500, str(error))

        def log_message(self, _format: str, *_args: Any) -> None:
            return

    return Handler


def read_exact(stream: socket.socket, size: int) -> bytes:
    output = bytearray()
    while len(output) < size:
        chunk = stream.recv(size - len(output))
        if not chunk:
            raise EOFError("socket closed")
        output.extend(chunk)
    return bytes(output)


def read_frame(stream: socket.socket) -> tuple[int, bytes]:
    first, second = read_exact(stream, 2)
    opcode = first & 0x0F
    masked = bool(second & 0x80)
    length = second & 0x7F
    if length == 126:
        length = struct.unpack("!H", read_exact(stream, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", read_exact(stream, 8))[0]
    mask = read_exact(stream, 4) if masked else b""
    payload = bytearray(read_exact(stream, length))
    if masked:
        for index in range(length):
            payload[index] ^= mask[index % 4]
    return opcode, bytes(payload)


def frame(payload: bytes, *, masked: bool = False, opcode: int = 1) -> bytes:
    length = len(payload)
    head = bytearray([0x80 | opcode])
    mask_flag = 0x80 if masked else 0
    if length < 126:
        head.append(mask_flag | length)
    elif length <= 0xFFFF:
        head.append(mask_flag | 126)
        head.extend(struct.pack("!H", length))
    else:
        head.append(mask_flag | 127)
        head.extend(struct.pack("!Q", length))
    if masked:
        key = b"\x11\x22\x33\x44"
        head.extend(key)
        payload = bytes(value ^ key[index % 4] for index, value in enumerate(payload))
    return bytes(head) + payload


def make_ws_handler(state: FixtureState) -> type[socketserver.BaseRequestHandler]:
    class Handler(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            stream: socket.socket = self.request
            headers = bytearray()
            while b"\r\n\r\n" not in headers:
                headers.extend(stream.recv(4096))
            lines = headers.decode("latin1").split("\r\n")
            values = {
                key.strip().lower(): value.strip()
                for line in lines[1:] if ":" in line
                for key, value in [line.split(":", 1)]
            }
            accept = base64.b64encode(
                hashlib.sha1((values["sec-websocket-key"] + WS_GUID).encode()).digest()
            ).decode()
            stream.sendall(
                ("HTTP/1.1 101 Switching Protocols\r\n"
                 "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                 f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode()
            )
            opcode, payload = read_frame(stream)
            if opcode != 1:
                return
            request = json.loads(payload)
            state.record("websocket", "request", request)
            if request.get("method") != SUBSCRIBE_METHOD or request.get("params") != ["accountBlocksByAddress", ADDRESS]:
                response = {
                    "jsonrpc": "2.0", "id": request.get("id"),
                    "error": {"code": -32602, "message": "invalid subscription parameters"},
                }
                state.record("websocket", "response", response)
                stream.sendall(frame(json.dumps(response, separators=(",", ":")).encode()))
                return
            response = rpc_result(request, "sub-1")
            notification = {
                "jsonrpc": "2.0", "method": NOTIFICATION_METHOD,
                "params": {"subscription": "sub-1", "result": [{"height": 42}]},
            }
            for direction, message in (("response", response), ("notification", notification)):
                state.record("websocket", direction, message)
                stream.sendall(frame(json.dumps(message, separators=(",", ":")).encode()))

    return Handler


class ThreadingTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class LocalHTTPServer(ThreadingHTTPServer):
    """HTTP server that avoids a reverse-DNS lookup during localhost binding."""

    def server_bind(self) -> None:
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port


class TransportFixture:
    def __init__(self) -> None:
        self.state = FixtureState()
        self.http = LocalHTTPServer(("127.0.0.1", 0), make_http_handler(self.state))
        self.websocket = ThreadingTCPServer(("127.0.0.1", 0), make_ws_handler(self.state))
        self.threads = [
            threading.Thread(target=self.http.serve_forever, daemon=True),
            threading.Thread(target=self.websocket.serve_forever, daemon=True),
        ]

    @property
    def http_url(self) -> str:
        return f"http://127.0.0.1:{self.http.server_port}"

    @property
    def websocket_url(self) -> str:
        return f"ws://127.0.0.1:{self.websocket.server_address[1]}"

    def start(self) -> None:
        for thread in self.threads:
            thread.start()

    def close(self) -> None:
        self.http.shutdown()
        self.websocket.shutdown()
        self.http.server_close()
        self.websocket.server_close()
        for thread in self.threads:
            thread.join(timeout=2)


def http_call(port: int, request: dict[str, Any]) -> dict[str, Any]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    connection.request("POST", "/", json.dumps(request), {"Content-Type": "application/json"})
    response = connection.getresponse()
    if response.status != 200:
        raise RuntimeError(f"HTTP fixture status {response.status}")
    value = json.loads(response.read())
    connection.close()
    return value


def websocket_calls(port: int, request: dict[str, Any]) -> list[dict[str, Any]]:
    stream = socket.create_connection(("127.0.0.1", port), timeout=3)
    key = base64.b64encode(os.urandom(16)).decode()
    stream.sendall(
        (f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
         "Upgrade: websocket\r\nConnection: Upgrade\r\n"
         f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode()
    )
    response = bytearray()
    while b"\r\n\r\n" not in response:
        response.extend(stream.recv(4096))
    if not response.startswith(b"HTTP/1.1 101"):
        raise RuntimeError(response.decode("latin1"))
    stream.sendall(frame(json.dumps(request, separators=(",", ":")).encode(), masked=True))
    messages = []
    for _ in range(2):
        opcode, payload = read_frame(stream)
        if opcode != 1:
            raise RuntimeError(f"unexpected WebSocket opcode {opcode}")
        messages.append(json.loads(payload))
    stream.close()
    return messages


def run_self_test() -> dict[str, Any]:
    fixture = TransportFixture()
    fixture.start()
    try:
        read_request = {
            "jsonrpc": "2.0", "id": 7, "method": READ_METHOD,
            "params": [ADDRESS, 0, 25],
        }
        error_request = {"jsonrpc": "2.0", "id": 8, "method": ERROR_METHOD, "params": []}
        subscription_request = {
            "jsonrpc": "2.0", "id": 9, "method": SUBSCRIBE_METHOD,
            "params": ["accountBlocksByAddress", ADDRESS],
        }
        read_response = http_call(fixture.http.server_port, read_request)
        error_response = http_call(fixture.http.server_port, error_request)
        publish_request = {
            "jsonrpc": "2.0", "id": 10, "method": PUBLISH_METHOD, "params": [{}],
        }
        pagination_request = {
            "jsonrpc": "2.0", "id": 11, "method": READ_METHOD,
            "params": [ADDRESS, 0, 1025],
        }
        publish_response = http_call(fixture.http.server_port, publish_request)
        pagination_response = http_call(fixture.http.server_port, pagination_request)
        websocket_messages = websocket_calls(fixture.websocket.server_address[1], subscription_request)
        reconnect_request = {**subscription_request, "id": 12}
        reconnect_messages = websocket_calls(fixture.websocket.server_address[1], reconnect_request)
        return {
            "httpRead": {"request": read_request, "response": read_response},
            "httpError": {"request": error_request, "response": error_response},
            "httpPublish": {"request": publish_request, "response": publish_response},
            "httpPagination": {"request": pagination_request, "response": pagination_response},
            "websocket": {"request": subscription_request, "messages": websocket_messages},
            "websocketReconnect": {"request": reconnect_request, "messages": reconnect_messages},
            "transcript": fixture.state.transcript,
        }
    finally:
        fixture.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        print(json.dumps(run_self_test(), indent=2))
        return 0
    fixture = TransportFixture()
    fixture.start()
    print(json.dumps({"http": fixture.http_url, "websocket": fixture.websocket_url}), flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        fixture.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
