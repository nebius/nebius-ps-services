"""Real-Git authored-source amendments; external classifier seams are explicit."""

import copy
import hashlib
import json
import unittest
from pathlib import Path
from unittest import mock

import workflow_execution as engine
import workflow_pending_source as pending
import workflow_revision as revision
import workflow_source_amendment as amendment
import workflow_source_revision as source
from test_workflow_source_revision import SourceFixture
from workflow_objectives import validate_run
from workflow_state import WorkflowError, digest, read, write


class AmendmentFixture(SourceFixture):
    manifest_name = "docs/contracts/design-extractions/fixture/manifest.json"
    metadata_name = "docs/reports/provenance.json"
    next_manifest = "docs/contracts/design-extractions/fixture/manifest.v2.json"

    def extra_bundle_files(self):
        metadata = {"archive": "immutable historical origin", "historical_generation": 1, "files": [{
            "active": "contracts/contract.json", "active_sha256": self.manifest["sources"][0]["sha256"],
            "source_sha256": self.manifest["sources"][0]["sha256"]}]}
        raw = json.dumps(metadata).encode()
        self.manifest["sources"].append({"path": self.metadata_name, "sha256": hashlib.sha256(raw).hexdigest(),
            "authority": "informative", "role": "context", "ids": [], "references": [], "id_field": None})
        return {self.metadata_name: raw}

    def setUp(self):
        super().setUp()
        self.prepared = self.prepare()
        self.author(self.prepared)
        self.directory = revision._directory(self.run, "SLICE-001", self.prepared["revision_id"], "source")
        self.prepare_bytes = (self.directory / "prepare.json").read_bytes()
        self.control_bytes = self.repair._control_path(self.run, "SLICE-001").read_bytes()
        self.original_manifest = (self.integration / self.manifest_name).read_bytes()
        self.authored = {name: (self.integration / name).read_bytes() for name in (
            "docs/contracts/contract.json", "docs/contracts/manifest.v2.json", "docs/requirements.md", "docs/design.md", self.metadata_name)}
        self.amendment_path = self.run / "context/source-amendment.json"
        candidate_copy = self.run / "context/obsolete-manifest.json"
        candidate_copy.write_bytes(self.authored["docs/contracts/manifest.v2.json"])
        candidate_copy.chmod(0o600)
        write(self.amendment_path, {"schema": amendment.DECLARATION, "revision_id": self.prepared["revision_id"],
            "prepare_sha256": self.prepared["sha256"], "publication_id": "source-fixture", "next_manifest": self.next_manifest,
            "obsolete_manifest_copy": {"reference": "context/obsolete-manifest.json", "sha256": hashlib.sha256(candidate_copy.read_bytes()).hexdigest()},
            "metadata": {"path": self.metadata_name, "digests": [{"pointer": "/files/0/active_sha256", "source": "docs/contracts/contract.json"}]},
            "reason": "Keep maintained digests current without a manifest hash cycle."})

    def observe(self, **kwargs):
        return amendment.authored_source_context(self.run, "SLICE-001", self.session, self.amendment_path, **kwargs)

    def authority(self, context):
        # Real count/parent linkage and actual observation verification belong to
        # the classifier suite, which uses this same unmodified Git fixture.
        return mock.patch.object(self.repair, "prepared_authored_source_authority", create=True,
            return_value={"event_id": "a" * 64, "classification_id": "b" * 64, "dispatch_id": "c" * 64,
                          "authored_source_context": context})

    def amend(self):
        return amendment.amend_prepared_source(self.run, "SLICE-001", "b" * 64, "c" * 64, self.session)

    def apply_amendment(self, receipt):
        coordinator = engine._load_coordinator(self.run, "SLICE-001")
        value = amendment.metadata_value(self.run, coordinator, self.prepared, receipt)
        (self.integration / self.metadata_name).write_text(json.dumps(value))
        candidate = json.loads(self.authored["docs/contracts/manifest.v2.json"])
        for row in candidate["sources"]:
            if row["path"] == self.metadata_name:
                row["sha256"] = hashlib.sha256((self.integration / self.metadata_name).read_bytes()).hexdigest()
        (self.integration / self.next_manifest).write_text(json.dumps(candidate))
        (self.integration / "docs/contracts/manifest.v2.json").unlink()
        review = read(self.review_path)
        review["files"].pop("docs/contracts/manifest.v2.json")
        review["files"][self.next_manifest] = {"before": None, "after": source.file_record(self.integration, self.next_manifest)}
        review["files"][self.metadata_name] = {"before": receipt["context"]["authored_files"][self.metadata_name],
                                              "after": source.file_record(self.integration, self.metadata_name)}
        review["validation_observation"] = str(self.run / "context/validation-success.json")
        write(self.review_path, review)

    def validation(self):
        return mock.patch.object(self.repair, "verify_authored_source_validation", create=True,
            return_value={"schema": "synthetic-classifier-validation-seam", "sha256": "e" * 64})

    def preserved(self):
        self.assertEqual((self.directory / "prepare.json").read_bytes(), self.prepare_bytes)
        self.assertEqual(self.repair._control_path(self.run, "SLICE-001").read_bytes(), self.control_bytes)
        self.assertEqual((self.integration / self.manifest_name).read_bytes(), self.original_manifest)


class SourceAmendmentTests(AmendmentFixture):
    def test_counted_amendment_then_original_seal_replays_without_rewriting_preparation(self):
        proof = self.observe()
        with self.authority(proof), self.validation():
            receipt = self.amend()
            self.assertEqual(self.amend(), receipt)
            self.assertEqual(self.observe(admitted=proof), proof)
            self.assertEqual(revision.observe_pending_revision(self.run, "SLICE-001"), self.prepared)
            self.assertEqual({name: (self.integration / name).read_bytes() for name in self.authored}, self.authored)
            self.apply_amendment(receipt)
            with self.assertRaises((WorkflowError, engine.ExecutionError, FileNotFoundError)):
                self.observe(admitted=proof)
            sealed = self.seal()
            self.assertEqual(self.seal(), sealed)
            self.assertEqual(sealed["replacement"]["amendment_sha256"], receipt["sha256"])
            self.assertEqual(sealed["replacement"]["inputs"]["manifest"], self.next_manifest)
            self.assertEqual(sealed["replacement"]["affected_obligations"], ["AC-001", "AC-002", "AC-003"])
            self.assertEqual(len(validate_run(self.run)[1]["revisions"]), 2)
            self.preserved()

    def test_reviewed_helper_adoption_is_exact_and_writes_no_product_bytes(self):
        before = pending._original_identities(self.run, "SLICE-001", self.prepared)
        changed = str(Path(amendment.__file__).resolve())
        after = {**before, changed: "f" * 64}
        review_path = self.run / "context/authored-helper-review.json"
        write(review_path, {"schema": pending.REVIEW, "revision_id": self.prepared["revision_id"],
            "prepare_sha256": self.prepared["sha256"], "previous_adoption_sha256": None,
            "files": {changed: {"before": before[changed], "after": "f" * 64}},
            "code_review": "passed", "security_review": "passed",
            "checks": [{"command": "Synthetic exact helper identity change", "outcome": "passed"}]})
        with mock.patch("workflow_impact._identity_files", return_value=after):
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                self.observe()
            proof = self.observe(helper_review=review_path)
            with self.authority(proof), self.validation():
                self.amend()
                self.assertEqual(self.observe(admitted=proof), proof)
                self.assertEqual(revision.observe_pending_revision(self.run, "SLICE-001"), self.prepared)
                self.preserved()

    def test_invalid_scope_metadata_pointer_and_foreign_publication_are_denied(self):
        original = read(self.amendment_path)
        for mutate in (
            lambda x: x.update(next_manifest="docs/contracts/unsafe.json"),
            lambda x: x.update(publication_id="missing-publication"),
            lambda x: x["metadata"]["digests"][0].update(pointer="/archive"),
            lambda x: x["metadata"]["digests"][0].update(pointer="/files/0/source_sha256"),
            lambda x: x["metadata"]["digests"][0].update(source=self.manifest_name),
            lambda x: x["metadata"]["digests"].append(x["metadata"]["digests"][0].copy()),
            lambda x: x["metadata"].update(path="docs/contracts/contract.json"),
        ):
            value = copy.deepcopy(original)
            mutate(value)
            write(self.amendment_path, value)
            with self.assertRaises((WorkflowError, engine.ExecutionError, FileNotFoundError)):
                self.observe()
            self.assertFalse((self.directory / "amendment.json").exists())
        write(self.amendment_path, original)
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            amendment.authored_source_context(self.run, "SLICE-001", "foreign", self.amendment_path)
        self.preserved()

    def test_changed_authored_metadata_or_original_candidate_denies(self):
        proof = self.observe()
        for name in ("docs/contracts/contract.json", self.metadata_name, "docs/contracts/manifest.v2.json"):
            path = self.integration / name
            path.write_bytes(self.authored[name] + b"\n")
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                self.observe(admitted=proof)
            path.write_bytes(self.authored[name])
        (self.directory / "commit.json").write_text("{}")
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            self.observe()
        self.preserved()

    def test_missing_authority_or_changed_receipt_and_declaration_deny(self):
        proof = self.observe()
        with mock.patch.object(self.repair, "prepared_authored_source_authority", create=True,
                               side_effect=self.repair.RepairControlError("REPAIR_NOT_AUTHORIZED", "No counted child")):
            with self.assertRaises(engine.ExecutionError) as raised:
                self.amend()
            self.assertEqual(raised.exception.code, "REPAIR_NOT_AUTHORIZED")
        with self.authority(proof):
            self.amend()
            path = self.directory / "amendment.json"
            before = path.read_bytes()
            receipt = read(path)
            receipt["context"]["authored_files"]["docs/contracts/contract.json"]["sha256"] = "0" * 64
            receipt["sha256"] = digest({key: value for key, value in receipt.items() if key != "sha256"})
            write(path, receipt)
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                revision.observe_pending_revision(self.run, "SLICE-001")
            path.write_bytes(before)
            declaration = read(self.amendment_path)
            declaration["reason"] = "Changed immutable explanation"
            write(self.amendment_path, declaration)
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                revision.observe_pending_revision(self.run, "SLICE-001")
        self.preserved()

    def test_interrupted_amendment_publishes_once_and_keeps_original_proof(self):
        proof = self.observe()
        original = source._save

        def interrupted(path, value):
            result = original(path, value)
            if value["schema"] == amendment.AMENDMENT:
                raise RuntimeError("Synthetic interruption after immutable amendment")
            return result

        with self.authority(proof):
            with mock.patch.object(source, "_save", side_effect=interrupted), self.assertRaises(RuntimeError):
                self.amend()
            receipt = self.amend()
            self.assertEqual(self.observe(admitted=proof), proof)
            self.assertEqual(receipt, read(self.directory / "amendment.json"))
            self.preserved()

    def test_derived_metadata_only_and_original_validator_gate_before_commit(self):
        proof = self.observe()
        with self.authority(proof), self.validation():
            receipt = self.amend()
            self.apply_amendment(receipt)
            path = self.integration / self.metadata_name
            original = path.read_bytes()
            value = json.loads(original)
            value["archive"] = "changed historical origin"
            path.write_text(json.dumps(value))
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                self.seal()
            path.write_bytes(original)
            value = json.loads(original)
            value["historical_generation"] = True
            path.write_text(json.dumps(value))
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                amendment.verify_authored_replacement(self.run, engine._load_coordinator(self.run, "SLICE-001"),
                                                     self.prepared, receipt)
            path.write_bytes(original)
            with mock.patch.object(self.repair, "verify_authored_source_validation",
                                   side_effect=self.repair.RepairControlError("REPAIR_NOT_AUTHORIZED", "Original check still fails")):
                with self.assertRaises(engine.ExecutionError):
                    self.seal()
            self.assertFalse((self.directory / "commit.json").exists())
            self.assertEqual(engine.head(self.integration), self.parent)
            sealed = self.seal()
            self.assertEqual(sealed["replacement"]["amendment_sha256"], receipt["sha256"])

    def test_prepared_metadata_mode_is_checked_independently_of_working_tree_mode(self):
        original = revision._raw_git

        def executable_metadata(integration, *args):
            value = original(integration, *args)
            if args[0] == "ls-tree" and args[-1] == self.metadata_name:
                return value.replace(b"100644 blob ", b"100755 blob ", 1)
            return value

        # Exact Git-entry seam simulates core.filemode=false hiding an old
        # executable mode; all current bytes and original Git queries stay real.
        with mock.patch.object(revision, "_raw_git", side_effect=executable_metadata):
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                self.observe()
        self.assertFalse((self.directory / "amendment.json").exists())
        self.preserved()

    def test_deleted_amendment_blocks_objective_and_carry_history(self):
        from workflow_source_obligations import carried_verification_required
        proof = self.observe()
        with self.authority(proof), self.validation():
            receipt = self.amend()
            self.apply_amendment(receipt)
            self.seal()
            path = self.directory / "amendment.json"
            original = path.read_bytes()
            path.unlink()
            try:
                for observe in (lambda: validate_run(self.run), lambda: carried_verification_required(
                        self.run, "SLICE-001", self.env_dispatch["dispatch_id"])):
                    with self.subTest(reader=observe), self.assertRaises((WorkflowError, engine.ExecutionError, FileNotFoundError)):
                        observe()
            finally:
                path.write_bytes(original)
                path.chmod(0o600)
            self.preserved()


class MetadataPointerTests(unittest.TestCase):
    def test_rfc6901_existing_digest_leaves_and_bounded_json(self):
        value = {"a/b": {"~1": ["a" * 64]}, "other": "immutable"}
        parent, key = amendment._leaf(value, "/a~1b/~01/0")
        self.assertEqual(parent[key], "a" * 64)
        for pointer in ("", "/a~2b", "/a~1b/~01/00", "/a~1b/~01/-", "/other", "/missing"):
            with self.assertRaises(WorkflowError):
                amendment._leaf(value, pointer)
        for raw in (b'{"a":1,"a":2}', b'{"a":NaN}', b'[]', b' ' * (4 * 1024 * 1024 + 1)):
            with self.assertRaises(WorkflowError):
                amendment._json(raw)
