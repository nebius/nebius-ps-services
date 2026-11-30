"""Real Git remaining-exclusive guard; native exits/readiness are synthetic."""
from pathlib import Path
import copy
import unittest
from unittest import mock

import test_workflow_contracts as fixtures
from test_workflow_execution import capacity_fixture
from test_workflow_task_acceptance import criterion
import workflow_execution as engine
import workflow_impact as impact
import workflow_reconcile as reconcile
import workflow_support_revision as support
import workflow_task_acceptance as acceptance
from workflow_objectives import session_hash
from workflow_state import WorkflowError, digest, read, write
from test_workflow_fixture import phase_checkpoint
from workflow_phase import current as phase_current


class RemainingExclusiveTests(unittest.TestCase):
    def fixture(self):
        f = fixtures.DirectExecutionTests('test_aggregation_consumes_real_producer_basis_and_rejects_tampering')
        f.workflow_owner = 'agentic-sdlc'
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.addCleanup(f.tearDown)
        write(f.run_dir / 'host-capacity.json', capacity_fixture(f.run_dir, 3))
        f.plan.write_text(f.plan.read_text().replace('exact: b.txt', 'exact: b.txt; prefix: tests/candidate'))
        f.plan.chmod(0o600)
        f.plan.with_suffix('.md.lock').chmod(0o600)
        policy = read(acceptance.policy_path(f.plan))
        for task, name in zip(policy['tasks'], 'abc', strict=True):
            policy['tasks'][task]['criteria'] = [criterion(task + '-content', code=
                f"from pathlib import Path; assert Path('{name}.txt').read_text() == 'RESULT = 1\\n'")]
        write(acceptance.policy_path(f.plan), policy)
        f.prepare()
        assignments = engine.prepare_wave(f.run_dir, 'FEAT-001', 'WAVE-001')
        self.assertEqual([a['task_id'] for a in assignments], ['TASK-001', 'TASK-002', 'TASK-003'])
        for assignment in assignments:
            f.result_start(assignment)
            f.result_write(assignment)
        for assignment in (assignments[0], assignments[2]):
            path = engine.assignment_path(f.run_dir, 'FEAT-001', 'WAVE-001', assignment['task_id'])
            self.assertEqual(acceptance.produce(path, 'receipt-native-stub-' + assignment['task_id'])['outcome'], 'passed')
            receipt, termination, _ = f.result_ingest(assignment)
            f.result_finish(assignment, receipt, termination)
            engine.admit_task(f.run_dir, 'FEAT-001', 'WAVE-001', assignment['task_id'], termination)
        selected = assignments[1]
        target = Path(selected['worktree']) / 'tests/candidate/test_setup.py'
        target.parent.mkdir(parents=True)
        target.write_text('def test_setup():\n    assert True\n')
        receipt, termination, _ = f.result_ingest(selected, 'blocked')
        wave = read(engine.wave_path(f.run_dir, 'FEAT-001', 'WAVE-001'))
        self.assertEqual(wave['active_task_ids'], ['TASK-002'])
        self.assertEqual(wave['ready_task_ids'], [])
        self.assertEqual(wave['admitted_task_ids'], ['TASK-001', 'TASK-003'])
        current = phase_current(f.run_dir, 'FEAT-001')
        current.update(current_phase='sdlc-validate-codes', fingerprint_ids=[
            'requirements:sha256:' + 'a' * 64, 'design:sha256:' + 'b' * 64,
            'plan:sha256:' + selected['plan_digest'], 'basis:sha256:' + selected['basis_sha256']])
        phase_checkpoint(f.run_dir, current)
        patch = mock.patch('workflow_transition.runtime_session_identity', return_value=f.session)
        patch.start()
        self.addCleanup(patch.stop)
        return f, assignments, receipt, termination

    def payload(self, proposed='VALIDATION_DEFECT', component='remaining-exclusive-helper'):
        support._repair_owner()
        from test_repair_control import failure_payload
        value = failure_payload(proposed=proposed, component=component,
            independent='This diagnosed boundary is independent of the retained pending cause.')
        for key in ('execution_id', 'phase', 'execution_lifecycle', 'integration_commit', 'fingerprints'):
            value.pop(key)
        return value

    def helper(self, f, assignment, receipt, termination, *, native='remaining-helper-1', identities=None, cut=None):
        owner = support._repair_owner()
        event = owner.capture_worker_failure(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002',
            read(receipt)['receipt_sha256'], self.payload(component=native))['event']
        classification = owner.classify_failure(f.run_dir, 'FEAT-001', event['event_id'])['classification']
        dispatch = owner.begin_remediation(f.run_dir, 'FEAT-001', classification['classification_id'], 'localized',
            'Qualify only the reviewed helper ownership correction.', 'evidence/helper-source.json')['attempt']
        old = read(f.run_dir / 'bases/FEAT-001' / (assignment['basis_sha256'] + '.json'))
        identities = copy.deepcopy(identities if identities is not None else old['identities'])
        changed = str(Path(support.__file__).with_name('workflow_support_revision.py'))
        identities[changed] = ('f' if identities[changed] != 'f' * 64 else 'e') * 64
        patch = mock.patch.object(impact, '_identity_files', return_value=identities)
        patch.start()
        self.addCleanup(patch.stop)
        review = {'schema': support.REVIEW, 'old_basis_sha256': assignment['basis_sha256'],
            'old_assignment_digest': assignment['assignment_digest'],
            'worker_result_receipt_sha256': read(receipt)['receipt_sha256'],
            'candidate_sha256': digest(support._candidate(engine._load_coordinator(f.run_dir, 'FEAT-001'), assignment)),
            'files': {changed: {'before': old['identities'][changed], 'after': identities[changed]}},
            'code_review': 'passed', 'security_review': 'passed',
            'checks': [{'command': 'Synthetic reviewed helper delta', 'outcome': 'passed'}]}
        review_path = f.run_dir / 'context' / (native + '.json')
        write(review_path, review)
        def authorize():
            return support.authorize(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002', review_path,
                                     termination, session_hash(native), f.session)
        if cut is not None:
            original_put = support._put
            def interrupt(path, value):
                if (cut == 'pointer' and path.parent.name == 'recoveries') or (
                        cut == 'approval' and path.name == 'published.json'):
                    raise OSError('synthetic cut after ' + cut)
                return original_put(path, value)
            with mock.patch.object(support, '_put', side_effect=interrupt), self.assertRaisesRegex(OSError, 'synthetic cut'):
                authorize()
            pointer = support._pointer(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002')
            selected = read(pointer)
            root = support._root(f.run_dir, 'FEAT-001') / selected['revision_id']
            self.assertFalse((root / 'published.json').exists())
            coordinator = engine.coordinator_path(f.run_dir, 'FEAT-001')
            mutations = [(pointer, dict(selected, receipt_sha256='0' * 64)),
                         (root / 'intent.json', dict(read(root / 'intent.json'), coordinator_session_hash='0' * 64)),
                         (coordinator, dict(read(coordinator), task_waves={'TASK-002': 'WAVE-999'}))]
            for path, value in mutations:
                before = path.read_bytes()
                write(path, value)
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    authorize()
                self.assertFalse((root / 'published.json').exists())
                path.write_bytes(before)
        result = authorize()
        self.assertEqual(result, support.authorize(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002', review_path,
            termination, session_hash(native), f.session))
        selected = read(engine.assignment_path(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002'))
        checkpoint = phase_current(f.run_dir, 'FEAT-001')
        checkpoint['fingerprint_ids'] = ['basis:sha256:' + selected['basis_sha256'] if item.startswith('basis:') else item
                                        for item in checkpoint['fingerprint_ids']]
        phase_checkpoint(f.run_dir, checkpoint)
        engine.recover_task(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002', native,
            Path(selected['scope_cwd']), expected_attempt=read(receipt)['attempt'], confirmed_stopped=True)
        replay = support.authorize(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002', review_path,
            termination, session_hash(native), f.session)
        self.assertEqual(replay['status'], 'RECOVERY_CLAIMED')
        return selected, result, dispatch, review_path, identities

    def finish(self, f, assignment, native):
        path = engine.assignment_path(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002')
        self.assertEqual(acceptance.produce(path, native)['outcome'], 'passed')
        receipt, termination, _ = f.result_ingest(assignment)
        f.result_finish(assignment, receipt, termination)
        engine.admit_task(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002', termination)

    def complete_wave(self, f):
        engine.integrate_wave(f.run_dir, 'FEAT-001', 'WAVE-001')
        result = fixtures.fixture_complete_wave(f.run_dir, 'FEAT-001', 'WAVE-001', 'real combined check', session=f.session)
        self.assertEqual(result['status'], 'done')
        self.assertEqual(fixtures.fixture_complete_wave(f.run_dir, 'FEAT-001', 'WAVE-001',
            'historical replay', session=f.session)['status'], 'done')

    def test_remaining_stopped_task_accepts_ordinary_admitted_peers(self):
        f, assignments, receipt, _ = self.fixture()
        support.observe_stopped_failure_context(f.run_dir, 'FEAT-001', assignments[1],
                                               read(receipt)['receipt_sha256'])

    def test_peer_partition_reservations_and_history_drift_are_denied(self):
        f, assignments, receipt, _ = self.fixture()
        def observe():
            return support.observe_stopped_failure_context(f.run_dir, 'FEAT-001', assignments[1],
                                                           read(receipt)['receipt_sha256'])
        proof = observe()[2]['remaining_exclusive']
        wave_path = engine.wave_path(f.run_dir, 'FEAT-001', 'WAVE-001')
        original = read(wave_path)
        variants = [dict(original, ready_task_ids=['TASK-003'], admitted_task_ids=['TASK-001']),
                    dict(original, active_task_ids=['TASK-002', 'TASK-003'], admitted_task_ids=['TASK-001']),
                    dict(original, admitted_task_ids=['TASK-001']),
                    dict(original, task_ids=['TASK-002'])]
        for value in variants:
            with self.subTest(value=value):
                write(wave_path, value)
                with self.assertRaises((WorkflowError, engine.ExecutionError)):
                    observe()
        write(wave_path, original)
        import workflow_task_claims as claims
        inventory = claims.inventory(f.run_dir)
        with mock.patch.object(claims, 'inventory', return_value=(inventory[0], inventory[1],
                        {('FEAT-001', 'WAVE-001', 'TASK-003')}, inventory[3])):
            with self.assertRaisesRegex(WorkflowError, 'exclusively owned'):
                observe()
        peer = proof['peers']['TASK-001']
        admission_path = engine.execution_dir(f.run_dir, 'FEAT-001') / 'admissions/TASK-001.json'
        paths = [admission_path, Path(peer['termination_path']),
                 engine.result_path(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-001')]
        key = acceptance._task_key(assignments[0], 1)
        paths.append(Path(read(acceptance._root(f.run_dir) / 'tasks' / (key + '.json'))['path']))
        for path in paths:
            before = path.read_bytes()
            value = read(path)
            write(path, {**value, 'tampered': True})
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                observe()
            with self.assertRaises((WorkflowError, engine.ExecutionError)):
                support._remaining_exclusive(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002', admitted=proof)
            path.write_bytes(before)
        before = admission_path.read_bytes()
        admission_path.unlink()
        with self.assertRaises((WorkflowError, FileNotFoundError, engine.ExecutionError)):
            observe()
        admission_path.write_bytes(before)
        admission_path.chmod(0o600)
        self.assertEqual(observe()[2]['remaining_exclusive'], proof)

    def test_helper_revision_keeps_admitted_peers_through_normal_wave_completion(self):
        f, assignments, receipt, termination = self.fixture()
        peer = support._remaining_exclusive(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002')
        selected, revision, _, _, _ = self.helper(f, assignments[1], receipt, termination)
        self.finish(f, selected, 'remaining-helper-1')
        self.complete_wave(f)
        self.assertEqual(support._remaining_exclusive(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002', admitted=peer), peer)
        self.assertEqual(support._revision(f.run_dir, 'FEAT-001', revision['revision_id'])[0]['remaining_exclusive'], peer)
        for original in (assignments[0], assignments[2]):
            self.assertEqual(read(engine.assignment_path(f.run_dir, 'FEAT-001', 'WAVE-001', original['task_id'])), original)
            self.assertFalse(Path(original['worktree']).exists())

    def test_two_helper_revisions_require_every_peer_and_exact_basis_chain(self):
        f, assignments, receipt, termination = self.fixture()
        selected, revision1, _, _, identities = self.helper(f, assignments[1], receipt, termination)
        receipt2, termination2, _ = f.result_ingest(selected, 'blocked')
        selected2, revision2, _, _, _ = self.helper(f, selected, receipt2, termination2,
                                                   native='remaining-helper-2', identities=identities)
        self.finish(f, selected2, 'remaining-helper-2')
        basis = read(f.run_dir / 'bases/FEAT-001' / (selected2['basis_sha256'] + '.json'))
        support.verify_admitted_peer_basis(f.run_dir, 'FEAT-001', 'WAVE-001', assignments[0], basis)
        with self.assertRaises((WorkflowError, engine.ExecutionError)):
            support.verify_admitted_peer_basis(f.run_dir, 'FEAT-001', 'WAVE-001', assignments[1], basis)
        with self.assertRaises(WorkflowError):
            support.verify_admitted_peer_basis(f.run_dir, 'FEAT-001', 'WAVE-001', assignments[0],
                                               {**basis, 'plan_digest': 'a' * 64})
        for revision in (revision1, revision2):
            path = support._root(f.run_dir, 'FEAT-001') / revision['revision_id'] / 'published.json'
            before = path.read_bytes()
            write(path, {'receipt_sha256': '0' * 64})
            with self.assertRaises(WorkflowError):
                support.verify_admitted_peer_basis(f.run_dir, 'FEAT-001', 'WAVE-001', assignments[0], basis)
            path.write_bytes(before)
            root = path.parent
            receipt_path = root / 'receipt.json'
            saved = read(receipt_path)
            changed_receipt = {k: v for k, v in saved.items() if k not in {'remaining_exclusive', 'receipt_sha256'}}
            changed_receipt['receipt_sha256'] = digest(changed_receipt)
            pointer = support._pointer(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002')
            originals = {p: p.read_bytes() for p in (receipt_path, path, pointer)}
            write(receipt_path, changed_receipt)
            write(path, {'receipt_sha256': changed_receipt['receipt_sha256']})
            if revision == revision2:
                write(pointer, {**read(pointer), 'receipt_sha256': changed_receipt['receipt_sha256']})
            with self.assertRaises(WorkflowError):
                support.verify_admitted_peer_basis(f.run_dir, 'FEAT-001', 'WAVE-001', assignments[0], basis)
            for p, raw in originals.items():
                p.write_bytes(raw)
        self.complete_wave(f)

    def test_exact_pointer_cut_replays_and_foreign_pending_state_denies(self):
        f, assignments, receipt, termination = self.fixture()
        self.helper(f, assignments[1], receipt, termination, cut='pointer')

    def test_exact_approval_cut_replays_and_foreign_pending_state_denies(self):
        f, assignments, receipt, termination = self.fixture()
        self.helper(f, assignments[1], receipt, termination, cut='approval')

    def test_failed_qualification_and_nested_candidate_recovery_preserve_peers(self):
        self.nested_lifecycle(inherited=True)

    def test_narrow_parent_cannot_gain_unproven_candidate_obligations(self):
        self.nested_lifecycle(inherited=False)

    def nested_lifecycle(self, *, inherited):
        f, assignments, receipt, termination = self.fixture()
        owner = support._repair_owner()
        parent = None
        if inherited:
            event = owner.capture_worker_failure(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002',
                read(receipt)['receipt_sha256'], self.payload('PLAN_DEFECT', 'synthetic-prior-plan'))['event']
            classification = owner.classify_failure(f.run_dir, 'FEAT-001', event['event_id'])['classification']
            self.assertEqual(len(classification['invalidates']), 8)
            parent = owner.begin_remediation(f.run_dir, 'FEAT-001', classification['classification_id'], 'localized',
                'Retain the synthetic prior plan obligations.', 'evidence/synthetic-prior-plan.json')['attempt']
        selected, revision, helper, review_path, _ = self.helper(f, assignments[1], receipt, termination)
        blocked, stopped, _ = f.result_ingest(selected, 'blocked')
        regression = f.run_dir / 'context/synthetic-qualification.json'
        write(regression, {'observation': 'Synthetic pre-oracle helper failure.'})
        qualification = f.run_dir / 'evidence/qualification.json'
        write(qualification, {'schema': support.QUALIFICATION, 'execution_id': 'FEAT-001',
            'wave_id': 'WAVE-001', 'task_id': 'TASK-002', 'dispatch_id': helper['dispatch_id'],
            'helper_revision_id': revision['revision_id'], 'worker_result_receipt_sha256': read(blocked)['receipt_sha256'],
            'original_oracle_status': 'not_run', 'reason': 'introduced_helper_regression', 'causality': 'proven',
            'changed_helpers': read(review_path)['files'], 'regression_evidence': str(regression.relative_to(f.run_dir)),
            'regression_evidence_sha256': digest(read(regression))})
        failed = support.verify_failed_qualification(f.run_dir, 'FEAT-001', helper['dispatch_id'],
                    str(qualification.relative_to(f.run_dir)), f.session)
        files = ['tests/candidate/test_setup.py']
        event = owner.capture_candidate_test_failure(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002',
            read(blocked)['receipt_sha256'], self.payload('TEST_DEFECT', 'candidate-setup'), files)['event']
        from test_repair_control import localized_diagnosis
        diagnosis = localized_diagnosis(event)
        diagnosis.update(result='test_defect', affected_files=files,
            bounded_repair_target='Only candidate test setup.', required_regression_test='Run the original unchanged oracle.')
        diagnosis = owner.record_diagnosis(f.run_dir, diagnosis)['diagnosis']
        classification = owner.classify_failure(f.run_dir, 'FEAT-001', event['event_id'], diagnosis['diagnosis_id'])['classification']
        child = owner.begin_remediation(f.run_dir, 'FEAT-001', classification['classification_id'], 'localized',
            'Correct the diagnosed candidate test.', 'evidence/candidate-test.json')['attempt']
        reconcile.authorize_recovery(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002', stopped,
            f.session, session_hash('remaining-test-worker'))
        engine.recover_task(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002', 'remaining-test-worker',
            Path(selected['scope_cwd']), expected_attempt=2, confirmed_stopped=True)
        self.finish(f, selected, 'remaining-test-worker')
        if not inherited:
            before = owner._control_path(f.run_dir, 'FEAT-001').read_bytes()
            with self.assertRaisesRegex(owner.RepairControlError, 'broader obligations lack'):
                owner.complete_remediation(f.run_dir, 'FEAT-001', child['dispatch_id'], 'succeeded',
                                           'evidence/actual-private-task-acceptance.json')
            self.assertEqual(owner._control_path(f.run_dir, 'FEAT-001').read_bytes(), before)
            return
        owner.complete_remediation(f.run_dir, 'FEAT-001', child['dispatch_id'], 'succeeded',
                                   'evidence/actual-private-task-acceptance.json')
        self.assertEqual(owner._load_control(f.run_dir, 'FEAT-001')['active_blocker']['attempts'][0]['dispatch_id'],
                         helper['dispatch_id'])
        owner.complete_remediation(f.run_dir, 'FEAT-001', helper['dispatch_id'], 'succeeded',
                                   'evidence/actual-private-stopped-intake.json')
        self.complete_wave(f)
        self.assertEqual(support.verify_failed_qualification(f.run_dir, 'FEAT-001', helper['dispatch_id'],
            str(qualification.relative_to(f.run_dir)), f.session, admitted=failed), failed)
        self.assertEqual(owner.capture_candidate_test_failure(f.run_dir, 'FEAT-001', 'WAVE-001', 'TASK-002',
            read(blocked)['receipt_sha256'], self.payload('TEST_DEFECT', 'candidate-setup'), files)['event'], event)
        control = owner._load_control(f.run_dir, 'FEAT-001')
        self.assertEqual(control['feature_dispatches'], 3)
        self.assertEqual(control['active_blocker']['attempts'][0]['dispatch_id'], parent['dispatch_id'])
        self.assertEqual(len({row['surface'] for row in control['invalidations']}), 8)


if __name__ == '__main__':
    unittest.main()
