"""Pure resource refusal evidence; real Git/native boundaries are separate."""
from pathlib import Path
import hashlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'worktree/scripts'))
import workflow_execution as engine
import workflow_resource_scopes as scopes
from workflow_state import read, write, digest as state_digest
from test_workflow_resource_scopes import author_review, body
import repair_control as owner
import repair_replanning

SCHEMA = 'agentic-sdlc/resource-review-refusal-observation-v1'
MESSAGE = 'resource review identity or scoped task coverage changed'


def files_for(run, plans, wrapper):
    paths = {wrapper}
    for plan in plans:
        paths.update(Path(str(plan) + suffix) for suffix in ('', '.lock', '.acceptance.json', '.validation.json'))
        review = scopes.review_path(plan)
        if review.exists():
            paths.add(review)
            for task in read(review)['tasks'].values():
                for ref in task['evidence']:
                    evidence = run / ref['path']
                    paths.add(evidence)
                    paths.update(run / item['path'] for item in read(evidence)['source_files'].values())
    return {str(p.relative_to(run)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def record_refusal(run, previous, plan):
    # This is one declared test invocation, never execution of retained wrapper code.
    code = ('from pathlib import Path; import workflow_execution as e; import workflow_resource_scopes as s; '
            f'r=Path({str(run)!r}); p=Path({str(plan)!r}); old=Path({str(previous)!r}); '
            "s.verify(r,'FEAT-001',p,e.parse_locked_plan(p.read_text()),previous_plan=old)")
    argv = [sys.executable, '-B', '-c', code]
    import os
    result = subprocess.run(argv, cwd=Path(engine.__file__).parent, capture_output=True, text=True,
                            env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    if result.returncode != 1 or not result.stderr.endswith('workflow_execution.ExecutionError: ' + MESSAGE + '\n'):
        raise AssertionError(result)
    wrapper = run / 'evidence/resource-refusal.json'
    write(wrapper, {'argv': argv, 'started_at': '2026-01-01T00:00:00+00:00',
                    'ended_at': '2026-01-01T00:00:01+00:00', 'elapsed_seconds': 1.0,
                    'exit_code': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr})
    observed = run / 'context/resource-refusal.json'
    write(observed, {'schema': SCHEMA, 'boundary': 'workflow_resource_scopes.verify',
                     'wrapper': {'path': str(wrapper.relative_to(run)),
                                 'sha256': hashlib.sha256(wrapper.read_bytes()).hexdigest()},
                     'plan_path': str(plan.relative_to(run)), 'previous_plan_path': str(previous.relative_to(run)),
                     'result': {'code': 'RESOURCE_SCOPE_INVALID', 'status': 'error', 'message': MESSAGE},
                     'files': files_for(run, [previous, plan], wrapper)})
    return observed


class ResourceRefusalPureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Path(tmp.name).resolve()
        (self.run / 'plans').mkdir()
        self.previous = self.run / 'plans/FEAT-001.plan.v1.md'
        self.plan = self.run / 'plans/FEAT-001.plan.v2.md'
        self.previous.write_text(body())
        author_review(self.run, 'FEAT-001', self.previous)
        # The predecessor has no scoped tasks and therefore no review/header.
        scopes.review_path(self.previous).unlink()
        self.previous.write_text(body())
        self.plan.write_text(body('resource:database:db:a; runtime:db:a').replace('Plan v1', 'Plan v2'))
        review = author_review(self.run, 'FEAT-001', self.plan, prior=self.previous)
        original_sha = scopes.digest(review)
        # Match the actual rejected builder: wrong digest family also affects
        # embedded references. Intake diagnoses these bytes; it grants no scope.
        for row in review['tasks'].values():
            for ref in row['evidence']:
                ref['sha256'] = state_digest(read(self.run / ref['path']))
        for key, suffix in [('acceptance_sha256', '.acceptance.json'), ('validation_sha256', '.validation.json')]:
            review[key] = state_digest(read(Path(str(self.plan) + suffix)))
        write(scopes.review_path(self.plan), review)
        text = self.plan.read_text().replace(original_sha, state_digest(review))
        self.plan.write_text(text)
        for plan in (self.previous, self.plan):
            Path(str(plan) + '.lock').write_text(hashlib.sha256(plan.read_bytes()).hexdigest() + '\n')
        self.observed = record_refusal(self.run, self.previous, self.plan)

    def test_exact_pure_refusal_observation_is_admitted(self):
        result = repair_replanning.observation(owner, self.run, 'FEAT-001', self.observed)
        self.assertEqual(result['plan_path'], str(self.plan.relative_to(self.run)))
        self.assertEqual(result['value']['schema'], SCHEMA)
        review = read(scopes.review_path(self.plan))
        ref = review['tasks']['TASK-001']['evidence'][0]
        self.assertNotEqual(ref['sha256'], scopes.digest(read(self.run / ref['path'])))
        with self.assertRaisesRegex(engine.ExecutionError, MESSAGE):
            scopes.verify(self.run, 'FEAT-001', self.plan, engine.parse_locked_plan(self.plan.read_text()), previous_plan=self.previous)

    def observe(self):
        return repair_replanning.observation(owner, self.run, 'FEAT-001', self.observed)

    def test_wrong_boundary_wrapper_or_inventory_denied_without_execution(self):
        original = read(self.observed)
        for key, value in [('schema', 'other'), ('boundary', 'arbitrary.call'),
                           ('result', {**original['result'], 'code': 'UNKNOWN'}),
                           ('previous_plan_path', '../plans/escape'), ('plan_path', '.'),
                           ('plan_path', original['previous_plan_path']),
                           ('files', {}), ('files', {**original['files'], 'evidence/unrelated.txt': 'f' * 64})]:
            with self.subTest(key=key):
                write(self.observed, {**original, key: value})
                with self.assertRaises((owner.RepairControlError, OSError)):
                    self.observe()
        write(self.observed, original)
        wrapper_path = self.run / original['wrapper']['path']
        wrapper = read(wrapper_path)
        for key, value in [('exit_code', True), ('exit_code', 0), ('stdout', 'passed'),
                           ('stderr', 'workflow_execution.ExecutionError: ' + MESSAGE + '\n'),
                           ('argv', 'not a list')]:
            with self.subTest(key=key):
                write(wrapper_path, {**wrapper, key: value})
                changed = read(self.observed)
                sha = hashlib.sha256(wrapper_path.read_bytes()).hexdigest()
                changed['files'][str(wrapper_path.relative_to(self.run))] = sha
                changed['wrapper']['sha256'] = sha
                write(self.observed, changed)
                with self.assertRaises(owner.RepairControlError):
                    self.observe()
        write(wrapper_path, wrapper)
        write(self.observed, original)
        # The bytes may describe arbitrary caller code; the observer never runs it.
        with mock.patch('subprocess.run', side_effect=AssertionError('retained wrapper executed')):
            self.observe()

    def test_complete_closure_detects_omission_tampering_and_unsafe_source(self):
        original = read(self.observed)
        for relative in original['files']:
            with self.subTest(relative=relative):
                changed = {**original, 'files': {k: v for k, v in original['files'].items() if k != relative}}
                write(self.observed, changed)
                with self.assertRaises(owner.RepairControlError):
                    self.observe()
                write(self.observed, original)
                path = self.run / relative
                before = path.read_bytes()
                path.write_bytes(before + b'\n')
                with self.assertRaises(owner.RepairControlError):
                    self.observe()
                path.write_bytes(before)
        source_name = next(name for name in original['files'] if name.endswith('/source.txt'))
        source = self.run / source_name
        before = source.read_bytes()
        source.unlink()
        source.symlink_to(self.previous)
        with self.assertRaises((owner.RepairControlError, engine.ExecutionError)):
            self.observe()
        source.unlink()
        source.write_bytes(before)
        source.chmod(0o600)
        self.observe()

    def test_successful_or_different_canonical_result_is_not_a_failure(self):
        import test_workflow_resource_scopes as fixtures
        original = read(self.observed)
        review = fixtures.author_review(self.run, 'FEAT-001', self.plan, prior=self.previous)
        Path(str(self.plan) + '.lock').write_text(hashlib.sha256(self.plan.read_bytes()).hexdigest() + '\n')
        original['files'] = files_for(self.run, [self.previous, self.plan], self.run / original['wrapper']['path'])
        write(self.observed, original)
        with self.assertRaisesRegex(owner.RepairControlError, 'now passes'):
            self.observe()
        review['tasks']['TASK-001']['shared_effects'] = 'unowned'
        fixtures.bind(self.plan, review)
        Path(str(self.plan) + '.lock').write_text(hashlib.sha256(self.plan.read_bytes()).hexdigest() + '\n')
        original['files'] = files_for(self.run, [self.previous, self.plan], self.run / original['wrapper']['path'])
        write(self.observed, original)
        with self.assertRaisesRegex(owner.RepairControlError, 'no longer reproduces'):
            self.observe()

    def test_reopened_input_change_after_initial_inventory_is_denied(self):
        original = scopes.verify
        def changed(*args, **kwargs):
            path = scopes.review_path(self.plan)
            path.write_bytes(path.read_bytes() + b'\n')
            return original(*args, **kwargs)
        with mock.patch.object(scopes, 'verify', changed), self.assertRaisesRegex(owner.RepairControlError, 'changed'):
            self.observe()


class ResourceRefusalGitTests(unittest.TestCase):
    def setUp(self):
        import test_repair_replanning as fixtures
        import test_workflow_execution as git_fixtures
        self.fixture = fixtures.ReplanningTests(methodName='runTest')
        original_prepare = git_fixtures.GitLifecycleTests.prepare

        def nested_revision(coordinator):
            from test_repair_control import failure_payload
            for kind, component in [('ENVIRONMENT_DEFECT', 'retained-environment'), ('TEST_DEFECT', 'sealed-test')]:
                payload = failure_payload(proposed=kind, component=component, commit=self.fixture.tdd,
                    lifecycle='active_task', independent='A separately proven boundary retains its own repair authority.')
                payload.update(phase='sdlc-implement-plan', fingerprints={
                    **{key: 'sha256:' + value for key, value in self.fixture.before.items()},
                    'plan': 'sha256:' + coordinator['plan_digest'], 'basis': 'sha256:' + self.fixture.old_basis})
                event = owner.record_failure_event(self.fixture.run_dir, payload)['event']
                classification = owner.classify_failure(self.fixture.run_dir, 'FEAT-001', event['event_id'])['classification']
                dispatch = owner.begin_remediation(self.fixture.run_dir, 'FEAT-001', classification['classification_id'],
                    'localized', 'Correct only the independently proven ' + component, 'evidence/' + component)['attempt']
                if kind == 'ENVIRONMENT_DEFECT':
                    self.environment_parent = dispatch
                else:
                    self.fixture.classification, self.fixture.dispatch = classification, dispatch

        self.fixture.classify = nested_revision

        def prepare_with_future(instance):
            text = instance.plan.read_text()
            future = text.split('### TASK-001', 1)[1].replace('- Depends on: none', '- Depends on: TASK-001')
            future = future.replace('src/a.py', 'docs/future.md').replace('code:a; runtime:design-test', 'docs:future')
            instance.plan.write_text(text + '### TASK-002' + future)
            return original_prepare(instance)

        with mock.patch.object(git_fixtures.GitLifecycleTests, 'prepare', prepare_with_future):
            self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.run, self.previous = self.fixture.run_dir, self.fixture.fixture.plan
        self.plan = self.fixture.replacement
        text = self.previous.read_text().replace('Plan v1', 'Plan v2')
        text = text.replace('- Depends on: TASK-001', '- Depends on: TASK-003')
        new = self.previous.read_text().split('### TASK-001', 1)[1].split('### TASK-002', 1)[0]
        new = new.replace('code:a; runtime:design-test', 'code:a; runtime:design-test; resource:database:design-test')
        self.plan.write_text(text + '### TASK-003' + new)
        for suffix in ('.acceptance.json', '.validation.json'):
            Path(str(self.plan) + suffix).unlink()
        review = author_review(self.run, 'FEAT-001', self.plan, prior=self.previous)
        self.plan.write_text(self.plan.read_text().replace(scopes.digest(review), state_digest(review)))
        for plan in (self.previous, self.plan):
            Path(str(plan) + '.lock').write_text(hashlib.sha256(plan.read_bytes()).hexdigest() + '\n')
        self.observed = record_refusal(self.run, self.previous, self.plan)
        self.fixture.observed = self.observed

    def capture(self, kind='plan'):
        return self.fixture.capture(kind=kind)

    def test_future_reserved_wave_is_not_an_unallocated_declaration(self):
        coordinator = engine._load_coordinator(self.run, 'FEAT-001')
        path = self.run / 'resource-reservations/FEAT-001-WAVE-002.json'
        write(path, {'schema': 'workflow/wave-reservation-v1', 'execution_id': 'FEAT-001',
                     'wave_id': 'WAVE-002', 'task_ids': ['TASK-002'], 'policy_sha256': 'f' * 64})
        with self.assertRaises(owner.RepairControlError):
            repair_replanning._future_snapshot(owner, self.run, 'FEAT-001', coordinator)
        path.unlink()
        import workflow_projects as projects
        home = self.run.parent.parent.parent
        capacity_path, capacity = projects._capacity(home)
        original = capacity_path.read_bytes() if capacity_path.exists() else None
        for field, value in [('worktrees', 'FEAT-001/WAVE-002/TASK-002'),
                             ('workers', 'FEAT-001/WAVE-002/TASK-002'),
                             ('waiting_waves', 'FEAT-001/WAVE-002'), ('active_waves', 'FEAT-001/WAVE-002')]:
            row = {'sequence': 1, 'admitted': True, 'workers': [], 'worktrees': [],
                   'last_wave': 0, 'waiting_waves': [], 'active_waves': [], 'native_ceiling': 1}
            row[field] = [value]
            changed = {**capacity, 'runs': {**capacity['runs'], str(self.run): row}}
            write(capacity_path, changed)
            with self.subTest(field=field), self.assertRaises(owner.RepairControlError):
                repair_replanning._future_snapshot(owner, self.run, 'FEAT-001', coordinator)
        if original is None:
            capacity_path.unlink()
        else:
            capacity_path.write_bytes(original)
        repair_replanning._future_snapshot(owner, self.run, 'FEAT-001', coordinator)
        # Existing real-Git fixtures use nonshared admission. Exercise only the
        # authoritative shared-admission flag here; no registry is manufactured.
        with mock.patch('workflow_objectives.validate_run', return_value=({'shared_admission': True}, None)):
            for missing in ('row', 'registry'):
                if missing == 'row':
                    write(capacity_path, {**capacity, 'runs': {}})
                elif capacity_path.exists():
                    capacity_path.unlink()
                with self.subTest(missing=missing), self.assertRaisesRegex(owner.RepairControlError, 'authority is missing'):
                    repair_replanning._future_snapshot(owner, self.run, 'FEAT-001', coordinator)
        if original is not None:
            capacity_path.write_bytes(original)

    def test_complete_foreign_predecessor_refusal_does_not_bind_sealed_revision(self):
        import shutil
        foreign = self.previous.with_name('FEAT-001.plan.v99.md')
        foreign.write_bytes(self.previous.read_bytes() + b'\n')
        for suffix in ('.acceptance.json', '.validation.json'):
            shutil.copy2(Path(str(self.previous) + suffix), Path(str(foreign) + suffix))
        Path(str(foreign) + '.lock').write_text(hashlib.sha256(foreign.read_bytes()).hexdigest() + '\n')
        # Failure still reproduces with this complete, well-formed predecessor.
        self.observed = record_refusal(self.run, foreign, self.plan)
        self.fixture.observed = self.observed
        repair_replanning.observation(owner, self.run, 'FEAT-001', self.observed)
        before = owner._control_path(self.run, 'FEAT-001').read_bytes()
        with self.assertRaisesRegex(owner.RepairControlError, 'predecessor'):
            self.capture()
        self.assertEqual(before, owner._control_path(self.run, 'FEAT-001').read_bytes())

    def test_owner_gap_then_plan_repair_normal_replan_preserves_history_and_parent(self):
        from test_workflow_fixture import seed_readiness
        originals = {name: (self.run / name).read_bytes() for name in read(self.observed)['files']}
        assignment = self.fixture.original_assignment
        basis = (self.run / 'objective-impact/execution/FEAT-001.json').read_bytes()
        helper = self.capture('owner-gap')['event']
        self.assertEqual(helper['operation'], 'resource-scopes-verify')
        self.assertFalse(self.capture('owner-gap')['created'])
        charged = self.fixture.charge(helper)
        snapshot = owner._replanning_call('historical', self.run, helper)['context']['future_declarations']
        self.assertEqual(snapshot['waves'][0]['wave']['wave_id'], 'WAVE-002')
        parent = owner._load_suspension(self.run, 'FEAT-001', charged['control']['suspended_repairs'][-1])
        from test_repair_control import failure_payload
        interrupted = failure_payload(proposed='PLAN_DEFECT', lifecycle='prepared')
        interrupted.update(phase='sdlc-create-plan', operation='replan-future', observed=MESSAGE,
                           integration_commit=helper['integration_commit'], fingerprints=helper['fingerprints'])
        with self.assertRaises(owner.RepairControlError):
            repair_replanning.resumption_bridge(owner, self.run, helper, parent, interrupted, count=3)
        done = owner.complete_remediation(self.run, 'FEAT-001', charged['attempt']['dispatch_id'],
                                          'succeeded', 'evidence/synthetic-intake-verification')
        self.assertEqual(done['resumed_dispatch_id'], self.fixture.dispatch['dispatch_id'])
        plan_event = self.capture()['event']
        planned = self.fixture.charge(plan_event)
        self.assertEqual(planned['control']['feature_dispatches'], 4)
        self.assertEqual(basis, (self.run / 'objective-impact/execution/FEAT-001.json').read_bytes())
        invalidations = planned['control']['invalidations']
        corrected = self.plan.with_name('FEAT-001.plan.v3.md')
        corrected.write_text(self.plan.read_text().replace('Plan v2', 'Plan v3'))
        author_review(self.run, 'FEAT-001', corrected, prior=self.previous)
        Path(str(corrected) + '.lock').write_text(hashlib.sha256(corrected.read_bytes()).hexdigest() + '\n')
        scopes.verify(self.run, 'FEAT-001', corrected, engine.parse_locked_plan(corrected.read_text()), previous_plan=self.previous)
        seed_readiness(self.run, 'FEAT-001', corrected)
        result = engine.replan_future(self.run, 'FEAT-001', corrected, None)
        self.assertEqual(result['plan_digest'], hashlib.sha256(corrected.read_bytes()).hexdigest())
        restored = owner.complete_remediation(self.run, 'FEAT-001', planned['attempt']['dispatch_id'],
                                              'succeeded', 'evidence/synthetic-corrected-replan')
        self.assertEqual(restored['resumed_dispatch_id'], self.fixture.dispatch['dispatch_id'])
        self.assertEqual(restored['control']['feature_dispatches'], 4)
        self.assertEqual(restored['control']['invalidations'], invalidations)
        self.assertEqual(len(restored['control']['suspended_repairs']), 1)
        retained_parent = owner._load_suspension(self.run, 'FEAT-001', restored['control']['suspended_repairs'][0])
        self.assertEqual(retained_parent['dispatch_id'], self.environment_parent['dispatch_id'])
        self.assertFalse(owner.complete_remediation(self.run, 'FEAT-001', planned['attempt']['dispatch_id'],
            'succeeded', 'evidence/synthetic-corrected-replan')['updated'])
        with mock.patch('workflow_projects._capacity', side_effect=AssertionError('historical registry reread')):
            self.assertEqual(owner._load_event(self.run, 'FEAT-001', helper['event_id']), helper)
            self.assertEqual(owner._load_event(self.run, 'FEAT-001', plan_event['event_id']), plan_event)
        self.assertEqual(read(engine.assignment_path(self.run, 'FEAT-001', 'WAVE-001', 'TASK-001')), assignment)
        self.assertEqual({name: (self.run / name).read_bytes() for name in originals}, originals)
        self.assertEqual(self.fixture.candidate.read_bytes(), self.fixture.candidate_bytes)

    def test_planned_effects_current_drift_and_foreign_predecessor_deny_without_charge(self):
        c = engine._load_coordinator(self.run, 'FEAT-001')
        path = engine.task_path(self.run, 'FEAT-001', 'WAVE-002', 'TASK-002')
        original = read(path)
        before = owner._control_path(self.run, 'FEAT-001').read_bytes()
        for delta in ({'attempt': 1}, {'assignment_digest': 'f' * 64}, {'result_digest': 'f' * 64},
                      {'worker_session_hash': 'f' * 64}, {'status': 'running'}, {'finish_intent': {}}):
            write(path, {**original, **delta})
            with self.assertRaises(owner.RepairControlError):
                self.capture()
            write(path, original)
        root = engine.execution_dir(self.run, 'FEAT-001')
        for hidden in [root / 'assignments/WAVE-002/TASK-002.json', root / 'results/WAVE-002/TASK-002.json',
                       root / 'worker-results/WAVE-002/TASK-002-0001.json',
                       root / 'incoming-handoffs/WAVE-002/TASK-002.json', root / 'admissions/TASK-002.json',
                       root / 'terminations/WAVE-002-TASK-002-attempt-1.json',
                       root / ('retired-workers/' + 'f' * 64 + '/snapshot.json')]:
            write(hidden, {'hidden': True})
            with self.assertRaises(owner.RepairControlError):
                self.capture()
            hidden.unlink()
            if hidden.name == 'snapshot.json':
                hidden.parent.rmdir()
        event = self.capture()['event']
        wave_path = engine.wave_path(self.run, 'FEAT-001', 'WAVE-002')
        wave = read(wave_path)
        write(wave_path, {**wave, 'capacity': wave['capacity'] + 1})
        with self.assertRaises(owner.RepairControlError):
            self.fixture.charge(event)
        write(wave_path, wave)
        self.assertEqual(owner._load_control(self.run, 'FEAT-001')['feature_dispatches'], 2)
        self.assertNotEqual(before, owner._control_path(self.run, 'FEAT-001').read_bytes())
        proof = owner._replanning_call('historical', self.run, event)
        import copy
        changed = copy.deepcopy(proof['context']['future_declarations'])
        changed['waves'][0]['tasks'][0]['attempt'] = 1
        with self.assertRaises(owner.RepairControlError):
            repair_replanning._future_snapshot(owner, self.run, 'FEAT-001', c, admitted=changed)


if __name__ == '__main__':
    unittest.main()
