"""Scoped retained inventory: real Git/content, explicit synthetic ancestry.

The small multi-execution fixture replaces only sealed-revision ancestry; exact
protected receipt, worktree/ref/index identity and byte verification remain real.
Full ancestry and completion are covered by the existing retention lifecycle test.
"""
from contextlib import ExitStack
import hashlib
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

import workflow_execution as engine
import workflow_protected_retention as protected
import workflow_reconcile as reconcile
import workflow_revision_retirement as retirement
from workflow_state import WorkflowError, digest, read, write
import test_workflow_execution as fixtures


class InventoryFixture:
    def __init__(self):
        self.stack = ExitStack()
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        fixtures.git(self.repo, 'init', '-q')
        fixtures.git(self.repo, 'config', 'user.name', 'Inventory fixture')
        fixtures.git(self.repo, 'config', 'user.email', 'fixture@example.com')
        (self.repo / 'source.txt').write_text('tracked fixture\n')
        fixtures.git(self.repo, 'add', '-A')
        fixtures.git(self.repo, 'commit', '-qm', 'fixture base')
        self.run = self.root / 'home/runs/run-fixture'
        self.assignments, self.bindings = {}, {}
        for execution in ('FEAT-001', 'FEAT-002'):
            worker = self.run / 'worktrees' / execution / 'waves/WAVE-001/TASK-001'
            branch = 'fixture-' + execution
            fixtures.git(self.repo, 'worktree', 'add', '-qb', branch, str(worker))
            fixtures.git(self.repo, 'worktree', 'lock', '--reason', 'retained fixture', str(worker))
            # Bounded real content makes repeated traversal observable without
            # relying on elapsed-time assertions or stressing host memory.
            (worker / 'candidate.bin').write_bytes(b'fixture-content\n' * 65536)
            assignment = {'execution_id': execution, 'wave_id': 'WAVE-001',
                          'task_id': 'TASK-001', 'worktree': str(worker), 'branch': branch}
            assignment['assignment_digest'] = digest(assignment)
            write(self.run / f'execution/{execution}/assignments/WAVE-001/TASK-001.json', assignment)
            write(self.run / f'execution/{execution}/coordinator.json',
                  {'execution_id': execution, 'integration_worktree': str(self.repo),
                   'integration_branch': 'fixture-integration'})
            binding = {'assignment_digest': assignment['assignment_digest'], 'worktree': str(worker),
                       'branch': branch, 'head': engine.head(worker),
                       'git_common_dir': str(engine.git_common_dir(worker))}
            receipt = self.run / f'execution/{execution}/retired-workers/{assignment["assignment_digest"]}/retained.json'
            protected.retain(receipt, binding, self.repo, 'archive_bytes')
            self.assignments[execution] = assignment
            self.bindings[execution] = (binding, receipt)
        # The synthetic seam supplies admitted historical context only. The
        # canonical protected_disposition -> verify -> fingerprint path is real.
        self.stack.enter_context(mock.patch.object(retirement, '_sealed_context',
            side_effect=lambda run, execution, wave, task: ({'execution_id': execution}, {}, {}, {}, {})))
        self.stack.enter_context(mock.patch.object(retirement, '_candidate_context', side_effect=self.context))

    def context(self, run, execution, coordinator, wave, row, prepared, sealed):
        binding, receipt = self.bindings[execution]
        return self.repo, Path(binding['worktree']), binding['branch'], receipt.parent, binding

    def close(self):
        self.stack.close()

    def bytes(self):
        return {str(p.relative_to(self.run)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.run.rglob('*') if p.is_file()}


def measured_inventory(fixture, callback):
    with mock.patch.object(protected, 'fingerprint', wraps=protected.fingerprint) as observed:
        started = time.perf_counter()
        rows = callback(fixture.run)
        elapsed = time.perf_counter() - started
    return rows, {'seconds': elapsed, 'fingerprint_calls': observed.call_count,
                  'executions': [Path(call.args[0]).parents[2].name for call in observed.call_args_list]}


class WorkerInventoryTests(unittest.TestCase):
    def fixture(self):
        fixture = InventoryFixture()
        self.addCleanup(fixture.close)
        return fixture

    def test_scoped_inventory_matches_global_rows_without_unrelated_reads_or_mutations(self):
        fixture = self.fixture()
        before = fixture.bytes()
        rows, all_cost = measured_inventory(fixture, reconcile.resource_inventory)
        scoped, scoped_cost = measured_inventory(fixture,
            lambda run: engine._retained_worker_inventory(run, 'FEAT-001'))
        self.assertEqual(scoped, [row for row in rows
                                 if row['kind'] == 'worker' and row['execution_id'] == 'FEAT-001'])
        self.assertEqual(all_cost['fingerprint_calls'], 2)
        self.assertEqual(scoped_cost['fingerprint_calls'], 1)
        self.assertEqual(scoped_cost['executions'], ['FEAT-001'])
        self.assertEqual(fixture.bytes(), before)
        # Later operations re-observe bytes rather than reuse a trust cache.
        (Path(fixture.assignments['FEAT-001']['worktree']) / 'candidate.bin').write_bytes(b'changed')
        with self.assertRaisesRegex(engine.ExecutionError, 'fingerprint changed'):
            engine._retained_worker_inventory(fixture.run, 'FEAT-001')

    def test_unrelated_corruption_remains_a_global_inventory_error(self):
        fixture = self.fixture()
        (Path(fixture.assignments['FEAT-002']['worktree']) / 'candidate.bin').write_bytes(b'changed')
        before = fixture.bytes()
        self.assertEqual(len(engine._retained_worker_inventory(fixture.run, 'FEAT-001')), 1)
        with self.assertRaisesRegex(engine.ExecutionError, 'fingerprint changed'):
            reconcile.resource_inventory(fixture.run)
        self.assertEqual(fixture.bytes(), before)

    def test_selected_receipt_index_and_git_identity_still_reject_tampering(self):
        for mutation in ('receipt', 'index', 'identity'):
            with self.subTest(mutation=mutation):
                fixture = self.fixture()
                assignment = fixture.assignments['FEAT-001']
                worker = Path(assignment['worktree'])
                binding, receipt = fixture.bindings['FEAT-001']
                if mutation == 'receipt':
                    value = read(receipt)
                    write(receipt, {**value, 'binding': {**binding, 'head': '0' * 40}})
                elif mutation == 'index':
                    (worker / 'source.txt').write_text('changed staged content\n')
                    fixtures.git(worker, 'add', 'source.txt')
                else:
                    fixtures.git(worker, 'checkout', '--detach', binding['head'])
                before = fixture.bytes()
                with self.assertRaises(engine.ExecutionError) as caught:
                    engine._retained_worker_inventory(fixture.run, 'FEAT-001')
                self.assertEqual(caught.exception.code, 'RETIREMENT_REQUIRED')
                self.assertEqual(fixture.bytes(), before)

    def test_selection_and_assignment_identity_cannot_redirect_inventory(self):
        fixture = self.fixture()
        for identity in ('../FEAT-002', '*', 'FEAT-001/../../FEAT-002'):
            with self.subTest(identity=identity), self.assertRaises(engine.ExecutionError):
                reconcile.worker_inventory(fixture.run, execution_id=identity)
        path = fixture.run / 'execution/FEAT-001/assignments/WAVE-001/TASK-001.json'
        original = read(path)
        write(path, {**original, 'execution_id': 'FEAT-002'})
        with self.assertRaisesRegex(WorkflowError, 'identity differs from its path'):
            reconcile.worker_inventory(fixture.run, execution_id='FEAT-001')
        write(path, original)
        foreign = fixture.run / 'execution/FEAT-002/assignments/WAVE-001/TASK-001.json'
        with mock.patch.object(engine, 'assignment_path', return_value=foreign), \
                self.assertRaisesRegex(WorkflowError, 'selected assignment identity changed'):
            reconcile.worker_inventory(fixture.run, execution_id='FEAT-001')

    def test_global_inventory_keeps_non_worker_records_and_every_execution(self):
        fixture = self.fixture()
        write(fixture.run / 'execution/interop.json', {'fixture': 'outer owner'})
        lease = {'assignment_digest': 'fixture-peer-lease'}
        before = fixture.bytes()
        with mock.patch('workflow_resources.active_leases', return_value=[lease]):
            rows = reconcile.resource_inventory(fixture.run)
        self.assertEqual([row['execution_id'] for row in rows if row['kind'] == 'worker'],
                         ['FEAT-001', 'FEAT-002'])
        self.assertEqual([row['kind'] for row in rows],
                         ['integration', 'integration', 'worker', 'worker', 'outer-lease', 'runtime-lease'])
        self.assertEqual(rows[-1]['lease'], lease)
        self.assertEqual(fixture.bytes(), before)

    def test_completion_replay_preserves_full_retained_owner_proofs(self):
        import test_workflow_protected_retention as retained_tests
        from test_workflow_fixture import complete_wave
        fixture = retained_tests.ProtectedRetentionTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.dependency()
        assignment = fixture.replacement()[0]
        fixture.fixture.start_assignment(assignment, 'WAVE-002')
        candidate = Path(assignment['worktree']) / 'src/a.py'
        candidate.parent.mkdir(exist_ok=True)
        candidate.write_text("VALUE = 'replacement'\n")
        fixtures.finish_task(fixture.run_dir, 'FEAT-001', 'WAVE-002', 'TASK-002',
                            'fixture checks', 'fixture review', 'feat: replacement',
                            summary='Synthetic native identity, real retained-owner proof')
        engine.integrate_wave(fixture.run_dir, 'FEAT-001', 'WAVE-002')
        with mock.patch.object(reconcile, '_WorkerInventoryProof',
                side_effect=engine.ExecutionError('FIXTURE_INTERRUPTION', 'before inventory publication')):
            with self.assertRaises(engine.ExecutionError) as caught:
                complete_wave(fixture.run_dir, 'FEAT-001', 'WAVE-002', 'fixture checks', session=fixture.session)
            self.assertEqual(caught.exception.code, 'FIXTURE_INTERRUPTION')
        wave = read(engine.wave_path(fixture.run_dir, 'FEAT-001', 'WAVE-002'))
        self.assertEqual(wave['status'], 'done')
        self.assertEqual(engine._load_coordinator(fixture.run_dir, 'FEAT-001')['active_wave'], 'WAVE-002')
        result = engine.complete_wave(fixture.run_dir, 'FEAT-001', 'WAVE-002', wave['combined_evidence'])
        self.assertEqual(result['status'], 'done')
        coordinator = engine._load_coordinator(fixture.run_dir, 'FEAT-001')
        self.assertIsNone(coordinator['active_wave'])
        self.assertEqual(len(coordinator['cleanup_retained']), 1)
        self.assertTrue(retirement.verify_protected_cleanup(fixture.run_dir, 'FEAT-001',
                                                           coordinator['cleanup_retained']))
        self.assertEqual(engine.complete_wave(fixture.run_dir, 'FEAT-001', 'WAVE-002',
                                             wave['combined_evidence']), result)
        self.assertEqual(engine._load_coordinator(fixture.run_dir, 'FEAT-001'), coordinator)


if __name__ == '__main__':
    unittest.main()
