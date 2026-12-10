"""Coherent synthetic custodian inputs, real signed bytes, TLS Git and storage.

Fixture setup establishes explicit synthetic originals before the product call.
It does not create reservation state, invoke a verifier, issue an approval result,
or qualify live custodian provisioning, a hosted repository or cloud durability.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import threading
import uuid
from contextlib import ExitStack, contextmanager
from dataclasses import fields, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.fixtures.installation_target import CONTROL_PATH, protected, target_peer
from tests.fixtures.installation_witness import WitnessPeer
from tests.fixtures.reviewed_installation_originals import (
    ReviewedOriginals,
    observed_children,
    resign_revision,
)
from tests.integration.backend.test_credential_connections import observe_owned
from tests.integration.test_installation_intent import Fixture as NativeGit
from tests.unit.test_configuration_review_evidence import FINAL, ROOT, SUB, B, H, M, P, R, git_blob

from ai_support.contracts import canonical_json


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def original_input_pins(original, selection, review, verifier):
    """Custodian's byte inventory, without calling the product verification owner."""
    result = {}
    for prefix, source in (("original", original), ("selection", selection), ("review", review)):
        for field in fields(source):
            value = getattr(source, field.name)
            name = prefix + "." + field.name
            if field.name == "reader_credential" or isinstance(value, Path):
                continue
            if isinstance(value, bytes):
                result[name] = digest(value)
            elif isinstance(value, str) or value is None:
                result[name] = digest(canonical_json(value))
            elif field.name == "historical_manifest_inputs":
                for identity, history in value:
                    for member in fields(history):
                        result[name + "." + identity + "." + member.name] = digest(
                            getattr(history, member.name)
                        )
            else:
                for key, content in value:
                    result[name + "." + key] = digest(
                        content if isinstance(content, bytes) else canonical_json(content)
                    )
    result["verifier.cosign"] = verifier.cosign_sha256
    return [list(row) for row in sorted(result.items())]


def _map_git_ids(value, mapping):
    if isinstance(value, str):
        for before, after in mapping.items():
            value = value.replace(before, after)
        return value
    if isinstance(value, dict):
        return {
            _map_git_ids(key, mapping): _map_git_ids(item, mapping) for key, item in value.items()
        }
    if isinstance(value, list):
        return [_map_git_ids(item, mapping) for item in value]
    return value


class IssuerGit(NativeGit):
    """Actual source history; inventory location is independently pinned by setup."""

    def __init__(self, root, witness_peer, *, inventory_ref):
        self.inventory_ref = inventory_ref
        self.server = self.thread = None
        try:
            super().__init__(root, witness_peer)
        except BaseException:
            self.close()
            raise

    def close(self):
        if getattr(self, "hold_after_push", None):
            self.hold_after_push.set()
        if self.server is not None:
            if self.thread is not None and self.thread.is_alive():
                self.server.shutdown()
            self.server.server_close()
            assert self.server.fileno() == -1
        if self.thread is not None and self.thread.ident is not None:
            self.thread.join(timeout=3)
            assert not self.thread.is_alive()
            observe_owned("installation-git-absent", thread=self.thread.ident)

    def head(self):
        return (
            self.command("--git-dir=" + str(self.repo), "rev-parse", self.inventory_ref)
            .strip()
            .decode()
        )

    def reviewed_source(self, files, directory, *, advance_inventory=True, target_at_prior=False):
        """Build R -> (B,H) -> M; real merge-base(B,H)=R, with H/M source parity."""
        args = ("--git-dir=" + str(self.repo),)
        parts = directory.split("/")
        assert len(parts) == 2 and all(parts)
        rows = []
        for name, raw in sorted(files):
            assert "/" not in name
            blob = self.command(*args, "hash-object", "-w", "--stdin", data=raw).strip().decode()
            rows.append(f"100644 blob {blob}\t{name}\n".encode())
        leaf = self.command(*args, "mktree", data=b"".join(rows)).strip().decode()
        subtree = (
            self.command(*args, "mktree", data=f"040000 tree {leaf}\t{parts[1]}\n".encode())
            .strip()
            .decode()
        )
        tree = (
            self.command(*args, "mktree", data=f"040000 tree {subtree}\t{parts[0]}\n".encode())
            .strip()
            .decode()
        )
        root_commit = self.original
        inventory_before = self.head() if not advance_inventory else None
        if not advance_inventory:
            assert self.inventory_ref != "refs/heads/main"
        empty = self.command(*args, "rev-parse", root_commit + "^{tree}").strip().decode()

        def commit(selected_tree, parents, message):
            parent_args = [item for parent in parents for item in ("-p", parent)]
            return (
                self.command(*args, "commit-tree", selected_tree, *parent_args, data=message)
                .strip()
                .decode()
            )

        base = (
            root_commit
            if target_at_prior
            else commit(empty, [root_commit], b"synthetic target branch before review\n")
        )
        head = commit(tree, [root_commit], b"synthetic reviewed configuration\n")
        merged = commit(tree, [base, head], b"synthetic reviewed merge\n")
        self.command(*args, "update-ref", "refs/heads/main", merged, root_commit)
        if advance_inventory and self.inventory_ref != "refs/heads/main":
            self.command(*args, "update-ref", self.inventory_ref, merged)
        if not advance_inventory:
            assert self.head() == inventory_before
        assert self.command(*args, "merge-base", base, head).strip().decode() == root_commit
        assert self.command(*args, "rev-parse", merged + "^1").strip().decode() == base
        assert self.command(*args, "rev-parse", merged + "^2").strip().decode() == head
        for name, raw in files:
            for source in (head, merged):
                assert self.command(*args, "show", source + ":" + directory + "/" + name) == raw
        self.original = merged
        return {R: root_commit, B: base, H: head, M: merged, ROOT: tree, SUB: subtree, FINAL: leaf}


class IssuerReview(ReviewedOriginals):
    def bind_actual_source(self, git):
        """Protocol snapshots describe independently inspected actual Git objects."""
        self.source_template = copy.deepcopy(self.data)
        mapping = git.reviewed_source(self.files, self.arguments["application_directory"])
        self.data = _map_git_ids(self.data, mapping)
        self.original = resign_revision(self.original, commit_sha=mapping[M])
        self.source_ids = mapping
        return mapping[M]

    def successor_source(self, git, *, generation, prior_commit_sha):
        """Declare a fresh source review while preserving installation inputs.

        The installation inventory ref and signed originals remain retained.
        Use an already-open original owner across this source transition; never
        restore old provider snapshots to imitate reopening original custody.
        """
        assert type(generation) is int and generation > 1
        assert git.original == prior_commit_sha
        payload = json.loads(self.original.raw_payload)
        payload["spec"]["retention"]["case_days"] += generation - 1
        raw_payload = canonical_json(payload)
        assert raw_payload != self.original.raw_payload
        return self.staged_source(
            git,
            raw_payload=raw_payload,
            generation=generation,
            prior_commit_sha=prior_commit_sha,
            review_id="desired-successor-review-" + str(generation),
            request_id=str(generation + 2),
        )

    def staged_source(
        self,
        git,
        *,
        raw_payload,
        generation,
        prior_commit_sha,
        review_id,
        request_id,
        project_scope=None,
        target_at_prior=False,
    ):
        """Stage independently signed exact bytes; never import or approve them."""
        assert type(raw_payload) is bytes and raw_payload
        assert type(generation) is int and generation > 0
        source_parent = git.original
        assert (
            git.command("--git-dir=" + str(git.repo), "merge-base", prior_commit_sha, source_parent)
            .strip()
            .decode()
            == prior_commit_sha
        )
        files = tuple(
            (name, raw_payload if name == "application.yaml" else raw) for name, raw in self.files
        )
        mapping = git.reviewed_source(
            files,
            self.arguments["application_directory"],
            advance_inventory=False,
            target_at_prior=target_at_prior,
        )
        assert mapping[R] == source_parent
        assert (
            git.command("--git-dir=" + str(git.repo), "merge-base", prior_commit_sha, mapping[M])
            .strip()
            .decode()
            == prior_commit_sha
        )
        template = copy.deepcopy(self.source_template)
        rows = []
        for name, raw in files:
            blob = git_blob(raw)
            rows.append({"path": name, "mode": "100644", "type": "blob", "sha": blob})
            template[P + "/git/blobs/" + blob] = raw
        template[P + "/git/trees/" + FINAL]["tree"] = rows
        data = _map_git_ids(template, mapping)
        previous_path, current_path = P + "/pulls/3", P + "/pulls/" + request_id
        data = {key.replace(previous_path, current_path): value for key, value in data.items()}
        data[current_path]["number"] = int(request_id)
        data[P + "/compare/" + prior_commit_sha + "..." + mapping[M]] = {
            "base_commit": {"sha": prior_commit_sha},
            "merge_base_commit": {"sha": prior_commit_sha},
            "status": "ahead",
        }
        # Immutable historical objects/routes survive; only current anchors
        # advance. No old provider snapshot is restored for original reopening.
        self.data = {**self.data, **data}
        original = resign_revision(
            replace(self.original, raw_payload=raw_payload),
            configuration_digest=digest(raw_payload),
            generation=generation,
            commit_sha=mapping[M],
            review_evidence_id=review_id,
        )
        review = replace(
            self.review_inputs(),
            review_evidence_id=review_id,
            review_request_id=request_id,
            prior_desired_commit_sha=prior_commit_sha,
        )
        if project_scope is not None:
            assert set(project_scope) == {"kind", "tenant_id", "application_project_id"}
            assert project_scope["kind"] == "project"
            policy = json.loads(review.raw_policy)
            policy["review_scope"] = dict(project_scope)
            review = replace(
                review,
                raw_policy=canonical_json(policy),
                raw_expected_review_scope=canonical_json(project_scope),
            )
        return original, review


class IssuerFixture:
    """An explicit original custodian plus independent postcondition observers."""

    def __init__(self, directory, git, review, target, witness_peer, verifier):
        self.directory, self.git, self.review = directory, git, review
        self.target, self.witness_peer, self.verifier = target, witness_peer, verifier
        self.source_commit = review.bind_actual_source(git)
        self.original, self.selection = review.original, review.signed.selection
        self.review_inputs = review.review_inputs()
        profile = json.loads(self.original.raw_payload)
        plan = json.loads(self.original.raw_plan)
        release = next(
            row
            for row in plan["releases"]
            if row["release_instance_id"] == self.selection.release_instance_id
        )
        control = profile["spec"]["namespace_bindings"]["control"]
        target.expected["control_namespace"]["name"] = control
        control_object = target.objects.pop(CONTROL_PATH)
        control_object["metadata"]["name"] = control
        target.objects["/api/v1/namespaces/" + control] = control_object
        target.runtime = replace(target.runtime, namespace=control)
        target.expected.update(
            deployment_id=self.original.expected_deployment_id,
            environment_id=self.original.expected_environment_id,
        )
        target.write_expectations()
        self.intent = {
            "installation_id": str(uuid.uuid4()),
            "operation_id": str(uuid.uuid4()),
            "created_at": "2026-12-06T00:00:00Z",
            "cluster_uid": target.expected["cluster_namespace"]["uid"],
            "deployment_id": self.original.expected_deployment_id,
            "environment_id": self.original.expected_environment_id,
            "release_namespace": release["namespace"],
            "release_name": release["release_name"],
            "control_namespace": control,
            "source_revision": self.source_commit,
            "release_sha256": digest(self.original.raw_manifest),
            "configuration_sha256": digest(self.original.raw_payload),
            "owner": release["delivery_owner"],
            "recovery_references": ["synthetic-custodian-original-record"],
        }
        self.key = digest(
            canonical_json(
                [
                    self.intent[field]
                    for field in ("cluster_uid", "release_namespace", "release_name")
                ]
            )
        )
        self.authority = {
            "format": "aep.installation-original-authority.v1",
            "intent": self.intent,
            "repository": {
                "url": git.url,
                "ref": git.inventory_ref,
                "prefix": "installation-intents",
            },
            "expected_head": self.source_commit,
            "witness": dict(witness_peer.location),
            "target": {
                field: copy.deepcopy(target.expected[field])
                for field in ("api_origin", "ca_sha256", "cluster_namespace", "control_namespace")
            },
            "input_sha256": original_input_pins(
                self.original, self.selection, self.review_inputs, verifier
            ),
            "git_ca_sha256": digest(git.ca.read_bytes()),
        }
        self.transport = {
            "git_executable": git.git,
            "git_exec_path": git.exec_path,
            "ca_file": str(git.ca),
            "credential_file": str(git.credential_file),
        }
        self.workspaces = []

    def provision(self, name="host-one", *, authority=None):
        root = self.directory / name
        root.mkdir(mode=0o700)
        protected(
            root / "original-authority.json",
            canonical_json(self.authority if authority is None else authority),
        )
        protected(root / "transport.json", canonical_json(self.transport))
        assert sorted(path.name for path in root.iterdir()) == [
            "original-authority.json",
            "transport.json",
        ]
        return root

    def arguments(self, environment_root, **changes):
        workspace = self.directory / ("operation-" + str(len(self.workspaces)))
        workspace.mkdir(mode=0o700)
        self.workspaces.append(workspace)
        arguments = {
            "environment_root": environment_root,
            "private_directory": workspace,
            "runtime": self.target.runtime,
            "witness": self.witness_peer.owner(),
            "original_inputs": self.original,
            "selection": self.selection,
            "review_inputs": self.review_inputs,
            "verifier": self.verifier,
            "cancel_event": threading.Event(),
        }
        if "witness" in changes:
            assert arguments["witness"].close()
        return {**arguments, **changes}

    def local(self, root):
        return json.loads((root / (self.key + ".json")).read_bytes())

    def unchanged_source(self):
        assert (
            self.git.command("--git-dir=" + str(self.git.repo), "rev-parse", "refs/heads/main")
            .strip()
            .decode()
            == self.source_commit
        )

    def no_external_mutation(self):
        self.unchanged_source()
        assert self.git.head() == self.source_commit and self.git.pushes == 0
        assert not any(request.method == "PUT" for request, _status in self.witness_peer.events)
        assert not self.witness_peer.versions(self.key)

    def observed(self, root, result):
        self.unchanged_source()
        assert result.outcome == "observed"
        assert result.operation_id == self.intent["operation_id"]
        assert result.candidate_commit == self.git.head() != self.source_commit
        assert self.git.pushes == 1 and self.git.auth_failures == 0
        inventory = self.authority["repository"]["prefix"] + "/" + self.key + ".json"
        args = ("--git-dir=" + str(self.git.repo),)
        assert self.git.command(
            *args, "show", result.candidate_commit + ":" + inventory
        ) == canonical_json(self.intent)
        assert (
            self.git.command(
                *args, "diff-tree", "--no-commit-id", "--name-status", "-r", result.candidate_commit
            )
            == ("A\t" + inventory + "\n").encode()
        )
        assert (
            self.git.command(*args, "rev-parse", result.candidate_commit + "^1").strip().decode()
            == self.source_commit
        )
        state = self.local(root)
        assert state["format"] == "aep.installation-reservation.v3"
        assert state["intent"] == self.intent and state["phase"] == "observed"
        assert state["candidate_commit"] == result.candidate_commit
        assert state["custody_directory"] == str(root)
        assert state["repository"] == self.authority["repository"]
        assert state["transport"] == {
            **self.transport,
            "ca_sha256": self.authority["git_ca_sha256"],
        }
        assert state["witness"] == self.authority["witness"]
        versions = self.witness_peer.versions(self.key)
        assert len(versions) == 3 and {row[1]["phase"] for row in versions} == {
            "prepared",
            "dispatched",
            "observed",
        }
        for _version, document, _etag, raw in versions:
            assert raw == canonical_json(document)
            assert document == {
                "format": "aep.installation-reservation-witness.v1",
                "intent": self.intent,
                "repository": self.authority["repository"],
                "expected_head": self.source_commit,
                "candidate_commit": result.candidate_commit,
                "witness": self.authority["witness"],
                "phase": document["phase"],
            }
        return versions


@contextmanager
def issuer_fixture(tmp_path, objects, monkeypatch, record_property, verifier):
    directory = None
    try:
        with TemporaryDirectory(prefix="installation-issuer-", dir=tmp_path) as temporary:
            directory = Path(temporary).resolve()
            directory.chmod(0o700)
            observe_owned("issuer-directory-created", directory=str(directory))
            with observed_children(monkeypatch), ExitStack() as owners:
                for name in ("storage", "git", "review", "target"):
                    (directory / name).mkdir(mode=0o700)
                witness_peer = owners.enter_context(WitnessPeer(objects, directory / "storage"))
                git = IssuerGit(
                    directory / "git", witness_peer, inventory_ref="refs/heads/installations"
                )
                owners.callback(git.close)
                review = IssuerReview(directory / "review")
                owners.callback(review.close)
                target = owners.enter_context(target_peer(directory / "target", record_property))
                trial = IssuerFixture(directory, git, review, target, witness_peer, verifier)
                record_property(
                    "issuer_resources_created",
                    json.dumps(
                        {
                            "process_id": os.getpid(),
                            "directory": str(directory),
                            "ports": [
                                git.server.server_port,
                                review.server.server_port,
                                witness_peer.server.server_port,
                            ],
                            "threads": [
                                git.thread.ident,
                                review.thread.ident,
                                witness_peer.thread.ident,
                            ],
                        },
                        sort_keys=True,
                    ),
                )
                try:
                    yield trial
                finally:
                    review.release.set()
                    if git.hold_after_push:
                        git.hold_after_push.set()
            assert not list(directory.rglob(".installation-git-*")), "Git owner workspace remains"
            record_property(
                "issuer_resources_closed",
                json.dumps(
                    {
                        "process_id": os.getpid(),
                        "directory": str(directory),
                        "threads_alive": [
                            git.thread.is_alive(),
                            review.thread.is_alive(),
                            witness_peer.thread.is_alive(),
                        ],
                        "listener_filenos": [
                            git.server.fileno(),
                            review.server.fileno(),
                            witness_peer.server.fileno(),
                        ],
                    },
                    sort_keys=True,
                ),
            )
    finally:
        if directory is not None:
            assert not directory.exists(), "Issuer credential directory remains"
            record_property("issuer_directory_absent", str(directory))
            observe_owned("issuer-directory-absent", directory=str(directory))
