import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_SPEC = importlib.util.spec_from_file_location("znn_spec", ROOT / "tools" / "znn_spec.py")
assert MODULE_SPEC and MODULE_SPEC.loader
znn_spec = importlib.util.module_from_spec(MODULE_SPEC)
MODULE_SPEC.loader.exec_module(znn_spec)


class RepositoryValidationTests(unittest.TestCase):
    def test_checked_in_repository_is_valid(self):
        self.assertEqual(znn_spec.validate_repository(), [])

    def test_example_manifest_passes(self):
        errors = znn_spec.check_manifest(ROOT / "examples" / "target-manifest.example.json")
        self.assertEqual(errors, [])

    def test_missing_core_capability_fails(self):
        manifest = json.loads((ROOT / "examples" / "target-manifest.example.json").read_text())
        del manifest["capabilities"]["primitive.hash"]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(manifest))
            errors = znn_spec.check_manifest(path)
        self.assertIn("missing required capability: primitive.hash", errors)

    def test_rpc_read_level_expands_every_read_method(self):
        manifest = json.loads((ROOT / "examples" / "target-manifest.example.json").read_text())
        manifest["levels"] = ["rpc-read"]
        manifest["capabilities"]["transport.http"] = {"symbol": "rpc.HTTPClient"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps(manifest))
            errors = znn_spec.check_manifest(path)
        self.assertIn("missing required capability: rpc.ledger.getFrontierMomentum", errors)
        self.assertNotIn("missing required capability: rpc.ledger.publishRawTransaction", errors)

    def test_core_includes_hash_height_primitive(self):
        spec = znn_spec.load_json(ROOT / "spec" / "znn-sdk.json")
        required = znn_spec.required_capabilities(spec, ["core"])
        self.assertIn("primitive.hash-height", required)

    def test_contracts_expand_all_builders_and_abi_functions(self):
        spec = znn_spec.load_json(ROOT / "spec" / "znn-sdk.json")
        required = znn_spec.required_capabilities(spec, ["contracts"])
        builder_count = len(znn_spec.load_json(ROOT / "spec" / "builders.json")["builders"])
        abi_count = sum(
            entry["type"] == "function"
            for contract in znn_spec.load_json(ROOT / "spec" / "embedded-abi.json")["contracts"]
            for entry in contract["entries"]
        )
        self.assertEqual(sum(item.startswith("builder.") for item in required), builder_count)
        self.assertEqual(sum(item.startswith("abi.") for item in required), abi_count)

    def test_partial_results_are_allowed_when_not_complete(self):
        errors = znn_spec.check_results(ROOT / "examples" / "results.example.json")
        self.assertEqual(errors, [])

    def test_wrong_result_fails(self):
        results = json.loads((ROOT / "examples" / "results.example.json").read_text())
        results["results"][0]["actual"] = "00"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.json"
            path.write_text(json.dumps(results))
            errors = znn_spec.check_results(path)
        self.assertTrue(any("hash.sha3-256.hello-world" in error for error in errors))


class SourceInventoryTests(unittest.TestCase):
    def test_extracts_multiline_rpc_and_abi(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            api = root / "src" / "api"
            api_embedded = api / "embedded"
            embedded = root / "src" / "embedded"
            model = root / "src" / "model"
            api.mkdir(parents=True)
            api_embedded.mkdir(parents=True)
            embedded.mkdir(parents=True)
            model.mkdir(parents=True)
            (api / "demo.ts").write_text(
                """
                export class DemoApi {
                    async getAll(
                        pageIndex = 0,
                        pageSize: number = 1024
                    ): Promise<DemoList> {
                        this.validateMax(pageSize, 1024, "pageSize");
                        return this.client.sendRequest("demo.getAll", [pageIndex, pageSize]);
                    }
                }
                """
            )
            (embedded / "demo.ts").write_text(
                """
                export class Demo extends EmbeddedContract {
                  protected static readonly definition: string = `
                    [{"type":"function","name":"Run","inputs":[]}]
                  `;
                }
                """
            )
            (api_embedded / "demo.ts").write_text(
                """
                export class DemoApi {
                  run(value: number): AccountBlockTemplate {
                    return AccountBlockTemplate.callContract(
                      DEMO_ADDRESS, ZNN_ZTS, 0n, Demo.encodeCall("Run", [])
                    );
                  }
                }
                """
            )
            (model / "demo.ts").write_text(
                """
                export class DemoModel extends Model {
                  constructor(public value: number) { super(); }
                  static fromJson(json: any): DemoModel {
                    return new DemoModel(json.value);
                  }
                }
                """
            )
            extracted = znn_spec.inventory(root)

        self.assertEqual(extracted["rpc"][0]["sdkMethod"], "getAll")
        self.assertEqual(extracted["rpc"][0]["wireMethod"], "demo.getAll")
        self.assertEqual(extracted["rpc"][0]["params"][0]["sourceType"], "number")
        self.assertEqual(extracted["embeddedAbi"][0]["entries"][0]["name"], "Run")
        self.assertEqual(extracted["builders"][0]["id"], "builder.demo.run")
        self.assertEqual(extracted["modelInventory"]["models"][0]["name"], "DemoModel")


if __name__ == "__main__":
    unittest.main()
