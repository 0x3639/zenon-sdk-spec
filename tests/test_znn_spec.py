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
MODULE_ABI_SPEC = importlib.util.spec_from_file_location(
    "generate_abi_vectors", ROOT / "tools" / "generate_abi_vectors.py"
)
assert MODULE_ABI_SPEC and MODULE_ABI_SPEC.loader
generate_abi_vectors = importlib.util.module_from_spec(MODULE_ABI_SPEC)
MODULE_ABI_SPEC.loader.exec_module(generate_abi_vectors)


class RepositoryValidationTests(unittest.TestCase):
    def test_checked_in_repository_is_valid(self):
        self.assertEqual(znn_spec.validate_repository(), [])

    def test_repository_has_restored_stable_status(self):
        spec = znn_spec.load_json(ROOT / "spec" / "znn-sdk.json")
        self.assertEqual(spec["status"], "stable")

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

    def test_every_requirement_and_operation_has_authority_profile(self):
        profiles = znn_spec.load_json(ROOT / "spec" / "profiles.json")
        spec = znn_spec.load_json(ROOT / "spec" / "znn-sdk.json")
        api = znn_spec.load_json(ROOT / "spec" / "api-surface.json")
        operations = {
            operation["id"]
            for namespace in api["namespaces"]
            for operation in namespace["operations"]
        }
        self.assertEqual(set(profiles["requirements"]), set(spec["requirements"]))
        self.assertEqual(set(profiles["operations"]), operations)

    def test_every_normative_claim_has_valid_provenance(self):
        spec = znn_spec.load_json(ROOT / "spec" / "znn-sdk.json")
        rpc = znn_spec.load_json(ROOT / "spec" / "rpc.json")
        abi = znn_spec.load_json(ROOT / "spec" / "embedded-abi.json")
        models = znn_spec.load_json(ROOT / "spec" / "models.json")
        builders = znn_spec.load_json(ROOT / "spec" / "builders.json")
        protocol = znn_spec.load_json(ROOT / "spec" / "protocol.json")
        api = znn_spec.load_json(ROOT / "spec" / "api-surface.json")
        provenance = znn_spec.load_json(ROOT / "spec" / "provenance.json")
        expected = znn_spec.provenance_claim_ids(
            spec, rpc, abi, models, builders, protocol, api,
        )
        self.assertEqual({item["id"] for item in provenance["items"]}, expected)
        for item in provenance["items"]:
            sources = {evidence["source"] for evidence in item["evidence"]}
            if item["classification"] == "node-proven":
                self.assertIn("go-zenon", sources, item["id"])
            elif item["classification"] == "standard-proven":
                self.assertIn("external-standard", sources, item["id"])
            elif item["classification"] == "sdk-policy":
                self.assertIn("spec-policy", sources, item["id"])
            elif item["classification"] == "cross-checked":
                self.assertGreaterEqual(len(sources), 2, item["id"])

    def test_model_vectors_cover_every_model_and_wire_path(self):
        models = znn_spec.load_json(ROOT / "spec" / "models.json")["models"]
        vectors = znn_spec.load_json(ROOT / "conformance" / "vectors" / "models.json")["cases"]
        by_model = {case["input"]["model"]: case for case in vectors}
        self.assertEqual(set(by_model), {model["name"] for model in models})
        covered = 0
        for model in models:
            paths = model.get("observedJsonPaths") or [field["wire"]["key"] for field in model["fields"]]
            for path in paths:
                self.assertTrue(
                    znn_spec.object_has_path(by_model[model["name"]]["expected"], path),
                    f"{model['name']}.{path}",
                )
                covered += 1
        self.assertEqual(covered, 344)

    def test_abi_boundary_matrix_is_complete_and_reproducible(self):
        checked_in = znn_spec.load_json(
            ROOT / "conformance" / "vectors" / "abi-boundaries.json"
        )
        self.assertEqual(checked_in, generate_abi_vectors.generate())
        self.assertEqual(len(checked_in["cases"]), 491)
        ids = {case["id"] for case in checked_in["cases"]}
        for width in range(8, 257, 8):
            for type_name in (f"uint{width}", f"int{width}"):
                self.assertIn(f"abi.boundary.{type_name}.min", ids)
                self.assertIn(f"abi.boundary.{type_name}.max", ids)
                self.assertIn(f"abi.decode.{type_name}.min", ids)
                self.assertIn(f"abi.decode.{type_name}.max", ids)
        for size in range(1, 33):
            self.assertIn(f"abi.boundary.bytes{size}.exact", ids)
            self.assertIn(f"abi.reject.bytes{size}.short", ids)
            self.assertIn(f"abi.reject.bytes{size}.long", ids)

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
