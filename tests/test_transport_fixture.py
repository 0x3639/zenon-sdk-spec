import importlib.util
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_SPEC = importlib.util.spec_from_file_location(
    "transport_fixture", ROOT / "tools" / "transport_fixture.py"
)
assert MODULE_SPEC and MODULE_SPEC.loader
transport_fixture = importlib.util.module_from_spec(MODULE_SPEC)
MODULE_SPEC.loader.exec_module(transport_fixture)


class TransportFixtureTests(unittest.TestCase):
    def test_http_and_websocket_transcript_matches_vectors(self):
        try:
            result = transport_fixture.run_self_test()
        except PermissionError as error:
            self.skipTest(f"local socket binding is not permitted in this sandbox: {error}")
        vectors = json.loads(
            (ROOT / "conformance" / "vectors" / "transport.json").read_text()
        )["cases"]
        by_id = {case["id"]: case for case in vectors}

        self.assertEqual(
            result["httpRead"]["request"],
            by_id["transport.json-rpc.positional-read"]["expected"],
        )
        self.assertEqual(result["httpRead"]["response"]["result"], {"count": 0, "list": []})
        self.assertEqual(
            result["httpError"]["response"]["error"],
            by_id["transport.error.normalization"]["input"]["error"],
        )
        self.assertIs(
            result["httpPublish"]["response"]["result"],
            by_id["transport.publish.success-null"]["expected"],
        )
        self.assertEqual(
            result["httpPagination"]["response"]["error"],
            by_id["transport.pagination.page-size-error"]["expected"],
        )
        self.assertEqual(
            result["websocket"]["request"]["params"],
            by_id["transport.subscription.address"]["expected"],
        )
        notification = result["websocket"]["messages"][1]
        self.assertEqual(notification["method"], "ledger.subscription")
        self.assertEqual(
            notification["params"],
            by_id["transport.subscription.notification"]["input"]["params"],
        )
        reconnect = result["websocketReconnect"]["messages"]
        self.assertEqual(
            {"subscription": reconnect[0]["result"], "updateHeight": reconnect[1]["params"]["result"][0]["height"]},
            by_id["transport.websocket.reconnect"]["expected"],
        )
        self.assertEqual(len(result["transcript"]), 14)


if __name__ == "__main__":
    unittest.main()
