from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

import pytest

from nebius_cxcli.project_bundle_transaction import (
    ProjectBundleSafetyError,
    ProjectBundleTransaction,
)


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "tenant" / "project"
    project.mkdir(parents=True)
    return project


def test_transaction_materializes_one_complete_generation(tmp_path: Path) -> None:
    project = _project(tmp_path)
    config = project / "config.yaml"
    manifest = project / "generated" / "manifest.json"
    config.write_text("version: v2\ncompatibility:\n  fixture: 'old-config\\n'\n", encoding="utf-8")
    manifest.parent.mkdir()
    manifest.write_text("old-manifest\n", encoding="utf-8")

    ProjectBundleTransaction(project).commit(
        {
            config: "version: v2\ncompatibility:\n  fixture: 'new-config\\n'\n",
            manifest: "new-manifest\n",
        }
    )

    assert (
        config.read_text(encoding="utf-8")
        == "version: v2\ncompatibility:\n  fixture: 'new-config\\n'\n"
    )
    assert manifest.read_text(encoding="utf-8") == "new-manifest\n"
    journal = json.loads(
        (project / ".nebius-cxcli" / "project-bundle-transaction.json").read_text(encoding="utf-8")
    )
    assert journal["status"] == "complete"
    assert "new-config" not in json.dumps(journal)


def test_transaction_materializes_writes_and_deletions_as_one_generation(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    config = project / "config.yaml"
    retained = project / "generated" / "manifest.json"
    removed = project / "generated" / "stale.tf.json"
    config.write_text("version: v2\ncompatibility:\n  fixture: 'old-config\\n'\n", encoding="utf-8")
    retained.parent.mkdir()
    retained.write_text("old-manifest\n", encoding="utf-8")
    removed.write_text("removed-file-content\n", encoding="utf-8")

    ProjectBundleTransaction(project).commit(
        {
            config: "version: v2\ncompatibility:\n  fixture: 'new-config\\n'\n",
            retained: "new-manifest\n",
        },
        removals=(removed,),
    )

    assert (
        config.read_text(encoding="utf-8")
        == "version: v2\ncompatibility:\n  fixture: 'new-config\\n'\n"
    )
    assert retained.read_text(encoding="utf-8") == "new-manifest\n"
    assert not removed.exists()
    journal = json.loads(
        (project / ".nebius-cxcli" / "project-bundle-transaction.json").read_text(encoding="utf-8")
    )
    tombstone = next(item for item in journal["targets"] if item["action"] == "delete")
    assert tombstone["newSha256"] == "absent"
    assert "removed-file-content" not in json.dumps(journal)


def test_crash_after_commit_recovers_forward(tmp_path: Path) -> None:
    project = _project(tmp_path)
    first = project / "config.yaml"
    second = project / "generated" / "manifest.json"
    first.write_text("version: v2\ncompatibility:\n  fixture: 'old-a'\n", encoding="utf-8")
    second.parent.mkdir()
    second.write_text("version: v2\ncompatibility:\n  fixture: 'old-b'\n", encoding="utf-8")

    def failpoint(name: str) -> None:
        if name == "after-commit":
            raise OSError("simulated crash")

    with pytest.raises(OSError, match="simulated crash"):
        ProjectBundleTransaction(project, failpoint=failpoint).commit(
            {
                first: b"version: v2\ncompatibility:\n  fixture: 'new-a'\n",
                second: b"version: v2\ncompatibility:\n  fixture: 'new-b'\n",
            }
        )

    assert first.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'old-a'\n"
    assert second.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'old-b'\n"
    assert ProjectBundleTransaction(project).recover()
    assert first.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'new-a'\n"
    assert second.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'new-b'\n"


@pytest.mark.parametrize("status", ["committed", "complete"])
def test_expected_generation_recovery_preserves_a_foreign_generation(
    tmp_path: Path, status: str
) -> None:
    project = _project(tmp_path)
    config = project / "config.yaml"
    manifest = project / "generated" / "manifest.json"
    config.write_bytes(b"version: v2\ncompatibility:\n  fixture: 'old-config'\n")
    manifest.parent.mkdir()
    manifest.write_bytes(b"old-manifest")

    def failpoint(name: str) -> None:
        if status == "committed" and name == "after-commit":
            raise OSError("simulated crash")

    transaction = ProjectBundleTransaction(project, failpoint=failpoint)
    writes = {
        config: b"version: v2\ncompatibility:\n  fixture: 'new-config'\n",
        manifest: b"new-manifest",
    }
    generation = "sha256:" + "1" * 64
    if status == "committed":
        with pytest.raises(OSError, match="simulated crash"):
            transaction.commit(writes, generation_sha256=generation)
        assert config.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'old-config'\n"
        assert manifest.read_bytes() == b"old-manifest"
    else:
        transaction.commit(writes, generation_sha256=generation)
        assert {path: path.read_bytes() for path in writes} == writes

    journal_before = transaction.journal_path.read_bytes()
    assert json.loads(journal_before)["status"] == status
    targets_before = {path: path.read_bytes() for path in writes}
    recovery = ProjectBundleTransaction(project)
    other_generation = "sha256:" + "2" * 64

    if status == "committed":
        with pytest.raises(ProjectBundleSafetyError, match="differs from destroy approval"):
            recovery.recover_expected_generation(other_generation)
    else:
        assert recovery.recover_expected_generation(other_generation) is False

    assert transaction.journal_path.read_bytes() == journal_before
    assert {path: path.read_bytes() for path in writes} == targets_before


def test_current_generation_recovers_a_committed_generation(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    generation_sha256 = "sha256:" + "a" * 64

    def failpoint(name: str) -> None:
        if name == "after-commit":
            raise OSError("simulated crash")

    with pytest.raises(OSError, match="simulated crash"):
        ProjectBundleTransaction(project, failpoint=failpoint).commit(
            {target: b"version: v2\ncompatibility:\n  fixture: 'new'\n"},
            generation_sha256=generation_sha256,
        )

    transaction = ProjectBundleTransaction(project)
    assert transaction.current_generation_sha256() == generation_sha256
    assert target.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'new'\n"


def test_crash_after_commit_recovers_pending_deletion_forward(tmp_path: Path) -> None:
    project = _project(tmp_path)
    config = project / "config.yaml"
    removed = project / "generated" / "stale.yaml"
    config.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    removed.parent.mkdir()
    removed.write_text("stale", encoding="utf-8")

    def failpoint(name: str) -> None:
        if name == "after-commit":
            raise OSError("simulated crash")

    with pytest.raises(OSError, match="simulated crash"):
        ProjectBundleTransaction(project, failpoint=failpoint).commit(
            {config: b"version: v2\ncompatibility:\n  fixture: 'new'\n"},
            removals=(removed,),
        )

    assert config.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'old'\n"
    assert removed.read_bytes() == b"stale"
    assert ProjectBundleTransaction(project).recover()
    assert config.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'new'\n"
    assert not removed.exists()


def test_recovery_rejects_foreign_edit_to_deletion_target(tmp_path: Path) -> None:
    project = _project(tmp_path)
    config = project / "config.yaml"
    removed = project / "generated" / "stale.yaml"
    config.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    removed.parent.mkdir()
    removed.write_text("stale", encoding="utf-8")

    def failpoint(name: str) -> None:
        if name == "after-commit":
            raise OSError("simulated crash")

    with pytest.raises(OSError):
        ProjectBundleTransaction(project, failpoint=failpoint).commit(
            {config: b"version: v2\ncompatibility:\n  fixture: 'new'\n"},
            removals=(removed,),
        )
    removed.write_text(
        "version: v2\ncompatibility:\n  fixture: 'operator-edit'\n", encoding="utf-8"
    )

    with pytest.raises(ProjectBundleSafetyError, match="changed outside"):
        ProjectBundleTransaction(project).recover()
    assert config.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'old'\n"
    assert removed.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'operator-edit'\n"


def test_transaction_rejects_absent_deletion_target(tmp_path: Path) -> None:
    project = _project(tmp_path)

    with pytest.raises(ProjectBundleSafetyError, match="delete an absent target"):
        ProjectBundleTransaction(project).commit({}, removals=(project / "missing",))


def test_crash_before_commit_leaves_old_generation_authoritative(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")

    def failpoint(name: str) -> None:
        if name == "before-commit":
            raise OSError("simulated crash")

    with pytest.raises(OSError, match="simulated crash"):
        ProjectBundleTransaction(project, failpoint=failpoint).commit(
            {target: b"version: v2\ncompatibility:\n  fixture: 'new'\n"}
        )

    assert target.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'old'\n"
    assert not ProjectBundleTransaction(project).recover()


def test_recovery_rejects_foreign_edit_before_materializing_any_target(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    first = project / "a"
    second = project / "b"
    first.write_text("version: v2\ncompatibility:\n  fixture: 'old-a'\n", encoding="utf-8")
    second.write_text("version: v2\ncompatibility:\n  fixture: 'old-b'\n", encoding="utf-8")

    def failpoint(name: str) -> None:
        if name == "after-commit":
            raise OSError("simulated crash")

    with pytest.raises(OSError):
        ProjectBundleTransaction(project, failpoint=failpoint).commit(
            {
                first: b"version: v2\ncompatibility:\n  fixture: 'new-a'\n",
                second: b"version: v2\ncompatibility:\n  fixture: 'new-b'\n",
            }
        )
    second.write_text("version: v2\ncompatibility:\n  fixture: 'operator-edit'\n", encoding="utf-8")

    with pytest.raises(ProjectBundleSafetyError, match="changed outside"):
        ProjectBundleTransaction(project).recover()
    assert first.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'old-a'\n"
    assert second.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'operator-edit'\n"


def test_transaction_rejects_symlink_target(tmp_path: Path) -> None:
    project = _project(tmp_path)
    outside = tmp_path / "outside"
    outside.write_text("outside", encoding="utf-8")
    target = project / "config.yaml"
    target.symlink_to(outside)

    with pytest.raises(ProjectBundleSafetyError, match="regular file"):
        ProjectBundleTransaction(project).commit(
            {target: b"version: v2\ncompatibility:\n  fixture: 'replacement'\n"}
        )

    assert outside.read_text(encoding="utf-8") == "outside"


def test_transaction_accepts_an_alias_of_the_exact_project_root(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    alias = tmp_path / "project-alias"
    alias.symlink_to(project, target_is_directory=True)

    ProjectBundleTransaction(project).commit(
        {alias / "config.yaml": b"version: v2\ncompatibility:\n  fixture: 'replacement'\n"}
    )

    assert target.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'replacement'\n"


def test_transaction_still_rejects_a_symlink_below_the_project_root(tmp_path: Path) -> None:
    project = _project(tmp_path)
    outside = tmp_path / "outside-dir"
    outside.mkdir()
    generated = project / "generated"
    generated.symlink_to(outside, target_is_directory=True)

    with pytest.raises(ProjectBundleSafetyError, match="unsafe parent"):
        ProjectBundleTransaction(project).commit({generated / "manifest.yaml": b"unsafe"})

    assert not (outside / "manifest.yaml").exists()


def test_transaction_rejects_hardlinked_target(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    alias = project / "config-alias.yaml"
    target.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    os.link(target, alias)

    with pytest.raises(ProjectBundleSafetyError, match="uniquely owner-controlled"):
        ProjectBundleTransaction(project).commit(
            {target: b"version: v2\ncompatibility:\n  fixture: 'replacement'\n"}
        )

    assert target.read_text(encoding="utf-8") == "version: v2\ncompatibility:\n  fixture: 'old'\n"
    assert alias.read_text(encoding="utf-8") == "version: v2\ncompatibility:\n  fixture: 'old'\n"


def test_transaction_preserves_owner_read_only_target_mode(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    target.chmod(0o400)

    ProjectBundleTransaction(project).commit(
        {target: b"version: v2\ncompatibility:\n  fixture: 'new'\n"}
    )

    assert target.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'new'\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o400


def test_completed_generation_does_not_fence_later_operator_edit(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    transaction = ProjectBundleTransaction(project)

    transaction.commit(
        {target: b"version: v2\ncompatibility:\n  fixture: 'generated'\n"},
        generation_sha256="sha256:" + "a" * 64,
    )
    target.write_text("version: v2\ncompatibility:\n  fixture: 'operator-edit'\n", encoding="utf-8")

    assert transaction.recover()
    assert (
        target.read_text(encoding="utf-8")
        == "version: v2\ncompatibility:\n  fixture: 'operator-edit'\n"
    )
    assert transaction.current_generation_sha256() is None


def test_completed_generation_allows_a_consecutive_generation(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    transaction = ProjectBundleTransaction(project)

    generation_a = "sha256:" + "a" * 64
    generation_b = "sha256:" + "b" * 64
    transaction.commit(
        {target: b"version: v2\ncompatibility:\n  fixture: 'generation-a'\n"},
        generation_sha256=generation_a,
    )
    journal = json.loads(transaction.journal_path.read_text(encoding="utf-8"))
    staged = transaction.generations_dir / journal["generationId"] / "config.yaml"
    # A completed generation keeps no staged copy; recovery must not need one.
    assert not staged.exists()
    assert transaction.recover()
    assert transaction.current_generation_sha256() == generation_a
    transaction.commit(
        {target: b"version: v2\ncompatibility:\n  fixture: 'generation-b'\n"},
        generation_sha256=generation_b,
    )

    assert target.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'generation-b'\n"
    assert transaction.current_generation_sha256() == generation_b


def test_current_generation_without_a_journal_is_absent(tmp_path: Path) -> None:
    assert ProjectBundleTransaction(_project(tmp_path)).current_generation_sha256() is None


def test_snapshot_preimages_returns_matching_bytes_digests_and_absence(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    existing = project / "config.yaml"
    absent = project / "generated" / "manifest.json"
    existing.write_bytes(b"canonical-config\n")

    preimages = ProjectBundleTransaction(project).snapshot_preimages((absent, existing))

    assert list(preimages) == [existing, absent]
    assert preimages[existing].path == existing
    assert preimages[existing].content == b"canonical-config\n"
    assert preimages[existing].sha256 == (
        "sha256:" + hashlib.sha256(b"canonical-config\n").hexdigest()
    )
    assert preimages[absent].path == absent
    assert preimages[absent].content is None
    assert preimages[absent].sha256 == "absent"


def test_snapshot_preimages_recovers_committed_generation_first(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_bytes(b"version: v2\ncompatibility:\n  fixture: 'old'\n")

    def failpoint(name: str) -> None:
        if name == "after-commit":
            raise OSError("simulated crash")

    with pytest.raises(OSError, match="simulated crash"):
        ProjectBundleTransaction(project, failpoint=failpoint).commit(
            {target: b"version: v2\ncompatibility:\n  fixture: 'new'\n"}
        )

    preimage = ProjectBundleTransaction(project).snapshot_preimages((target,))[target]

    assert preimage.content == b"version: v2\ncompatibility:\n  fixture: 'new'\n"
    assert target.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'new'\n"


def test_snapshot_preimages_rejects_duplicate_target(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"

    with pytest.raises(ProjectBundleSafetyError, match="repeats target"):
        ProjectBundleTransaction(project).snapshot_preimages((target, target))


def test_expected_preimages_reject_concurrent_edit_without_partial_update(
    tmp_path: Path,
) -> None:
    project = _project(tmp_path)
    first = project / "config.yaml"
    second = project / "generated" / "manifest.json"
    first.write_bytes(b"version: v2\ncompatibility:\n  fixture: 'old-config'\n")
    second.parent.mkdir()
    second.write_bytes(b"old-manifest")
    transaction = ProjectBundleTransaction(project)
    preimages = transaction.snapshot_preimages((first, second))
    second.write_bytes(b"version: v2\ncompatibility:\n  fixture: 'operator-edit'\n")

    with pytest.raises(ProjectBundleSafetyError, match="changed after generation admission"):
        transaction.commit(
            {
                first: b"version: v2\ncompatibility:\n  fixture: 'new-config'\n",
                second: b"new-manifest",
            },
            expected_preimages={path: preimage.sha256 for path, preimage in preimages.items()},
        )

    assert first.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'old-config'\n"
    assert second.read_bytes() == b"version: v2\ncompatibility:\n  fixture: 'operator-edit'\n"


@pytest.mark.parametrize(
    ("invalid_case", "expected_error"),
    [
        ("generation-id", "generation identity"),
        ("generation-digest", "logical generation digest"),
        ("empty-targets", "has no targets"),
        ("duplicate-target", "repeats a target"),
        ("invalid-action", "target action is invalid"),
        ("invalid-old-digest", "preimage digest is invalid"),
        ("invalid-new-digest", "postimage digest is invalid"),
    ],
)
def test_current_generation_rejects_invalid_historical_metadata(
    tmp_path: Path,
    invalid_case: str,
    expected_error: str,
) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    transaction = ProjectBundleTransaction(project)
    transaction.commit({target: b"version: v2\ncompatibility:\n  fixture: 'new'\n"})
    journal = json.loads(transaction.journal_path.read_text(encoding="utf-8"))
    if invalid_case == "generation-id":
        journal["generationId"] = "../invalid"
    elif invalid_case == "generation-digest":
        journal["generationSha256"] = "invalid"
    elif invalid_case == "empty-targets":
        journal["targets"] = []
    elif invalid_case == "duplicate-target":
        journal["targets"].append(dict(journal["targets"][0]))
    elif invalid_case == "invalid-action":
        journal["targets"][0]["action"] = "invalid"
    elif invalid_case == "invalid-old-digest":
        journal["targets"][0]["oldSha256"] = "sha256:not-a-digest"
    else:
        journal["targets"][0]["newSha256"] = "sha256:not-a-digest"
    transaction.journal_path.write_text(json.dumps(journal), encoding="utf-8")
    transaction.journal_path.chmod(0o600)

    with pytest.raises(ProjectBundleSafetyError, match=expected_error):
        transaction.current_generation_sha256()


@pytest.mark.parametrize(
    ("field", "invalid_value", "expected_error"),
    [
        ("generationId", "..", "generation identity"),
        ("generationSha256", "sha256:not-a-digest", "logical generation digest"),
    ],
)
def test_current_generation_rejects_noncanonical_generation_metadata(
    tmp_path: Path,
    field: str,
    invalid_value: str,
    expected_error: str,
) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_text("version: v2\ncompatibility:\n  fixture: 'old'\n", encoding="utf-8")
    transaction = ProjectBundleTransaction(project)
    transaction.commit({target: b"version: v2\ncompatibility:\n  fixture: 'new'\n"})
    journal = json.loads(transaction.journal_path.read_text(encoding="utf-8"))
    journal[field] = invalid_value
    transaction.journal_path.write_text(json.dumps(journal), encoding="utf-8")
    transaction.journal_path.chmod(0o600)

    with pytest.raises(ProjectBundleSafetyError, match=expected_error):
        transaction.current_generation_sha256()


def test_commits_do_not_accumulate_staged_generations(tmp_path: Path) -> None:
    project = _project(tmp_path)
    target = project / "config.yaml"
    target.write_text("version: v2\n", encoding="utf-8")
    transaction = ProjectBundleTransaction(project)
    for index in range(3):
        transaction.commit(
            {target: f"version: v2\ncompatibility:\n  fixture: 'g{index}'\n".encode()}
        )
    assert list(transaction.generations_dir.iterdir()) == []
    assert "g2" in target.read_text(encoding="utf-8")
