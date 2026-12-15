"""Actual TypeScript parser regressions for the retained prior API comparison.

Run with unittest discover -s tests/slice021 -p test_prior_api_members.py after
installing the locked frontend/tools/openapi dependencies. No generator output,
prior baseline or corpus is changed by these disposable negative fixtures.
"""

import json
import shutil
import subprocess
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

__test__ = False

ASA_MEMBERS = (
    ('  "/v1/cases": {', 'paths."/v1/cases"'),
    ('  "/v1/cases/{id}/messages": {', 'paths."/v1/cases/{id}/messages"'),
    ('  "/v1/cases/{id}/reopen": {', 'paths."/v1/cases/{id}/reopen"'),
    ('  "/v1/cases/{id}/steer": {', 'paths."/v1/cases/{id}/steer"'),
    (
        '  "/v1/tenants/{tenant_id}/projects/{application_project_id}/runs": {',
        'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/runs"',
    ),
    ("    CommandReceipt: {", "components.schemas.CommandReceipt"),
    ("    Case: {", "components.schemas.Case"),
    ("    SupportCaseReference: {", "components.schemas.SupportCaseReference"),
    ("  create_project_run: {", "operations.create_project_run"),
    ("  steer_project_run: {", "operations.steer_project_run"),
    ("  cancel_project_run: {", "operations.cancel_project_run"),
    ("  submit_run_input: {", "operations.submit_run_input"),
)
FEDERATION_TEST_MEMBER = ("  start_federation_test: {", "operations.start_federation_test")


class PriorApiMemberTests(unittest.TestCase):
    def conversation_member(self, content):
        start = content.index("    ConversationMessage: {")
        end = content.index("    ConversationPage:", start)
        return start, end, content[start:end]

    def test_conversation_original_member_cannot_be_rewritten(self):
        content = self.prior.read_text()
        start, end, member = self.conversation_member(content)
        self.assertEqual(member.count("run_id: string;"), 1)
        self.prior.write_text(
            content[:start]
            + member.replace("run_id: string;", "run_id: string | null;")
            + content[end:]
        )
        self.assert_rejected(
            "Approved member binding changed: components.schemas.ConversationMessage"
        )

    def test_conversation_current_member_cannot_restore_nonnullable_run(self):
        content = self.current.read_text()
        start, end, member = self.conversation_member(content)
        self.assertEqual(member.count("run_id: string | null;"), 1)
        self.current.write_text(
            content[:start]
            + member.replace("run_id: string | null;", "run_id: string;")
            + content[end:]
        )
        self.assert_rejected(
            "Approved member binding changed: components.schemas.ConversationMessage"
        )

    def test_conversation_current_member_cannot_make_identity_optional(self):
        content = self.current.read_text()
        start, end, member = self.conversation_member(content)
        self.assertEqual(member.count("run_id: string | null;"), 1)
        self.current.write_text(
            content[:start]
            + member.replace("run_id: string | null;", "run_id?: string | null;")
            + content[end:]
        )
        self.assert_rejected(
            "Approved member binding changed: components.schemas.ConversationMessage"
        )

    def test_original_runtime_binding_cannot_be_refreshed(self):
        original = deepcopy(self.probe.corpus())
        original["previous_runtime_definitions"]["PromptCacheOptionsView"]["description"] = (
            "Unreviewed source baseline"
        )
        with (
            patch.object(self.probe, "corpus", return_value=original),
            self.assertRaisesRegex(AssertionError, "Reviewed runtime definition changed"),
        ):
            self.probe.closure(self.probe.PROJECT, self.root)

    def test_reviewed_runtime_definition_rejects_unapproved_drift(self):
        for relative in ("docs/contracts/schemas/domain.schema.json", self.probe.FRONTEND[1]):
            target = self.root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.probe.PROJECT / relative, target)
        runtime = self.root / self.probe.FRONTEND[1]
        value = json.loads(runtime.read_text())
        value["$defs"]["PromptCacheOptionsView"]["description"] = "Unreviewed schema change"
        runtime.write_text(json.dumps(value))
        with self.assertRaisesRegex(AssertionError, "Reviewed runtime definition changed"):
            self.probe.closure(self.root, self.root)

    def setUp(self):
        import generator_probe

        self.probe = generator_probe
        self.temporary = tempfile.TemporaryDirectory(prefix="aep-prior-api-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.prior = self.root / "previous-api.txt"
        self.current = self.root / "api.ts"
        self.prior.write_bytes(
            (self.probe.PROJECT / "tests/slice021/previous-api.txt").read_bytes()
        )
        self.current.write_bytes(
            (self.probe.PROJECT / "frontend/src/lib/generated/api.ts").read_bytes()
        )
        calls = []
        with patch.object(self.probe, "command", side_effect=lambda argv, **_: calls.append(argv)):
            self.probe.closure(self.probe.PROJECT, self.root)
        self.assertEqual(len(calls), 1)
        self.command = [*calls[0][:-2], str(self.prior), str(self.current)]
        self.assertTrue(Path(self.command[3]).is_file(), "Install locked generator dependencies")
        self.assertIsNotNone(shutil.which(self.command[0]), "The native Node runtime is required")

    def run_comparison(self):
        return subprocess.run(
            self.command,
            cwd=self.root,
            env=self.probe.environment(source=False),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )

    def replace_once(self, path, before, after):
        content = path.read_text()
        self.assertEqual(content.count(before), 1)
        path.write_text(content.replace(before, after))

    def assert_rejected(self, reason):
        result = self.run_comparison()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(reason, result.stderr)

    def test_actual_prior_and_current_members_match_only_reviewed_extensions(self):
        result = self.run_comparison()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            json.loads(result.stdout),
            {
                "prior_members": 1218,
                "unchanged": 1153,
                "reviewed_changes": 65,
                "additions": 102,
                "preserved": True,
            },
        )

    def test_duty_identity_and_activation_cannot_revert_or_change(self):
        for path in (self.prior, self.current):
            original = path.read_text()
            for header, name in (
                ("    ContractIdentity: {", "components.schemas.ContractIdentity"),
                ("    Budget: {", "components.schemas.Budget"),
                ("  activate_project_agent: {", "operations.activate_project_agent"),
            ):
                with self.subTest(path=path.name, name=name):
                    self.replace_once(path, header, header + "\n      unexpected?: never;")
                    self.assert_rejected("Approved member binding changed: " + name)
                    path.write_text(original)

    def test_current_added_declarations_reject_shape_drift(self):
        original = self.current.read_text()
        for name in (
            "AgentInvocationReceipt",
            "MandatoryDutyPolicyCommand",
            "CaseJiraQualification",
            "MetricCoverage",
        ):
            with self.subTest(name=name):
                header = f"    {name}: {{"
                self.replace_once(self.current, header, header + "\n      unexpected?: never;")
                self.assert_rejected("Current API declaration binding changed")
                self.current.write_text(original)

    def test_runtime_projection_and_transitive_inventory_remain_exact(self):
        domain = self.root / "docs/contracts/schemas/domain.schema.json"
        runtime = self.root / self.probe.FRONTEND[1]
        for path in (domain, runtime):
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.probe.PROJECT / path.relative_to(self.root), path)
        actual = json.loads(runtime.read_bytes())
        actual["$defs"]["AgentInvocationView"]["description"] = "Unreviewed"
        runtime.write_text(json.dumps(actual))
        with self.assertRaisesRegex(AssertionError, "Current runtime projection changed"):
            self.probe.closure(self.root, self.root)
        canonical = json.loads(domain.read_bytes())
        canonical["$defs"]["AgentInvocationView"]["properties"]["other"] = {
            "$ref": "#/$defs/NewRef"
        }
        canonical["$defs"]["NewRef"] = {"type": "string"}
        domain.write_text(json.dumps(canonical))
        with self.assertRaisesRegex(AssertionError, "Current runtime inventory changed"):
            self.probe.closure(self.root, self.root)

    def member_span(self, content, header):
        self.assertEqual(content.count(header), 1)
        start = content.index(header)
        suffixes = ["\n    };" if header.startswith("    ") else "\n  };"]
        # Include Case's accepted allOf suffix when restoring its historical body.
        if header == "    Case: {":
            suffixes.append("\n    } & (unknown & unknown);")
        endings = [(content.find(suffix, start), suffix) for suffix in suffixes]
        end, suffix = min((offset, value) for offset, value in endings if offset != -1)
        return start, end + len(suffix)

    def test_platform_activation_binds_original_and_current_operation(self):
        originals = {path: path.read_text() for path in (self.prior, self.current)}
        for path in originals:
            with self.subTest(side=path.name):
                for target, content in originals.items():
                    target.write_text(content)
                self.replace_once(
                    path,
                    "  platform_activate_federation: {",
                    "  platform_activate_federation: {\n      unreviewed_field?: never;",
                )
                self.assert_rejected(
                    "Approved member binding changed: operations.platform_activate_federation"
                )

    def test_platform_activation_cannot_revert_to_tenant_request(self):
        previous, current = self.prior.read_text(), self.current.read_text()
        header = "  platform_activate_federation: {"
        old_start, old_end = self.member_span(previous, header)
        start, end = self.member_span(current, header)
        self.current.write_text(current[:start] + previous[old_start:old_end] + current[end:])
        self.assert_rejected(
            "Approved member binding changed: operations.platform_activate_federation"
        )

    def test_platform_request_added_member_rejects_shape_drift(self):
        original = self.current.read_text()
        start, end = self.member_span(original, "    PlatformFederationActivate: {")
        member = original[start:end]
        for before, after in (
            ("reason: string", "reason?: string"),
            ("expected_revision: number;", "expected_revision: string;"),
            ("test_receipt_id: string;", "test_receipt_id?: string;"),
        ):
            with self.subTest(field=before):
                self.assertEqual(member.count(before), 1)
                self.current.write_text(
                    original[:start] + member.replace(before, after) + original[end:]
                )
                self.assert_rejected(
                    "Approved added member binding changed: components.schemas.PlatformFederationActivate"
                )

    def test_platform_request_added_member_cannot_disappear(self):
        original = self.current.read_text()
        start, end = self.member_span(original, "    PlatformFederationActivate: {")
        self.current.write_text(original[:start] + original[end:])
        self.assert_rejected("Unexpected API additions")

    def test_each_asa_member_binds_both_original_and_current(self):
        originals = {path: path.read_text() for path in (self.prior, self.current)}
        for path in originals:
            for header, member in ASA_MEMBERS:
                with self.subTest(side=path.name, member=member):
                    for target, content in originals.items():
                        target.write_text(content)
                    self.replace_once(path, header, header + "\n      unreviewed_field?: never;")
                    self.assert_rejected("Approved member binding changed: " + member)

    def test_each_asa_reversion_preserves_the_required_current_binding(self):
        previous, current = self.prior.read_text(), self.current.read_text()
        for header, member in ASA_MEMBERS:
            with self.subTest(member=member):
                old_start, old_end = self.member_span(previous, header)
                start, end = self.member_span(current, header)
                self.current.write_text(
                    current[:start] + previous[old_start:old_end] + current[end:]
                )
                self.assert_rejected("Approved member binding changed: " + member)

    def test_ticket_and_investigation_members_reject_semantic_regressions(self):
        original = self.current.read_text()
        changes = (
            (
                "    CommandReceipt: {",
                "run_id: string | null;",
                "run_id: string;",
                "components.schemas.CommandReceipt",
            ),
            ("    Case: {", "run_id: string | null;", "run_id: string;", "components.schemas.Case"),
            (
                "    Case: {",
                "investigation_command_id: string | null;",
                "investigation_command_id?: string | null;",
                "components.schemas.Case",
            ),
            (
                "    Case: {",
                '| "not_requested"',
                '| "unreviewed_delivery"',
                "components.schemas.Case",
            ),
            (
                "    SupportCaseReference: {",
                "admission_command_id: string;",
                "admission_command_id?: string;",
                "components.schemas.SupportCaseReference",
            ),
            (
                "  create_project_run: {",
                "      201: {",
                "      202: {",
                "operations.create_project_run",
            ),
        )
        for header, before, after, member in changes:
            with self.subTest(member=member, changed=before):
                start, end = self.member_span(original, header)
                value = original[start:end]
                self.assertEqual(value.count(before), 1)
                self.current.write_text(
                    original[:start] + value.replace(before, after) + original[end:]
                )
                self.assert_rejected("Approved member binding changed: " + member)

    def test_run_csrf_transport_declarations_remain_exact(self):
        original = self.current.read_text()
        for operation in (
            "create_project_run",
            "steer_project_run",
            "cancel_project_run",
            "submit_run_input",
        ):
            with self.subTest(operation=operation):
                start, end = self.member_span(original, "  " + operation + ": {")
                value = original[start:end]
                self.assertEqual(value.count('"X-CSRF-Token"?: string;'), 1)
                self.current.write_text(
                    original[:start]
                    + value.replace('"X-CSRF-Token"?: string;', '"X-CSRF-Token": string;')
                    + original[end:]
                )
                self.assert_rejected("Approved member binding changed: operations." + operation)

    def test_case_create_does_not_acquire_caller_agent_selection(self):
        original = self.current.read_text()
        for field in ("agent_id", "team_id", "agent_preset_id"):
            with self.subTest(field=field):
                self.current.write_text(original)
                self.replace_once(
                    self.current,
                    "    CaseCreate: {",
                    "    CaseCreate: {\n      " + field + ": string;",
                )
                self.assert_rejected(
                    "Prior generated member changed: components.schemas.CaseCreate"
                )

    def test_federation_test_location_binds_both_sides_and_rejects_reversion(self):
        originals = {path: path.read_text() for path in (self.prior, self.current)}
        header, member = FEDERATION_TEST_MEMBER
        for path in originals:
            with self.subTest(side=path.name):
                for target, content in originals.items():
                    target.write_text(content)
                self.replace_once(path, header, header + "\n    unreviewed_field?: never;")
                self.assert_rejected("Approved member binding changed: " + member)
        self.prior.write_text(originals[self.prior])
        old_start, old_end = self.member_span(originals[self.prior], header)
        start, end = self.member_span(originals[self.current], header)
        self.current.write_text(
            originals[self.current][:start]
            + originals[self.prior][old_start:old_end]
            + originals[self.current][end:]
        )
        self.assert_rejected("Approved member binding changed: " + member)

    def test_federation_test_keeps_http_200_and_exact_location(self):
        original = self.current.read_text()
        header, member = FEDERATION_TEST_MEMBER
        start, end = self.member_span(original, header)
        value = original[start:end]
        for before, after in (
            ("Location?: string;", ""),
            ("Location?: string;", "Location?: number;"),
            ("      200: {", "      201: {"),
        ):
            with self.subTest(changed=before, replacement=after):
                self.assertEqual(value.count(before), 1)
                self.current.write_text(
                    original[:start] + value.replace(before, after) + original[end:]
                )
                self.assert_rejected("Approved member binding changed: " + member)

    def test_missing_original_member_fails(self):
        self.replace_once(self.current, "export type webhooks = Record<string, never>;", "")
        self.assert_rejected("Prior generated member missing: webhooks")

    def test_activation_location_binds_both_original_and_current_members(self):
        originals = {path: path.read_text() for path in (self.prior, self.current)}
        for path in originals:
            with self.subTest(side=path.name):
                for target, content in originals.items():
                    target.write_text(content)
                self.replace_once(
                    path,
                    "  activate_federation: {",
                    "  activate_federation: {\n    unreviewed_field?: never;",
                )
                self.assert_rejected(
                    "Approved member binding changed: operations.activate_federation"
                )

    def test_activation_location_cannot_be_removed_from_the_current_member(self):
        content = self.current.read_text()
        start = content.index("  activate_federation: {")
        end = content.index("\n  };", start) + len("\n  };")
        member = content[start:end]
        self.assertEqual(member.count("Location?: string;"), 1)
        self.current.write_text(
            content[:start] + member.replace("Location?: string;", "") + content[end:]
        )
        self.assert_rejected("Approved member binding changed: operations.activate_federation")

    def test_changed_unapproved_member_fails(self):
        self.replace_once(
            self.current,
            "export type webhooks = Record<string, never>;",
            "export type webhooks = Record<string, string>;",
        )
        self.assert_rejected("Prior generated member changed: webhooks")

    def test_changed_approved_original_binding_fails(self):
        content = self.prior.read_text()
        start = content.index(
            '  "/v1/tenants/{tenant_id}/access/identity-providers/{id}/credentials": {'
        )
        end = content.index("\n  };", start) + len("\n  };")
        original = content[start:end]
        phrase = "Unknown completion requires generation reconciliation, never blind resubmission."
        self.assertEqual(original.count(phrase), 1)
        changed = original.replace(phrase, "Changed original description cannot renew approval.")
        self.prior.write_text(content[:start] + changed + content[end:])
        self.assert_rejected("Approved member binding changed: paths.")

    def test_changed_approved_current_binding_fails(self):
        content = self.current.read_text()
        start = content.index("  get_federation_connection: {")
        end = content.index("\n  };", start) + len("\n  };")
        original = content[start:end]
        self.assertEqual(original.count("Location?: string;"), 1)
        changed = original.replace("Location?: string;", "Location?: number;")
        self.current.write_text(content[:start] + changed + content[end:])
        self.assert_rejected(
            "Approved member binding changed: operations.get_federation_connection"
        )

    def test_reverting_approved_change_does_not_bypass_current_binding(self):
        previous = self.prior.read_text()
        start = previous.index("  get_federation_connection: {")
        end = previous.index("\n  };", start) + len("\n  };")
        current = self.current.read_text()
        current_start = current.index("  get_federation_connection: {")
        current_end = current.index("\n  };", current_start) + len("\n  };")
        self.current.write_text(
            current[:current_start] + previous[start:end] + current[current_end:]
        )
        self.assert_rejected(
            "Approved member binding changed: operations.get_federation_connection"
        )

    def test_each_reviewed_upload_member_binds_both_original_and_current_bytes(self):
        declarations = (
            ("    UploadAdmission: {", "components.schemas.UploadAdmission"),
            ("    WorkspaceRevision: {", "components.schemas.WorkspaceRevision"),
            (
                '  "/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/revisions": {',
                'paths."/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/revisions"',
            ),
        )
        originals = {path: path.read_text() for path in (self.prior, self.current)}
        for path in originals:
            for header, member in declarations:
                with self.subTest(side=path.name, member=member):
                    for target, content in originals.items():
                        target.write_text(content)
                    self.replace_once(path, header, header + "\n      unreviewed_field?: never;")
                    self.assert_rejected("Approved member binding changed: " + member)

    def test_each_reviewed_revision_read_addition_is_required(self):
        baseline = self.current.read_text()
        for header in (
            '  "/v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/revisions/{revision_id}": {',
            "  get_workspace_revision: {",
        ):
            with self.subTest(header=header):
                start = baseline.index(header)
                end = baseline.index("\n  };", start) + len("\n  };")
                self.current.write_text(baseline[:start] + baseline[end:])
                self.assert_rejected("Unexpected API additions")

    def test_each_model_staging_change_binds_original_and_current_members(self):
        declarations = [
            (
                "    ProjectModelCredentialSubmission: {",
                "components.schemas.ProjectModelCredentialSubmission",
            ),
            ("    ModelConnectionOperation: {", "components.schemas.ModelConnectionOperation"),
        ]
        for scope in ("tenant", "project"):
            base = "/v1/tenants/{tenant_id}"
            if scope == "project":
                base += "/projects/{application_project_id}"
            base += "/model-connections"
            for suffix in ("/{id}/credentials", "/operations/{id}"):
                path = base + suffix
                declarations.append(('  "' + path + '": {', 'paths."' + path + '"'))
            operation = "credentials_" + scope + "_model_connection"
            declarations.append(("  " + operation + ": {", "operations." + operation))
        originals = {path: path.read_text() for path in (self.prior, self.current)}
        for path in originals:
            for header, member in declarations:
                with self.subTest(side=path.name, member=member):
                    for target, content in originals.items():
                        target.write_text(content)
                    self.replace_once(path, header, header + "\n      unreviewed_field?: never;")
                    self.assert_rejected("Approved member binding changed: " + member)

    def test_each_model_recovery_path_and_operation_is_required(self):
        baseline = self.current.read_text()
        headers = []
        for scope in ("tenant", "project"):
            base = "/v1/tenants/{tenant_id}"
            if scope == "project":
                base += "/projects/{application_project_id}"
            base += "/model-connections"
            for suffix in (
                "/{id}/credentials/operations/{operation_key}",
                "/operations/{id}/reconcile",
            ):
                headers.append('  "' + base + suffix + '": {')
            headers.extend(
                (
                    "  get_" + scope + "_model_credential_operation: {",
                    "  reconcile_" + scope + "_model_connection_operation: {",
                )
            )
        for header in headers:
            with self.subTest(header=header):
                start = baseline.index(header)
                end = baseline.index("\n  };", start) + len("\n  };")
                self.current.write_text(baseline[:start] + baseline[end:])
                self.assert_rejected("Unexpected API additions")

    def test_unexpected_addition_fails(self):
        self.current.write_text(
            self.current.read_text() + "\nexport type UnexpectedFixture = string;\n"
        )
        self.assert_rejected("Unexpected API additions")

    def test_proto_named_addition_cannot_disappear_from_inventory(self):
        self.current.write_text(self.current.read_text() + "\nexport type __proto__ = string;\n")
        self.assert_rejected("Unexpected API additions")

    def test_duplicate_member_fails(self):
        self.current.write_text(self.current.read_text() + "\nexport type webhooks = string;\n")
        self.assert_rejected("Ambiguous prior declaration")

    def test_original_interface_wrappers_remain_required(self):
        baseline = self.current.read_text()
        for name in ("paths", "operations"):
            original = "export interface " + name + " {"
            for replacement in (
                "interface " + name + " {",
                "export interface " + name + " extends UnreviewedFixture {",
                "export interface " + name + "<T> {",
            ):
                with self.subTest(interface=name, replacement=replacement):
                    self.current.write_text(baseline)
                    self.replace_once(self.current, original, replacement)
                    self.assert_rejected("Prior interface wrapper changed: " + name)

    def test_duplicate_empty_split_interface_is_rejected(self):
        baseline = self.current.read_text()
        for name in ("paths", "operations"):
            with self.subTest(interface=name):
                self.current.write_text(baseline + "\nexport interface " + name + " {}\n")
                self.assert_rejected("Duplicate interface wrapper: " + name)
