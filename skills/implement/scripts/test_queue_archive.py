"""Immutable archive policy and protected Store tests; never live queue authority."""

import copy
import hashlib
import json
import os
import time
import unittest
import uuid
from unittest.mock import patch

import test_dispatch_heartbeat as dispatch
from test_ready_queue import QueueFixture, put_payload, queue, task_spec

heartbeat = dispatch.heartbeat


class ArchivePolicyTests(QueueFixture):
    def setUp(self):
        super().setUp()
        self.objects = {}

    def read_object(self, reference):
        raw = self.objects[
            (reference["segment_id"], reference["kind"], reference["sha256"])
        ]
        self.assertEqual(hashlib.sha256(raw).hexdigest(), reference["sha256"])
        self.assertEqual(len(raw), reference["bytes"])
        return json.loads(raw)

    def lookup(self, namespace, key):
        reference = queue.archive_lookup(
            self.state["history"]["roots"][namespace],
            self.state["history"]["family"]["id"],
            namespace,
            key,
            self.read_object,
        )
        return (
            {"reference": reference, "value": self.read_object(reference)}
            if reference
            else None
        )

    def apply_request(self, request, *, expected=None, adopted=None):
        revision = self.state["revision"] if self.state else 0
        archive = None
        if request["operation"] == "archive":
            family = queue.archive_family(self.state, request["request_id"])
            archive = {
                "draft": queue.ArchiveDraft(
                    family["id"], self.opaque(), self.read_object
                ),
                "source_bytes": queue.storage_encoded(self.state),
                "last_ack_cycle": None,
            }
        value, result = queue.apply(
            self.state,
            request,
            expected_revision=revision if expected is None else expected,
            identity=self.identity,
            epoch=self.epoch,
            generation=self.generation,
            now=self.now,
            token_factory=self.opaque,
            adopted=adopted,
            history=self.lookup,
            archive=archive,
        )
        if archive and not result.get("replayed"):
            draft = archive["draft"]
            self.objects.update(
                ((draft.segment_id, kind, digest), raw)
                for (kind, digest), raw in draft.objects.items()
            )
        self.state = value
        return result

    def archive_now(self):
        return self.apply(
            "archive",
            source_sha256=hashlib.sha256(queue.storage_encoded(self.state)).hexdigest(),
            evidence_ref="evidence/archive",
            evidence_sha256="7" * 64,
        )

    def test_archive_reclaims_old_receipts_without_resetting_revision(self):
        self.put(task_spec("finished"))
        self.reconcile()
        self.propose("finished")
        self.accept("finished")
        for _ in range(4):
            self.reconcile()
        before = self.state
        self.apply(
            "archive",
            source_sha256=queue.digest(before),
            evidence_ref="evidence/archival",
            evidence_sha256="7" * 64,
        )
        self.assertEqual(self.state["version"], 2)
        self.assertEqual(self.state["revision"], before["revision"] + 1)
        self.assertLess(len(queue.receipts(self.state)), len(before["receipts"]))

    def test_archive_exact_replay_and_changed_replay(self):
        original = self.request("put", **put_payload([task_spec("task")]))
        result = self.apply_request(original)
        self.reconcile()
        self.reconcile()
        self.archive_now()
        self.assertIsNotNone(self.lookup("requests", original["request_id"]))
        before = copy.deepcopy(self.state)
        self.assertEqual(
            self.apply_request(original, expected=0),
            {**result, "replayed": True, "dispatch_allowed": False},
        )
        self.assertEqual(self.state, before)
        changed = {
            **original,
            "payload": {**original["payload"], "plan_sha256": "9" * 64},
        }
        with self.assertRaisesRegex(ValueError, "changed replay"):
            self.apply_request(changed, expected=0)
        self.assertEqual(self.state, before)

    def test_archive_terminal_dependency_witnesses_and_identity_collision(self):
        for disposition in ("accept", "retire"):
            with self.subTest(disposition=disposition):
                self.setUp()
                spec = task_spec("original")
                self.put(spec, task_spec("dependent", depends_on=["original"]))
                self.reconcile()
                self.propose("original")
                if disposition == "accept":
                    self.accept("original")
                else:
                    self.apply(
                        "retire",
                        task_id="original",
                        evidence_ref="evidence/retired",
                        evidence_sha256="8" * 64,
                    )
                retained = copy.deepcopy(self.state["tasks"]["original"])
                self.archive_now()
                self.assertNotIn("original", self.state["tasks"])
                self.assertEqual(
                    self.lookup("tasks", "original")["value"]["task"], retained
                )
                self.assertEqual(
                    self.state["dependencies"]["original"]["state"], retained["state"]
                )
                self.assertEqual(
                    "dependent" in self.summary()["ready_ids"], disposition == "accept"
                )
                self.put(spec)
                self.assertNotIn("original", self.state["tasks"])
                self.reject("put", **put_payload([{**spec, "priority": 99}]))
                self.reject("retry", task_id="original", reason_ref="evidence/retry")

    def test_changed_producer_blocks_transitive_consumers_across_archival(self):
        for archive in (False, True):
            with self.subTest(archive=archive):
                self.setUp()
                self.put(task_spec("input", criterion_pins={"source": "a" * 64}),
                         task_spec("middle", depends_on=["input"], criterion_pins={"consumer": "b" * 64}),
                         *(task_spec(key, depends_on=["middle"], criterion_pins={"consumer": "b" * 64})
                           for key in ("queued", "draft")),
                         task_spec("independent", criterion_pins={"consumer": "b" * 64}))
                self.reconcile()
                rows = [{"id": key, "unit_id": "area", "definition_sha256": digest * 64}
                        for key, digest in (("source", "a"), ("consumer", "b"))]
                basis = dict(heartbeat_token=None, backlog_ref="review/basis", eligible_areas=[],
                             unit_catalog=[{"id": "area", "definition_sha256": "e" * 64}])
                self.apply("open-cycle", **basis, trigger="start", backlog_sha256="c" * 64, criterion_catalog=rows)
                for key in ("input", "middle"):
                    self.propose(key, worker_id="worker-" + key)
                    self.accept(key)
                self.propose("draft", worker_id="worker-draft")
                self.epoch, self.generation = "3" * 32, "4" * 32
                self.reconcile()
                if archive:
                    self.archive_now()
                    self.assertNotIn("input", self.state["tasks"])
                    self.assertNotIn("middle", self.state["tasks"])
                self.apply("open-cycle", **basis, trigger="resume", backlog_sha256="d" * 64,
                           criterion_catalog=[{**rows[0], "definition_sha256": "f" * 64}, rows[1]])
                self.reconcile()
                view = queue.summary(self.state, identity=self.identity, epoch=self.epoch,
                                     generation=self.generation, now=self.now, history=self.lookup)
                self.assertEqual(view["dispatchable_ids"], ["independent"])
                detail = next(row for row in view["tasks"] if row["id"] == "queued")
                self.assertEqual(detail["readiness_reason"], "dependency_criterion_changed")
                self.assertEqual(detail["waiting_for"], ["middle"])
                self.reject("claim", task_id="queued", worker_id=None)
                with self.assertRaisesRegex(ValueError, "dependency criteria changed"):
                    self.accept("draft")
                self.assertEqual(self.state["tasks"]["draft"]["state"], "proposed")
                self.propose("independent")
                self.accept("independent")

    def test_archive_lookup_missing_node_is_not_authenticated_absence(self):
        self.put(task_spec("task"))
        self.reconcile()
        self.reconcile()
        self.archive_now()
        self.assertIsNone(self.lookup("requests", "f" * 32))
        root = self.state["history"]["roots"]["requests"]
        del self.objects[(root["segment_id"], root["kind"], root["sha256"])]
        with self.assertRaises(KeyError):
            self.lookup("requests", "f" * 32)

    def test_archive_requires_quiescence_and_exact_raw_predecessor(self):
        self.put(task_spec("task"))
        self.reconcile()
        self.reject(
            "archive",
            source_sha256="f" * 64,
            evidence_ref="evidence/archive",
            evidence_sha256="7" * 64,
        )
        self.apply("claim", task_id="task", worker_id=None)
        with self.assertRaisesRegex(ValueError, "quiescence"):
            self.archive_now()

    def test_archive_suffix_claim_keeps_task_and_native_witness_current(self):
        self.put(task_spec("original"))
        self.reconcile()
        self.propose("original")
        self.accept("original")
        before = copy.deepcopy(self.state["tasks"]["original"])
        with patch.object(queue, "ARCHIVE_RECEIPTS", 2):
            self.archive_now()
        self.assertEqual(self.state["tasks"]["original"], before)
        queue.validate(self.state, self.identity)

    def test_archive_attempt_token_collision_refuses_without_losing_history(self):
        self.put(task_spec("original"), task_spec("next"))
        self.reconcile()
        self.propose("original")
        self.accept("original")
        token = self.state["tasks"]["original"]["attempts"][0]["id"]
        self.archive_now()
        found = self.lookup("attempts", token)
        self.assertEqual(found["value"]["task_id"], "original")
        before = copy.deepcopy(self.state)
        with self.assertRaisesRegex(ValueError, "token"):
            queue.apply(
                self.state,
                self.request("claim", task_id="next", worker_id=None),
                expected_revision=self.state["revision"],
                identity=self.identity,
                epoch=self.epoch,
                generation=self.generation,
                now=self.now,
                token_factory=lambda: token,
                history=self.lookup,
            )
        self.assertEqual(self.state, before)

    def test_archive_continues_beyond_original_receipt_and_task_limits(self):
        # A separately labelled synthetic finite-history fixture. Constructing
        # inert records is not native quiescence or task acceptance evidence.
        self.put(task_spec("retired"))
        self.reconcile()
        self.apply(
            "retire",
            task_id="retired",
            evidence_ref="evidence/retired",
            evidence_sha256="a" * 64,
        )
        template = copy.deepcopy(self.state["tasks"]["retired"])
        self.state["tasks"] = {
            f"historical-{i}": {
                **copy.deepcopy(template),
                "spec": task_spec(f"historical-{i}"),
            }
            for i in range(queue.MAX_TASKS)
        }
        original = copy.deepcopy(self.state["receipts"][0])
        journal = []
        for revision in range(1, queue.MAX_RECEIPTS - 2):
            item = copy.deepcopy(original)
            item.update(
                request_id=f"{2**100 + revision:032x}",
                prior_revision=revision - 1,
                expected_revision=revision - 1,
            )
            item["result"] = {"status": "applied", "revision": revision}
            journal.append(item)
        for item in copy.deepcopy(self.state["receipts"][1:3]):
            revision = len(journal) + 1
            item.update(prior_revision=revision - 1, expected_revision=revision - 1)
            item["result"]["revision"] = revision
            journal.append(item)
        self.state.update(receipts=journal, revision=len(journal))
        queue.validate(self.state, self.identity)
        original_request = journal[0]
        self.archive_now()
        self.put(*(task_spec(f"new-{i}") for i in range(queue.ARCHIVE_TASKS)))
        for index in range(8):
            self.reconcile()
        self.assertGreater(self.state["revision"], queue.MAX_RECEIPTS)
        self.archive_now()
        self.assertIsNotNone(self.lookup("requests", original_request["request_id"]))
        archived_count = sum(
            self.lookup("tasks", f"historical-{i}") is not None for i in range(128)
        )
        self.assertEqual(archived_count, 128)
        self.assertEqual(
            len(self.state["tasks"]) + archived_count,
            queue.MAX_TASKS + queue.ARCHIVE_TASKS,
        )
        self.assertLessEqual(len(queue.receipts(self.state)), queue.MAX_RECEIPTS)
        self.assertLessEqual(
            len(self.state["tasks"]) + len(self.state["dependencies"]), queue.MAX_TASKS
        )


class ArchiveStoreTests(dispatch.HeartbeatFixture):
    initialize = dispatch.ReadyQueueStoreTests.initialize
    apply_queue = dispatch.ReadyQueueStoreTests.apply_queue
    request_file = dispatch.ReadyQueueStoreTests.request_file
    queue_cli = dispatch.ReadyQueueStoreTests.queue_cli
    reconcile = dispatch.ReadyQueueStoreTests.reconcile
    observe_native = dispatch.ReadyQueueStoreTests.observe_native
    queue_state = dispatch.ReadyQueueStoreTests.queue_state
    repeated_reports = dispatch.ReadyQueueStoreTests.repeated_reports

    def complete(self, task_id):
        claim = self.apply_queue("claim", task_id=task_id, worker_id=None)
        worker = "worker-" + task_id
        self.apply_queue(
            "bind", task_id=task_id, token=claim["token"], worker_id=worker
        )
        self.reconcile(workers=[{"id": worker, "state": "quiescent"}])
        self.apply_queue(
            "settle",
            task_id=task_id,
            token=claim["token"],
            outcome="proposed",
            evidence_ref="evidence/output",
            evidence_sha256="a" * 64,
            quiescence_ref="evidence/quiescent",
            unlaunched=False,
        )
        self.apply_queue(
            "accept",
            task_id=task_id,
            evidence_ref="evidence/accepted",
            evidence_sha256="b" * 64,
            base_id=dispatch.BASE,
        )

    def test_archive_bounded_verification_avoids_predecessor_history_io(self):
        self.prepared()
        for index in range(2):
            if index:
                self.apply_queue(
                    "put",
                    **put_payload(
                        [
                            task_spec("task-1"),
                            task_spec("dependent-0", depends_on=["task-0"]),
                        ]
                    ),
                )
            self.complete("task-" + str(index))
            path = self.store.path / heartbeat.QUEUE
            raw = path.read_bytes()
            path.write_bytes(raw + b" " * (queue.MAX_BYTES - len(raw)))
            self.archive()
        self.apply_queue(
            "put", **put_payload([task_spec("dependent-1", depends_on=["task-1"])])
        )
        state = self.queue_state()
        self.assertEqual(len(state["dependencies"]), 2)
        self.assertEqual(
            len(
                {
                    item["predecessor"]["sha256"]
                    for item in state["dependencies"].values()
                }
            ),
            2,
        )
        self.assertTrue(
            all(
                item["predecessor"]["bytes"] == queue.MAX_BYTES
                for item in state["dependencies"].values()
            )
        )
        io = heartbeat.ArchiveIO(self.store, state["history"]["family"]["id"])
        started = time.monotonic()
        io.verify(state)
        measured = {
            "control": "two-distinct-4MiB-predecessors",
            "read_count": io.read_count,
            "read_bytes": io.read_bytes,
            "cache_bytes": sum(map(len, io.cache.values())),
            "elapsed_seconds": time.monotonic() - started,
        }
        print(json.dumps(measured, sort_keys=True))
        self.assertLess(io.read_bytes, 128 * 1024)
        self.assertLessEqual(sum(map(len, io.cache.values())), queue.MAX_BYTES)
        required = state["dependencies"]["task-0"]["task"]
        path = self.object_path(state, required)
        raw = path.read_bytes()
        path.write_bytes(raw.replace(b"accepted", b"retired ", 1))
        with self.assertRaises(ValueError):
            heartbeat.ArchiveIO(self.store, io.family).verify(state)
        path.write_bytes(raw)
        index = self.object_path(state, state["history"]["roots"]["tasks"])
        index.write_bytes(index.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            heartbeat.ArchiveIO(self.store, io.family).verify(state)

    def test_archive_cache_bound_and_explicit_snapshot_audit(self):
        self.prepared()
        io = heartbeat.ArchiveIO(self.store, "a" * 64)
        draft = queue.ArchiveDraft("a" * 64, "1" * 32, io.read)
        refs = [
            draft.put("receipt", {"fixture": str(index) * (3 * 1024 * 1024)})
            for index in range(2)
        ]
        predecessor = draft.put_bytes("predecessor", b"p" * queue.MAX_BYTES)
        chunk = draft.put_bytes("chunk", b"c" * queue.MAX_BYTES)
        io.stage(draft)
        for ref in refs + [predecessor, chunk]:
            io.raw(ref)
            self.assertLessEqual(sum(map(len, io.cache.values())), queue.MAX_BYTES)
        self.assertTrue(all(key[1] not in {"predecessor", "chunk"} for key in io.cache))
        path = self.object_path({"history": {"family": {"id": io.family}}}, predecessor)
        path.write_bytes(b"q" * queue.MAX_BYTES)
        with self.assertRaisesRegex(ValueError, "changed"):
            io.raw(predecessor)

    def archive_request(self):
        return self.request_file(
            "archive",
            source_sha256=hashlib.sha256(
                (self.store.path / heartbeat.QUEUE).read_bytes()
            ).hexdigest(),
            evidence_ref="evidence/private-archive",
            evidence_sha256="c" * 64,
        )

    def archive(self):
        request = self.archive_request()
        return request, self.store.queue_apply(
            self.generation, self.queue_state()["revision"], request
        )

    def prepared(self):
        self.initialize()
        self.reconcile()

    def object_path(self, state, reference):
        return (
            self.store.path.parent
            / "implement-queue-archives"
            / state["history"]["family"]["id"]
            / "segments"
            / reference["segment_id"]
            / heartbeat.ArchiveIO.name(reference)
        )

    def test_archive_store_replay_projection_binding_and_ordinary_evolution(self):
        self.prepared()
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        request, result = self.archive()
        state = self.queue_state()
        io = heartbeat.ArchiveIO(self.store, state["history"]["family"]["id"])
        io.verify(state, publication=True)
        checkpoint = io.read(state["history"]["checkpoint"])
        self.assertEqual(io.read(checkpoint["predecessor"]), before)
        self.assertFalse(result["dispatch_allowed"])
        self.assertTrue(
            self.store.queue_apply(self.generation, result["revision"] - 1, request)[
                "replayed"
            ]
        )
        self.reconcile()
        evolved = self.queue_state()
        io.verify(evolved)
        with self.assertRaisesRegex(ValueError, "projection changed"):
            io.verify(evolved, publication=True)
        self.assertEqual(
            evolved["history"]["checkpoint"], state["history"]["checkpoint"]
        )

    def test_archive_store_failure_before_and_after_staging_preserves_old_head(self):
        self.prepared()
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        original = heartbeat.ArchiveIO.stage
        for staged in (False, True):

            def fail(io, draft, staged=staged):
                if staged:
                    original(io, draft)
                raise OSError("synthetic staging interruption")

            with (
                self.subTest(staged=staged),
                patch.object(heartbeat.ArchiveIO, "stage", fail),
                self.assertRaises(OSError),
            ):
                self.archive()
            self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)
        self.assertEqual(self.archive()[1]["status"], "archived")

    def test_archive_store_post_replace_failure_replays_without_second_publication(
        self,
    ):
        self.prepared()
        request = self.archive_request()
        revision = self.queue_state()["revision"]
        original = self.store.write

        def fail(directory, name, value, **options):
            original(directory, name, value, **options)
            if name == heartbeat.QUEUE:
                raise OSError("synthetic post-replace interruption")

        with patch.object(self.store, "write", fail), self.assertRaises(OSError):
            self.store.queue_apply(self.generation, revision, request)
        published = (self.store.path / heartbeat.QUEUE).read_bytes()
        self.assertTrue(
            self.store.queue_apply(self.generation, revision, request)["replayed"]
        )
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), published)

    def test_archive_store_revocation_after_staging_preserves_old_head(self):
        self.prepared()
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        original = heartbeat.ArchiveIO.stage

        def revoke(io, draft):
            original(io, draft)
            self.store.invalidate()

        with (
            patch.object(heartbeat.ArchiveIO, "stage", revoke),
            self.assertRaisesRegex(ValueError, "predecessor changed"),
        ):
            self.archive()
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)
        self.assertEqual(self.store.status()["status"], "inactive")

    def test_archive_store_no_reclaim_is_fixed_nonpublication_cli_reason(self):
        self.initialize(count=0)
        # An open cycle makes every current receipt indispensable.
        self.apply_queue(
            "open-cycle",
            trigger="result",
            heartbeat_token=None,
            backlog_ref="plan/backlog",
            backlog_sha256="a" * 64,
            eligible_areas=[],
            unit_catalog=[],
        )
        self.reconcile()
        self.archive()
        request = self.archive_request()
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        status, out, err = self.queue_cli(request, self.queue_state()["revision"])
        self.assertEqual((status, err), (1, ""))
        self.assertEqual(
            json.loads(out),
            {
                "status": "rejected",
                "reason": "archive_no_reclaim",
                "dispatch_allowed": False,
            },
        )
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)

    def test_archive_store_unsafe_missing_and_changed_objects_refuse_without_repair(
        self,
    ):
        self.prepared()
        self.archive()
        state = self.queue_state()
        path = self.object_path(state, state["history"]["checkpoint"])
        original = path.read_bytes()
        head = (self.store.path / heartbeat.QUEUE).read_bytes()
        path.chmod(0o644)
        self.assertEqual(self.store.queue_status()["status"], "unavailable")
        path.chmod(0o600)
        path.write_bytes(original + b" ")
        self.assertEqual(self.store.queue_status()["status"], "unavailable")
        path.unlink()
        self.assertEqual(self.store.queue_status()["status"], "unavailable")
        target = path.parent / "fixture-object"
        target.write_bytes(original)
        target.chmod(0o600)
        path.symlink_to(target.name)
        self.assertEqual(self.store.queue_status()["status"], "unavailable")
        path.unlink()
        os.link(target, path)
        self.assertEqual(self.store.queue_status()["status"], "unavailable")
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), head)

    def test_archive_store_large_objects_are_bounded_chunks_with_exact_digest(self):
        self.prepared()
        io = heartbeat.ArchiveIO(self.store, "a" * 64)
        draft = queue.ArchiveDraft("a" * 64, "1" * 32, io.read)
        value = {"fixture": "x" * queue.MAX_BYTES}
        reference = draft.put("receipt", value)
        self.assertEqual(reference["kind"], "chunked-receipt")
        self.assertTrue(
            all(len(raw) <= queue.MAX_BYTES for raw in draft.objects.values())
        )
        io.stage(draft)
        self.assertEqual(io.read(reference), value)
        with self.assertRaises(ValueError):
            draft.put_bytes("receipt", b"x" * (queue.MAX_LOGICAL_BYTES + 1))

    def test_paused_relocation_preserves_archived_history_and_queue_revision(self):
        self.prepared()
        self.archive()
        original = self.queue_state()
        target = heartbeat.Store(self.home, str(self.root.parent / "paused-target"), "session")
        checkpoints = []
        with self.assertRaises(ValueError):
            with self.store.relocate_paused(target, "7" * 64, prepared=False, bound=False,
                                           prepare=checkpoints.append):
                self.fail("active queue moved")
        self.store.invalidate(self.generation)
        with self.store.relocate_paused(target, "7" * 64, prepared=False, bound=False,
                                       prepare=checkpoints.append):
            pass
        with target.directory() as fd:
            result, _ = target._milestone_read(fd)
            self.assertEqual(result["revision"], original["revision"])
            for key in ("tasks", "receipts", "dependencies", "carry", "lineage", "roster"):
                self.assertEqual(result[key], original[key])
            self.assertEqual(result["history"]["roots"], original["history"]["roots"])
            self.assertEqual(result["history"]["family"]["origin_root"], str(self.root))
        self.assertEqual(len(checkpoints), 1)
        with self.assertRaises(ValueError):
            self.store.start("absent", "absent")

    def test_relocated_milestone_keeps_verified_archive_and_replays_once(self):
        self.prepared()
        self.archive()
        key = "7" * 64
        self.apply_queue("seal", handoff_ref="milestone/" + key)
        self.store.invalidate(self.generation)
        snapshot = self.store.milestone_snapshot(key)
        target_root = str(self.root.parent / "relocated")
        target = heartbeat.Store(self.home, target_root, "session")
        calls = []
        self.store.resume_milestone(snapshot, "session", key, receiver_root=target_root,
                                    before_write=lambda: calls.append("claimed"))
        self.store.resume_milestone(snapshot, "session", key, receiver_root=target_root)
        self.assertEqual(calls, ["claimed"])
        with target.directory() as directory:
            restored, _ = target._milestone_read(directory)
        self.assertEqual(restored["revision"], snapshot["source_revision"] + 1)
        self.assertEqual(restored["history"]["roots"], self.queue_state()["history"]["roots"])
        self.assertEqual(restored["history"]["family"]["origin_root"], str(self.root))
        self.assertEqual(self.store.milestone_snapshot(key), snapshot)
        self.store.path.rename(self.store.path.with_name("retired-session"))
        with target.directory() as directory:
            self.assertEqual(target._milestone_read(directory)[0], restored)

    def test_archive_store_adoption_keeps_shared_roots_after_old_queue_removal(self):
        self.prepared()
        self.archive()
        self.apply_queue("seal", handoff_ref="evidence/handoff")
        source = self.queue_state()
        raw = (self.store.path / heartbeat.QUEUE).read_bytes()
        successor = heartbeat.Store(
            self.home,
            str(self.root),
            "successor",
            clock=self.clock.read,
            sleep=self.clock.sleep,
        )
        generation = successor.start("absent", "absent")["generation"]
        request = successor.path / (
            "implement-queue-request-" + uuid.uuid4().hex + ".json"
        )
        request.write_text(
            json.dumps(
                {
                    "request_id": uuid.uuid4().hex,
                    "operation": "adopt",
                    "payload": {
                        "source_session": "session",
                        "source_revision": source["revision"],
                        "source_sha256": hashlib.sha256(raw).hexdigest(),
                        "ownership_ref": "evidence/transfer",
                    },
                }
            )
        )
        request.chmod(0o600)
        successor.queue_apply(generation, 0, request)
        with successor.directory() as directory:
            adopted = successor.read(directory, heartbeat.QUEUE, limit=queue.MAX_BYTES)
        self.assertEqual(adopted["history"], source["history"])
        self.assertEqual(adopted["revision"], source["revision"] + 1)
        (self.store.path / heartbeat.QUEUE).unlink()
        successor._queue_history(adopted)
        self.assertNotEqual(successor.queue_status()["status"], "unavailable")

    def test_archive_store_lookup_reads_are_bounded_and_do_not_enumerate_segments(self):
        self.prepared()
        request, _ = self.archive()
        self.reconcile()
        self.archive()
        state = self.queue_state()
        io = heartbeat.ArchiveIO(self.store, state["history"]["family"]["id"])
        started = time.monotonic()
        with (
            patch.object(
                os, "listdir", side_effect=AssertionError("enumeration forbidden")
            ),
            patch.object(
                os, "scandir", side_effect=AssertionError("enumeration forbidden")
            ),
        ):
            found = io.lookup(
                state, "requests", json.loads(request.read_text())["request_id"]
            )
        self.assertEqual(found["value"]["result"]["status"], "archived")
        self.assertLessEqual(io.read_count, 67)
        self.assertLessEqual(io.read_bytes, 66 * 16384 + queue.MAX_LOGICAL_BYTES)
        self.assertLess(time.monotonic() - started, 5)

    def test_archive_store_old_heartbeat_open_replay_precedes_pending_token_check(self):
        self.start()
        self.generation = self.store.status()["generation"]
        for _ in range(3):
            self.clock.now = self.read()["next_due"]
            self.emit()
            token = self.read()["pending_token"]
            closed = self.completed_cycle(token)
            self.store.acknowledge(self.generation, token, closed)
        source = self.queue_state()
        opened = heartbeat.ready_queue._records(source, "open-cycle")[0]
        request = next(
            path
            for path in self.store.path.glob("implement-queue-request-*.json")
            if json.loads(path.read_text())["request_id"] == opened["request_id"]
        )
        self.reconcile()
        self.archive()
        state = self.queue_state()
        self.assertNotIn(
            opened["request_id"],
            {item["request_id"] for item in heartbeat.ready_queue.receipts(state)},
        )
        before = (self.store.path / heartbeat.QUEUE).read_bytes()
        replay = self.store.queue_apply(
            self.generation, opened["expected_revision"], request
        )
        self.assertTrue(replay["replayed"])
        self.assertFalse(replay["dispatch_allowed"])
        self.assertEqual((self.store.path / heartbeat.QUEUE).read_bytes(), before)
        self.store.acknowledge(self.generation, token, closed)

    def test_archive_store_predecessor_cas_and_new_checkpoint_tamper_refuse(self):
        self.prepared()
        old = (self.store.path / heartbeat.QUEUE).read_bytes()
        original = heartbeat.ArchiveIO.stage

        def changed(io, draft):
            original(io, draft)
            # Different physical encoding of the exact same valid queue.
            (self.store.path / heartbeat.QUEUE).write_text(
                json.dumps(self.queue_state(), indent=2)
            )

        with (
            patch.object(heartbeat.ArchiveIO, "stage", changed),
            self.assertRaisesRegex(ValueError, "predecessor changed"),
        ):
            self.archive()
        self.assertNotEqual((self.store.path / heartbeat.QUEUE).read_bytes(), old)
        self.assertEqual(self.queue_state()["version"], 1)
        self.archive()
        state = self.queue_state()
        io = heartbeat.ArchiveIO(self.store, state["history"]["family"]["id"])
        checkpoint = io.read(state["history"]["checkpoint"])
        for field, value in (
            ("receipt_last", True),
            ("predecessor_revision", "bad"),
            ("projected_state_sha256", "0" * 64),
        ):
            changed_checkpoint = {**checkpoint, field: value}
            with (
                self.subTest(field=field),
                patch.object(
                    io,
                    "read",
                    side_effect=lambda ref, changed_checkpoint=changed_checkpoint: (
                        changed_checkpoint
                        if ref == state["history"]["checkpoint"]
                        else heartbeat.ArchiveIO.read(io, ref)
                    ),
                ),
                self.assertRaises(ValueError),
            ):
                io.verify(state, publication=True)


class ArchiveIndexTests(unittest.TestCase):
    def test_insertion_rejects_child_outside_authenticated_parent_edge(self):
        draft = queue.ArchiveDraft(
            "a" * 64, "1" * 32, lambda ref: self.fail("unexpected read")
        )
        value = draft.put("receipt", {"test": 1})
        misplaced = draft.insert(None, "requests", [("f" * 32, value)])
        sibling = draft.insert(None, "requests", [("a" * 32, value)])
        root = draft.put(
            "index",
            {
                "type": "branch",
                "family": draft.family,
                "namespace": "requests",
                "prefix": "",
                "children": {"3": misplaced, "6": sibling},
            },
        )
        before = copy.deepcopy(draft.objects)
        with self.assertRaisesRegex(ValueError, "prefix does not advance"):
            draft.insert(root, "requests", [("1" * 32, value)])
        self.assertEqual(draft.objects, before)

    def test_insertion_rejects_nonadvancing_dag_before_deep_traversal(self):
        draft = queue.ArchiveDraft(
            "a" * 64, "1" * 32, lambda ref: self.fail("unexpected read")
        )
        value = draft.put("receipt", {"test": 1})
        root = draft.insert(None, "requests", [("0" * 32, value)])
        sibling = draft.insert(None, "requests", [("a" * 32, value)])
        for _ in range(80):
            root = draft.put(
                "index",
                {
                    "type": "branch",
                    "family": draft.family,
                    "namespace": "requests",
                    "prefix": "",
                    "children": {"3": root, "6": sibling},
                },
            )
        before = copy.deepcopy(draft.objects)
        with (
            patch.object(draft, "read", wraps=draft.read) as reads,
            self.assertRaisesRegex(ValueError, "prefix does not advance"),
        ):
            draft.insert(root, "requests", [("1" * 32, value)])
        self.assertLessEqual(reads.call_count, 2)
        self.assertEqual(draft.objects, before)

    def test_insertion_preserves_compressed_root_splits_and_maximum_task_keys(self):
        for namespace, keys in (
            ("requests", ["a" * 31 + f"{i:x}" for i in range(16)]),
            (
                "tasks",
                ["a" * 79 + symbol for symbol in "abcdefghijklmnopqrstuvwxyz012345"],
            ),
        ):
            with self.subTest(namespace=namespace):
                draft = queue.ArchiveDraft(
                    "a" * 64, "1" * 32, lambda ref: self.fail("unexpected read")
                )
                value = draft.put("task" if namespace == "tasks" else "receipt", {})
                root = draft.insert(None, namespace, [(key, value) for key in keys])
                original = root
                added = "b" * (80 if namespace == "tasks" else 32)
                root = draft.insert(root, namespace, [(added, value)])
                for key in [*keys, added]:
                    self.assertEqual(
                        queue.archive_lookup(
                            root, draft.family, namespace, key, draft.read
                        ),
                        value,
                    )
                self.assertIsNone(
                    queue.archive_lookup(
                        original, draft.family, namespace, added, draft.read
                    )
                )

    def test_archive_malformed_record_fields_are_boundary_refusals(self):
        for value in (None, [], {}, {"type": []}, {"type": "unknown"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                queue.archive_node(value, "a" * 64, "tasks")
        for value in (
            {
                "task_id": "task",
                "task": {
                    "segment_id": "1" * 32,
                    "kind": "task",
                    "sha256": "a" * 64,
                    "bytes": 1,
                },
                "attempt": {"id": "2" * 32},
            },
            {"task_id": "task", "task": {}, "attempt": None},
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                queue.validate_archive_record("attempts", "2" * 32, value)

    def test_archive_radix_cycle_cannot_report_absence(self):
        root = {"segment_id": "1" * 32, "kind": "index", "sha256": "a" * 64, "bytes": 1}
        other = {**root, "sha256": "b" * 64}
        node = {
            "type": "branch",
            "family": "a" * 64,
            "namespace": "requests",
            "prefix": "",
            "children": {"3": root, "4": other},
        }
        with self.assertRaisesRegex(ValueError, "prefix does not advance"):
            queue.archive_lookup(root, "a" * 64, "requests", "1" * 32, lambda ref: node)

    def test_radix_membership_is_bounded_and_insertions_preserve_old_roots(self):
        objects = {}
        reads = []

        def read(ref):
            reads.append(ref)
            return json.loads(objects[(ref["segment_id"], ref["kind"], ref["sha256"])])

        root = None
        for batch in range(3):
            draft = queue.ArchiveDraft("a" * 64, f"{batch + 1:032x}", read)
            entries = [
                (f"{index:032x}", draft.put("receipt", {"test": index}))
                for index in range(batch * 200, (batch + 1) * 200)
            ]
            old_root = root
            root = draft.insert(root, "requests", entries)
            objects.update(
                ((draft.segment_id, kind, digest), raw)
                for (kind, digest), raw in draft.objects.items()
            )
            if old_root:
                self.assertIsNone(
                    queue.archive_lookup(
                        old_root, "a" * 64, "requests", entries[-1][0], read
                    )
                )
            for key, expected in entries:
                reads.clear()
                self.assertEqual(
                    queue.archive_lookup(root, "a" * 64, "requests", key, read),
                    expected,
                )
                self.assertLessEqual(len(reads), 66)
        self.assertIsNone(
            queue.archive_lookup(root, "a" * 64, "requests", "f" * 32, read)
        )

    def test_radix_refuses_wrong_family_namespace_and_malformed_prefix(self):
        draft = queue.ArchiveDraft(
            "a" * 64, "1" * 32, lambda ref: self.fail("unexpected read")
        )
        root = draft.insert(
            None, "requests", [("2" * 32, draft.put("receipt", {"test": 1}))]
        )
        for family, namespace in (("b" * 64, "requests"), ("a" * 64, "attempts")):
            with (
                self.subTest(family=family, namespace=namespace),
                self.assertRaises(ValueError),
            ):
                queue.archive_lookup(root, family, namespace, "2" * 32, draft.read)
        node = draft.read(root)
        node["prefix"] = "f"
        with self.assertRaises(ValueError):
            queue.archive_node(node, "a" * 64, "requests")


if __name__ == "__main__":
    unittest.main()
