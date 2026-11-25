"""Opt-in, network-isolated OCI controls; no paid inference or model downloads."""

import json
import os
from pathlib import Path
import tempfile
import unittest

from native_harness import Runtime, freeze, run_scenario
from tsc_support.native_contract import effective

IMAGE = os.environ.get("TSC_NATIVE_TEST_IMAGE")
HERE = Path(__file__).resolve().parent


@unittest.skipUnless(IMAGE, "set TSC_NATIVE_TEST_IMAGE to a reviewed local image ID")
class NativeRuntime(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tsc-native-control-")
        self.output = Path(self.temp.name).resolve()
        root = HERE.parent / "assets/native-example"
        profile = json.loads((root / "container-tests.json").read_text())
        profile["native"]["image"] = IMAGE
        profile["native"]["limits"].update(
            scenario_seconds=25, request_seconds=5, idle_seconds=3
        )
        self.config = effective(profile, "codex")
        self.profile, self.plan = freeze(
            root, profile, self.config, ["agent"], self.output
        )
        self.runtime = Runtime("docker", self.config, self.output)

    def tearDown(self):
        cleanup = self.runtime.cleanup()
        self.assertTrue(cleanup["complete"], cleanup)
        self.temp.cleanup()

    def test_native_without_provider_cannot_pass_and_retains_verifier(self):
        self.runtime.internal = "none"
        s = self.profile["suites"]["agent"]["native_scenarios"][0]
        result = run_scenario(self.runtime, s, 0)
        self.assertTrue(result.get("source_access"), result)
        self.assertNotEqual(result["state"], "PASS")
        self.assertTrue((self.output / "scenario-0/verifier.json").exists())
        self.assertTrue((self.output / "scenario-0/after.json").exists())
        self.assertTrue(result.get("preserved"), result)

    def test_relay_secret_is_not_mounted_in_client_and_rejection_is_offline(self):
        self.runtime.start_relay("fixture-only-not-a-credential")
        probe = """import json, urllib.request, urllib.error
from pathlib import Path
assert not Path('/secret').exists()
for body in [
    {'model': 'undeclared'},
    {'model': model, 'input': [{'role': 'user', 'content': [
        {'type': 'input_image', 'image_url': 'https://asset.example/image.png'}]}]},
    {'model': model, 'input': [{'type': 'item_reference', 'id': 'stored-fixture'}]},
]:
    request=urllib.request.Request('http://relay:8080/v1/responses',
        data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
    try:
        urllib.request.urlopen(request,timeout=3)
    except urllib.error.HTTPError as error:
        assert error.code == 400
    else:
        raise SystemExit(1)
print('relay-boundary-control-pass')
"""
        probe = "model = " + repr(self.config["model"]) + "\n" + probe
        result = self.runtime.job(
            "relay-control", [], ["python3", "-c", probe], network=self.runtime.internal
        )
        self.assertEqual(result["exit_code"], 0, result)
        ledger = json.loads((self.output / "budget/ledger.json").read_text())
        self.assertEqual(ledger["requests"], 0)
        self.assertNotIn("fixture-only-not-a-credential", json.dumps(ledger))


if __name__ == "__main__":
    unittest.main()
