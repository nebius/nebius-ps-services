"""Exact source-owner admission; fixtures never operate on a live run."""
from copy import deepcopy
import hashlib
import os
import sys
import unittest
from unittest import mock

import test_workflow_execution as fixture
from test_workflow_fixture import seed_readiness
from test_workflow_resource_scopes import author_review, bind, body
import workflow_readiness as readiness
import workflow_resource_scopes as scopes
from workflow_state import WorkflowError, atomic_bytes, read, write
from workflow_validation import digest, plan_path


def lookup_source():
    # Same AST shape as the retained storage source; no credential value.
    return ('def connect(values, names, name):\n'
            '    return build(' + 'password' + '=values[names[name + "_key"]])\n').encode()


def generation_source():
    # Same binding and generator shape as the retained foundation source.
    return ('import secrets\n' + 'password' + ' = secrets.token_urlsafe(24)\n').encode()


def assignment(expression):
    return ('password' + ' = ' + expression + '\n').encode()


class SourceScreenTests(unittest.TestCase):
    def test_actual_expression_shapes_and_utf8_columns(self):
        for raw in (lookup_source(), generation_source(),
                    generation_source() + b'other = secrets.token_bytes(24)\nequal = secrets.compare_digest(left, right)\n',
                    ('label = "é"; ' + lookup_source().decode().splitlines()[1].strip() + '\n')
                    .replace('return ', '').encode()):
            with self.subTest(sha256=hashlib.sha256(raw).hexdigest()):
                scopes._source_screen(raw)

    def test_literals_comments_provider_and_pem_are_independently_denied(self):
        canary = 'generated_' + 'x' * 32
        provider = 'gh' + 'p_' + 'A' * 32
        pem = '-' * 5 + 'BEGIN ' + 'PRIVATE KEY' + '-' * 5
        samples = [assignment(repr(canary)), b'# ' + assignment(canary),
                   generation_source() + b'# ' + assignment(canary),
                   generation_source() + ('# ' + provider + '\n').encode(),
                   ('payload = "' + pem + '"\n').encode(),
                   assignment('values["' + provider + '"]')]
        for raw in samples:
            with self.subTest(sha256=hashlib.sha256(raw).hexdigest()), self.assertRaises(WorkflowError) as caught:
                scopes._source_screen(raw)
            self.assertNotIn(canary, str(caught.exception))
            self.assertNotIn(provider, str(caught.exception))

    def test_ambiguous_syntax_and_generation_binding_fail_closed(self):
        samples = [assignment('make_secret(24)'), assignment('secrets.token_urlsafe(24)'),
                   b'import secrets\n' + assignment('secrets.token_urlsafe("24")'),
                   b'import secrets\n' + assignment('secrets.token_urlsafe(True)'),
                   b'import secrets\n' + assignment('secrets.token_urlsafe(size=24)'),
                   b'import secrets\nsecrets = replacement\n' + generation_source().split(b'\n', 1)[1],
                   b'import secrets, replacement as secrets\n' + generation_source().split(b'\n', 1)[1],
                   b'import secrets\ndef f(secrets):\n    ' + assignment('secrets.token_urlsafe(24)'),
                   b'import secrets\nsecrets.token_urlsafe = replacement\n' + generation_source().split(b'\n', 1)[1],
                   b'import secrets\nsecrets.__dict__["token_urlsafe"] = replacement\n' + generation_source().split(b'\n', 1)[1],
                   b'import secrets\nsetattr(secrets, "token_urlsafe", replacement)\n' + generation_source().split(b'\n', 1)[1],
                   b'import secrets\nalias = secrets\nalias.token_urlsafe = replacement\n' + generation_source().split(b'\n', 1)[1],
                   b'import secrets\nalias = secrets.token_urlsafe\n' + generation_source().split(b'\n', 1)[1],
                   b'import secrets\nmatch data:\n    case {**secrets}:\n        ' + assignment('secrets.token_urlsafe(24)'),
                   assignment('runtime_values[make_key()]'), assignment('runtime_values["key"] + suffix'),
                   assignment('runtime_values[\n    "key"\n]'), assignment('runtime_values["key"'),
                   b'"""\n' + generation_source() + b'"""\n',
                   b'\v' + generation_source(), b'\0' + generation_source()]
        if sys.version_info >= (3, 12):
            samples.append(b'import secrets\ndef f[secrets]():\n    ' + assignment('secrets.token_urlsafe(24)'))
        for raw in samples:
            with self.subTest(sha256=hashlib.sha256(raw).hexdigest()), self.assertRaises(WorkflowError):
                scopes._source_screen(raw)


class ReadinessSourceTests(unittest.TestCase):
    tearDown = fixture.GitLifecycleTests.tearDown

    def setUp(self):
        fixture.GitLifecycleTests.setUp(self)
        self.plan.chmod(0o600)
        self.plan.write_text(body('resource:database:db:a; runtime:db:a'))
        self.review = author_review(self.run_dir, 'FEAT-001', self.plan)
        self.evidence_path = self.run_dir / self.review['tasks']['TASK-001']['evidence'][0]['path']
        self.evidence = read(self.evidence_path)
        self.source = self.run_dir / 'evidence/FEAT-001/source.py'
        self.set_source(b'# ordinary retained source\n')
        seed_readiness(self.run_dir, 'FEAT-001', self.plan)

    def set_source(self, raw):
        atomic_bytes(self.source, raw)
        self.evidence['source_files'] = {'source.py': {
            'path': str(self.source.relative_to(self.run_dir)),
            'sha256': hashlib.sha256(raw).hexdigest()}}
        self.bind_evidence()

    def bind_evidence(self):
        write(self.evidence_path, self.evidence)
        self.review['tasks']['TASK-001']['evidence'][0]['sha256'] = digest(self.evidence)
        bind(self.plan, self.review)

    def inputs(self):
        return readiness.inputs(self.run_dir, 'FEAT-001', self.plan)

    def test_exact_raw_digest_for_both_real_shapes_without_lock(self):
        self.plan.with_suffix(self.plan.suffix + '.lock').unlink()
        for raw in (lookup_source(), generation_source()):
            self.set_source(raw)
            projection = self.inputs()
            self.assertEqual(projection['inputs'][str(self.source.relative_to(self.run_dir))],
                             hashlib.sha256(raw).hexdigest())
            capsule = scopes.verified_source_reads(self.run_dir, 'FEAT-001', self.plan)
            self.assertEqual(dict(capsule.sources), {self.source: hashlib.sha256(raw).hexdigest()})
            self.assertEqual(scopes.verify(self.run_dir, 'FEAT-001', self.plan,
                fixture.parse_locked_plan(self.plan.read_text())), self.review)

    def test_healthy_projection_preserves_original_document_projection(self):
        before = self.inputs()
        # The previous path digested every enumerated input as a document.
        with mock.patch.object(scopes, 'verified_source_reads', return_value=None):
            original = self.inputs()
        self.assertEqual(before, original)
        self.assertEqual(before, self.inputs())

    def test_unscoped_draft_and_ordinary_verify_keep_original_contract(self):
        # Ordinary resource verification remains custody/hash validation;
        # exporting a typed source capability adds the strict source screen.
        self.set_source(assignment(repr('generated_' + 'x' * 32)))
        self.assertEqual(scopes.verify(self.run_dir, 'FEAT-001', self.plan,
            fixture.parse_locked_plan(self.plan.read_text())), self.review)
        with self.assertRaises(WorkflowError):
            scopes.verified_source_reads(self.run_dir, 'FEAT-001', self.plan)
        self.set_source(b'# ordinary retained source\n')
        scopes.review_path(self.plan).unlink()
        self.plan.write_text('# FEAT-001 Plan v1\n\nDraft before task parsing; Resource scopes SHA256 is a field name.\n')
        actual = self.inputs()
        with mock.patch.object(scopes, 'verified_source_reads', return_value=None):
            self.assertEqual(actual, self.inputs())

    def test_unreferenced_identical_source_is_still_document_screened(self):
        raw = generation_source()
        self.set_source(raw)
        copy = self.source.with_name('unreferenced.py')
        atomic_bytes(copy, raw)
        with self.assertRaises(WorkflowError):
            self.inputs()
        copy.unlink()
        self.inputs()

    def test_broader_valid_resource_paths_do_not_grant_selected_exemptions(self):
        raw = generation_source()
        selected = self.source
        self.source = self.run_dir / 'evidence/FEAT-002/source.py'
        self.set_source(raw)
        scopes.verified_source_reads(self.run_dir, 'FEAT-001', self.plan)
        atomic_bytes(selected, raw)
        with self.assertRaises(WorkflowError):
            self.inputs()

    def test_forged_proof_task_sidecar_source_execution_and_path_deny(self):
        self.set_source(lookup_source())
        review = deepcopy(self.review)
        evidence = deepcopy(self.evidence)
        files = [self.plan, scopes.review_path(self.plan), self.evidence_path,
                 plan_path(self.plan), self.source]
        baseline = {path: path.read_bytes() for path in files}

        def source_field(key, value):
            self.evidence['source_files']['source.py'][key] = value
            self.bind_evidence()

        def evidence_field(key, value):
            self.evidence[key] = value
            self.bind_evidence()

        def foreign_review():
            self.review['execution_id'] = 'FEAT-002'
            bind(self.plan, self.review)

        changes = [lambda: atomic_bytes(self.source, generation_source()),
                   lambda: source_field('sha256', 'f' * 64),
                   lambda: source_field('path', 'evidence/../outside.py'),
                   lambda: evidence_field('execution_id', 'FEAT-002'),
                   lambda: evidence_field('task_sha256', 'f' * 64),
                   lambda: evidence_field('source_only', False), foreign_review,
                   lambda: self.plan.write_text(self.plan.read_text().replace('exact: a.txt', 'exact: other.txt')),
                   lambda: write(plan_path(self.plan), {'schema': 'changed'}),
                   lambda: scopes.review_path(self.plan).unlink()]
        for index, change in enumerate(changes):
            self.review, self.evidence = deepcopy(review), deepcopy(evidence)
            for path, raw in baseline.items():
                atomic_bytes(path, raw)
            change()
            with self.subTest(case=index), self.assertRaises(WorkflowError):
                self.inputs()

    def test_source_metadata_and_symlinks_are_not_exempted(self):
        self.set_source(generation_source())
        raw = self.source.read_bytes()
        self.source.chmod(0o644)
        with self.assertRaises(WorkflowError):
            self.inputs()
        self.source.chmod(0o600)
        link = self.source.with_name('linked.py')
        os.link(self.source, link)
        with self.assertRaises(WorkflowError):
            self.inputs()
        link.unlink()
        self.source.unlink()
        self.source.symlink_to(self.plan)
        with self.assertRaises(WorkflowError):
            self.inputs()
        self.source.unlink()
        atomic_bytes(self.source, raw)

    def test_complete_verification_before_exposing_any_sources(self):
        second = deepcopy(self.review['tasks']['TASK-001']['evidence'][0])
        second['sha256'] = 'f' * 64
        self.review['tasks']['TASK-001']['evidence'].append(second)
        bind(self.plan, self.review)
        with self.assertRaises(WorkflowError):
            scopes.verified_source_reads(self.run_dir, 'FEAT-001', self.plan)

    def test_self_consistent_changes_during_enumeration_reject_old_capsule(self):
        self.set_source(generation_source())
        review, evidence = deepcopy(self.review), deepcopy(self.evidence)
        files = [self.plan, scopes.review_path(self.plan), self.evidence_path,
                 plan_path(self.plan), self.source]
        baseline = {path: path.read_bytes() for path in files}
        enumerate_files = readiness._input_files

        def rewrite_review():
            # Same canonical JSON but different raw proof identity.
            path = scopes.review_path(self.plan)
            atomic_bytes(path, path.read_bytes() + b'\n')

        def rewrite_evidence():
            self.evidence['findings'] += ' Additional reviewed rationale.'
            self.bind_evidence()

        def rewrite_sidecar():
            path = plan_path(self.plan)
            value = read(path)
            value['wave_checks'][0]['argv'].append('changed')
            write(path, value)
            self.review.update(scopes._sidecars(self.plan))
            bind(self.plan, self.review)

        def aba_source():
            raw = self.source.read_bytes()
            atomic_bytes(self.source, raw + b'# intermediate\n')
            atomic_bytes(self.source, raw)

        changes = [lambda: atomic_bytes(self.plan, self.plan.read_bytes() + b'\n'),
                   rewrite_review, rewrite_evidence, rewrite_sidecar,
                   lambda: self.set_source(lookup_source()), aba_source]
        for index, change in enumerate(changes):
            self.review, self.evidence = deepcopy(review), deepcopy(evidence)
            for path, raw in baseline.items():
                atomic_bytes(path, raw)

            def changed_files(*args):
                change()
                return enumerate_files(*args)

            with self.subTest(case=index), mock.patch.object(readiness, '_input_files', side_effect=changed_files):
                with self.assertRaisesRegex(WorkflowError, 'changed during readiness'):
                    self.inputs()


if __name__ == '__main__':
    unittest.main()
