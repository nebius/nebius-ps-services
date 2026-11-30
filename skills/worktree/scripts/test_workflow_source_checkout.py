"""Current document inputs belong to the registered canonical checkout."""

import copy
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_workflow_program as fixtures
import workflow_program as program
from workflow_state import digest, write


class SourceCheckoutTests(unittest.TestCase):
    def test_current_input_reader_selects_revised_integration_not_old_outer(self):
        fixture = fixtures.SourceTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        integration = root / "integration"
        shutil.copytree(fixture.project, integration)
        definition = fixture.program()
        manifest = copy.deepcopy(fixture.manifest)
        manifest["planning"] = fixture.planning(definition)
        relative = "docs/contracts/revised-manifest.json"
        data = json.dumps(manifest).encode()
        (integration / relative).write_bytes(data)
        inputs = {"manifest": relative, "manifest_sha256": hashlib.sha256(data).hexdigest(),
                  "program_sha256": digest(definition)}
        run = root / "run"
        write(run / "program" / (digest(definition) + ".json"), definition)
        snapshot = {"inputs": inputs}
        with mock.patch.object(program, "accepted", return_value=(
                {"project_root": str(fixture.project)}, {}, snapshot)), \
                mock.patch("workflow_impact.spec_checkout", return_value=integration) as resolve:
            observed = program.verify_inputs(run, fixture.project)
        resolve.assert_called_once_with(run, fixture.project, execution_id=None)
        self.assertEqual(observed["definition"], definition)
        self.assertEqual(observed["bundle"]["sha256"], inputs["manifest_sha256"])
        self.assertFalse((fixture.project / relative).exists())


if __name__ == "__main__":
    unittest.main()
