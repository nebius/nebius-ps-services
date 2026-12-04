"""Lead installer preflights and isolated selection controls.

Combined-path fixtures replace synchronization and hook activation with traces.
Only disposable fixture directories and manifests can be written or removed.
See test_lead_workflow_install.py for complete installed-bundle coverage.
"""

from __future__ import annotations

from pathlib import Path
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest


SKILLS = Path(__file__).resolve().parents[2]
INSTALLER = SKILLS / "install-skills.sh"
SOURCE = INSTALLER.read_text(encoding="utf-8")
PREFLIGHT = SOURCE.split("<<'PY_LOCAL_WORKFLOW'\n", 1)[1].split(
    "\nPY_LOCAL_WORKFLOW\n", 1
)[0]
REPAIR_SOURCE = SOURCE.split("<<'PY_REPAIR'\n", 1)[1].split("\nPY_REPAIR\n", 1)[0]
REGISTRATION = (
    SOURCE.split("register_hooks_manifests() {", 1)[1]
    .split("<<'PY'\n", 1)[1]
    .split("\nPY\n", 1)[0]
)
REQUIRED = (
    "implement/references/implementation-loop.md",
    "global-context-management/references/agent-hosts.md",
    "global-context-management/references/host-memory.md",
    "global-context-management/scripts/host_memory.py",
    "global-context-management/scripts/host_load.py",
)
SDLC_REQUIRED = (
    "implement/references/lead-workflow.md",
    "implement/references/objective-contract.md",
)
LEAD_CLOSURE = (
    "implement",
    "global-context-management",
    "maintain-project-specs",
    "align",
    "code-review",
    "apply-security",
    "linter",
)
PHASE_ENTRIES = (
    "sdlc-start",
    "sdlc-implement-plan",
    "sdlc-gather-context",
    "sdlc-create-requirements",
    "sdlc-create-design",
    "sdlc-create-plan",
    "sdlc-tdd",
    "sdlc-validate-codes",
    "sdlc-unit-tests",
    "sdlc-evaluate",
    "sdlc-update-documents",
)
# The retained verifier has its own explicit catalog contract. Its test below
# does not make those packages prerequisites of lead-driven installation.
VERIFIER_CLOSURE = (
    LEAD_CLOSURE
    + PHASE_ENTRIES
    + (
        "implement-test",
        "worktree",
        "sdlc-workflow-test",
    )
)
INSTRUCTION_DEPENDENCIES = set(LEAD_CLOSURE) - {"implement"}


def shell_function(name: str, next_name: str) -> str:
    return name + SOURCE.split(name, 1)[1].split(next_name, 1)[0]


DESTINATION_PREFLIGHT = "\n".join(
    (
        shell_function("skill_selected() {", "select_skill_dirs() {"),
        shell_function("preflight_local_workflow_destinations() {", "show_usage() {"),
        shell_function("read_target_owner() {", "source_owns_skill() {"),
        shell_function("source_owns_skill() {", "read_skill_declared_name() {"),
    )
)


class LocalWorkflowInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="local-install-source-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def write(self, relative: str, content: str = "# fixture\n") -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def check(
        self,
        source: Path | None = None,
        selected: tuple[str, ...] = (),
        *,
        bootstrap: str = "",
    ) -> subprocess.CompletedProcess[str]:
        # Execute only the side-effect-free source preflight, not the installer.
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                bootstrap + PREFLIGHT,
                str(source or self.root),
                *selected,
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def complete(self) -> None:
        for name in (*REQUIRED, *SDLC_REQUIRED):
            self.write(name)
        for name in LEAD_CLOSURE:
            self.write(f"{name}/SKILL.md")

    def check_destination(
        self, selected: tuple[str, ...] = ()
    ) -> subprocess.CompletedProcess[str]:
        script = (
            "set -euo pipefail\n"
            'log_error() { printf "%s\\n" "$1" >&2; }\n'
            'log_note() { printf "%s\\n" "$1" >&2; }\n'
            'SOURCE_ID="local:$1"\n'
            'SCRIPT_DIR="$1"\n'
            'SELECTED_SKILLS=("${@:3}")\n'
            + DESTINATION_PREFLIGHT
            + '\npreflight_local_workflow_destinations "$1" "$2"\n'
        )
        return subprocess.run(
            [
                "bash",
                "-c",
                script,
                "closure-test",
                str(self.root),
                str(self.root / "dest"),
                *selected,
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def combined_trace(
        self, selected: tuple[str, ...]
    ) -> subprocess.CompletedProcess[str]:
        # Real combined control flow with all skill/hook payload effects replaced.
        definitions = SOURCE.split("log_success() {", 1)[1].split(
            "\ninit_output_style\n", 1
        )[0]
        combined = SOURCE.split(
            'require_command "python3" "for installation preflight"\n', 1
        )[1]
        script = (
            'set -euo pipefail\nS_RESET="" S_GREEN="" S_DIM="" S_RED="" '
            'S_BOLD="" S_YELLOW=""\n'
            + "log_success() {"
            + definitions
            + '\nSRC_DIR="$1/source" DEST_DIR="$1/dest" AGENT_HOME_DIR="$1/agent"\n'
            + 'SCRIPT_DIR="$SRC_DIR" SOURCE_ID="local:$SRC_DIR"\n'
            + "AGENT=codex REPLACE_HOOKS_JSON=0\nRSYNC_COMPARE_FLAGS=()\n"
            + 'shift\nSELECTED_SKILLS=("$@")\n'
            + "preflight_agent_install() { :; }\n"
            + 'hash_string() { printf "fixture-catalog"; }\n'
            + 'configure_hook_support() { HOOK_SUPPORT_ROOT="$SRC_DIR/support"; }\n'
            + "validate_hook_dest_collisions() { :; }\n"
            + "reject_inline_agent_nebius_auth_config_hook() { :; }\n"
            + "preflight_register_hooks_manifests() { :; }\n"
            + 'rsync() { printf "SYNC %s\\n" "${@: -2:1}" >&2; }\n'
            + 'sync_hook_support() { [[ -z "${HOOK_SUPPORT_ROOT:-}" ]] '
            + '|| printf "SUPPORT %s\\n" "$HOOK_SUPPORT_ROOT" >&2; return 0; }\n'
            + 'install_all_hooks() { sync_hook_support "$2"; '
            + 'discover_hook_source_dirs "$1" | while IFS= read -r hook; do '
            + 'printf "HOOK %s\\n" "$hook" >&2; done; }\n'
            + "print_extra_destination_skills() { :; }\n"
            + "print_combined_hook_status() { :; }\n"
            + "HOOK_STATUS_REVIEW_NEEDED=0\n"
            + 'TMP_MANIFEST="" TMP_SOURCE_SKILLS=""\n'
            + 'trap \'rm -f "${TMP_MANIFEST:-}" "${TMP_SOURCE_SKILLS:-}"\' EXIT\n'
            + combined
        )
        return subprocess.run(
            ["bash", "-c", script, "selection-test", str(self.root), *selected],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def catalog_fixture(self) -> Path:
        for name in ("chosen", "other", "global-context-management"):
            self.write(f"source/{name}/SKILL.md")
        for name in ("other", "stale", "unrecorded-stale"):
            self.write(f"dest/{name}/SKILL.md", f"# preserved {name}\n")
            self.write(
                f"dest/{name}/.install-source-id", f"local:{self.root / 'source'}\n"
            )
        return self.write(
            "dest/.install-skills-state/fixture-catalog.skills", "other\nstale\n"
        )

    def test_lead_catalog_requires_no_runner_or_phase_packages(self) -> None:
        self.complete()
        for name in SDLC_REQUIRED:
            (self.root / name).unlink()
        self.assertFalse((self.root / "worktree").exists())
        self.assertFalse((self.root / "sdlc-start").exists())
        before = {
            path.relative_to(self.root): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        after = {
            path.relative_to(self.root): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }
        self.assertEqual(before, after)

    def test_lead_helper_python_version_is_checked(self) -> None:
        self.complete()
        result = self.check(
            bootstrap="import sys\nsys.version_info=(3, 10, 0)\nsys.modules['sqlite3']=None\n"
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Python 3.11 or newer", result.stderr)
        self.assertIn("python3 on PATH", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_lead_installation_does_not_import_sqlite_or_create_state(self) -> None:
        self.complete()
        before = {
            path.relative_to(self.root): path.read_bytes()
            for path in self.root.rglob("*")
            if path.is_file()
        }
        result = self.check(
            selected=LEAD_CLOSURE,
            bootstrap="import sys\nsys.modules['sqlite3']=None\n",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            before,
            {
                path.relative_to(self.root): path.read_bytes()
                for path in self.root.rglob("*")
                if path.is_file()
            },
        )

    def test_standalone_source_needs_no_worktree_reader_but_registry_still_fails_closed(
        self,
    ) -> None:
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        ambient = self.root / "ambient"
        ambient.mkdir()
        marker = self.root / "ambient-reader-loaded"
        (ambient / "workflow_state.py").write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"
            "def read(path): return {}\n"
        )
        argv = [
            sys.executable,
            "-B",
            "-c",
            REPAIR_SOURCE,
            str(self.root / "absent-worktree/scripts"),
            str(self.root),
        ]
        environment = {**os.environ, "PYTHONPATH": str(ambient)}
        plain = subprocess.run(
            argv, env=environment, capture_output=True, text=True, timeout=10
        )
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertFalse(marker.exists())
        registry = self.root / ".git/workflow-repairs"
        registry.mkdir()
        record = registry / "fixture.json"
        record.write_text(json.dumps({"checkout": str(self.root)}))
        record.chmod(0o600)
        before = record.read_bytes()
        guarded = subprocess.run(
            argv, env=environment, capture_output=True, text=True, timeout=10
        )
        self.assertNotEqual(guarded.returncode, 0)
        self.assertIn("Registered repair reader is unavailable", guarded.stderr)
        self.assertFalse(marker.exists())
        self.assertEqual(record.read_bytes(), before)

    def test_unrelated_selection_does_not_require_sqlite(self) -> None:
        self.write("implement/SKILL.md")
        self.write("chosen/SKILL.md")
        result = self.check(
            selected=("chosen",), bootstrap="import sys\nsys.modules['sqlite3']=None\n"
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_each_required_payload_is_checked(self) -> None:
        self.complete()
        self.write("sdlc-start/SKILL.md")
        continuation = "sdlc-start/references/continuation-policy.md"
        self.write(continuation)
        for name in (*REQUIRED, *SDLC_REQUIRED, continuation):
            with self.subTest(name=name):
                path = self.root / name
                contents = path.read_bytes()
                path.unlink()
                try:
                    for selected in ((), (*LEAD_CLOSURE, "sdlc-start")):
                        result = self.check(selected=selected)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(name, result.stderr)
                        self.assertFalse((self.root / "dest").exists())
                finally:
                    path.write_bytes(contents)

    def test_single_profile_never_uses_installed_or_source_siblings(self) -> None:
        self.complete()
        for name in ("implement", *PHASE_ENTRIES):
            with self.subTest(name=name):
                self.write(f"{name}/SKILL.md")
                result = self.check(self.root / name)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("source skills catalog", result.stderr)

    def test_unrelated_single_skill_has_no_new_dependency(self) -> None:
        skill = self.write("unrelated/SKILL.md").parent
        result = self.check(skill)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_symlinked_required_dependency_is_rejected(self) -> None:
        self.complete()
        target = self.write("outside.py")
        dependency = self.root / "global-context-management/scripts/host_memory.py"
        dependency.unlink()
        dependency.symlink_to(target)
        result = self.check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("host_memory.py", result.stderr)

    def test_symlinked_lead_reference_directory_is_rejected(self) -> None:
        self.complete()
        original = self.root / "implement/references"
        outside = self.root / "outside"
        original.rename(outside)
        original.symlink_to(outside, target_is_directory=True)
        result = self.check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("implement/references/implementation-loop.md", result.stderr)

    def test_manual_worktree_is_independently_selectable_without_sqlite(self) -> None:
        skill = self.write("worktree/SKILL.md").parent
        for source, selected in ((skill, ()), (self.root, ("worktree",))):
            with self.subTest(source=source, selected=selected):
                result = self.check(
                    source,
                    selected,
                    bootstrap="import sys\nsys.modules['sqlite3']=None\n",
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_manual_worktree_retains_package_symlink_refusal(self) -> None:
        skill = self.write("worktree/SKILL.md").parent
        package = skill / "scripts/local_workflow"
        package.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir()
        (package / "nested").symlink_to(outside, target_is_directory=True)
        for source, selected in ((skill, ()), (self.root, ("worktree",))):
            with self.subTest(source=source, selected=selected):
                result = self.check(source, selected)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("source symlinks", result.stderr)
        # Unselected optional Worktree payloads cannot block the lead closure.
        self.complete()
        result = self.check(selected=LEAD_CLOSURE)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_full_source_refuses_symlinked_manual_worktree_owner(self) -> None:
        self.write("outside/SKILL.md")
        (self.root / "worktree").symlink_to(
            self.root / "outside", target_is_directory=True
        )
        result = self.check()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("source symlinks", result.stderr)

    def test_preflight_precedes_destination_and_hook_mutation(self) -> None:
        call = SOURCE.index('preflight_local_workflow_source "${SRC_DIR}"')
        destination = SOURCE.index(
            'preflight_local_workflow_destinations "${SRC_DIR}" "${DEST_DIR}"'
        )
        self.assertLess(call, destination)
        self.assertLess(
            destination, SOURCE.index('preflight_agent_install "${DEST_DIR}"')
        )
        self.assertLess(call, SOURCE.index('preflight_agent_install "${DEST_DIR}"'))
        self.assertLess(call, SOURCE.index('mkdir -p "${DEST_DIR}"', call))
        self.assertLess(call, SOURCE.index("combined_hook_dirs=()", call))

    def test_recursive_sync_does_not_exclude_python_package_sources(self) -> None:
        sync = SOURCE.split("rsync -ai --delete --omit-dir-times", 1)[1].split(
            "meaningful_rsync_output=", 1
        )[0]
        self.assertIn('"${d}/" "${target}/"', sync)
        self.assertIn('--exclude "__pycache__/"', sync)
        self.assertNotIn('--exclude "*.py"', sync)
        self.assertNotIn('--exclude "local_workflow', sync)

    def test_new_destination_preflight_does_not_create_it(self) -> None:
        self.complete()
        result = self.check_destination()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "dest").exists())

    def test_owned_dependencies_can_be_updated(self) -> None:
        self.complete()
        for name in ("implement", "global-context-management"):
            self.write(f"dest/{name}/.install-source-id", f"local:{self.root}\n")
        result = self.check_destination()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unmanaged_dependency_is_preserved_and_refused(self) -> None:
        self.complete()
        self.write("worktree/SKILL.md")
        original = self.write("dest/worktree/keep.py", "# user-owned\n")
        result = self.check_destination()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot be updated safely: worktree", result.stderr)
        self.assertEqual(original.read_text(), "# user-owned\n")
        self.assertFalse((original.parent / ".install-source-id").exists())

    def test_foreign_dependency_is_not_silently_skipped(self) -> None:
        self.complete()
        original = self.write(
            "dest/global-context-management/.install-source-id", "foreign:catalog\n"
        )
        result = self.check_destination()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "cannot be updated safely: global-context-management", result.stderr
        )
        self.assertEqual(original.read_text(), "foreign:catalog\n")

    def test_symlinked_destination_is_refused(self) -> None:
        self.complete()
        self.write("worktree/SKILL.md")
        outside = self.root / "outside"
        outside.mkdir()
        destination = self.root / "dest"
        destination.mkdir()
        (destination / "worktree").symlink_to(outside, target_is_directory=True)
        result = self.check_destination()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not an owned directory: worktree", result.stderr)
        self.assertTrue((destination / "worktree").is_symlink())

    def test_filtered_lead_entries_require_only_instruction_dependencies(self) -> None:
        self.complete()
        result = self.check(selected=LEAD_CLOSURE)
        self.assertEqual(result.returncode, 0, result.stderr)
        for missing in LEAD_CLOSURE:
            with self.subTest(missing=missing):
                selected = tuple(name for name in LEAD_CLOSURE if name != missing)
                # A phase entry still requires implement when that owner is missing.
                self.write("sdlc-start/SKILL.md")
                result = self.check(selected=(*selected, "sdlc-start"))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("instruction dependencies", result.stderr)
                self.assertIn(missing, result.stderr)

    def test_each_phase_adds_only_itself_to_lead_instruction_closure(self) -> None:
        self.complete()
        for entry in PHASE_ENTRIES:
            with self.subTest(entry=entry):
                skill = self.write(f"{entry}/SKILL.md")
                if entry == "sdlc-start":
                    self.write("sdlc-start/references/continuation-policy.md")
                result = self.check(selected=(*LEAD_CLOSURE, entry))
                self.assertEqual(result.returncode, 0, result.stderr)
                shutil.rmtree(skill.parent)

    def test_full_lead_source_requires_every_instruction_dependency(self) -> None:
        self.complete()
        self.write("sdlc-start/SKILL.md")
        self.write("sdlc-start/references/continuation-policy.md")
        for missing in LEAD_CLOSURE:
            with self.subTest(missing=missing):
                path = self.root / missing / "SKILL.md"
                original = path.read_bytes()
                path.unlink()
                try:
                    result = self.check()
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"{missing}/SKILL.md", result.stderr)
                finally:
                    path.write_bytes(original)

    def test_full_local_destination_refuses_any_unowned_dependency(self) -> None:
        self.complete()
        for name in LEAD_CLOSURE:
            for owner in (None, "foreign:catalog"):
                with self.subTest(name=name, owner=owner):
                    payload = self.write(f"dest/{name}/SKILL.md", "# preserved\n")
                    marker = payload.parent / ".install-source-id"
                    if owner is not None:
                        marker.write_text(owner + "\n")
                    result = self.check_destination()
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"cannot be updated safely: {name}", result.stderr)
                    self.assertEqual(payload.read_text(), "# preserved\n")
                    if owner is None:
                        self.assertFalse(marker.exists())
                    else:
                        self.assertEqual(marker.read_text(), owner + "\n")
                        marker.unlink()
                    payload.unlink()
                    payload.parent.rmdir()

    def test_fresh_documented_catalog_supports_verifier_snapshot(self) -> None:
        # Stage payload copies only; never run the installer, register hooks,
        # create native workers, invoke browser actions or contact a service.
        catalog = self.root / "fresh-agent/skills"
        catalog.mkdir(parents=True)
        for name in VERIFIER_CLOSURE:
            if name == "sdlc-workflow-test":
                continue
            shutil.copytree(
                SKILLS / name,
                catalog / name,
                ignore=shutil.ignore_patterns(
                    "__pycache__", "*.pyc", "*.pyo", ".install-source-id"
                ),
            )
        command = """from pathlib import Path
import json
import sys
root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root / 'implement-test/scripts'))
import implement_catalog
assert implement_catalog.anchor() == root
record = implement_catalog.native_snapshot()
import implement_browser
helper = implement_browser.support()
assert Path(helper.__file__).resolve() == root / 'sdlc-workflow-test/scripts/three_tier_browser.py'
assert 'sdlc-workflow-test/scripts/three_tier_browser.py' in record['files']
assert 'worktree/scripts/workflow_process.py' in record['files']
assert 'worktree/scripts/workflow_verification.py' in record['files']
implement_catalog.check_imports()
print(json.dumps({'catalog_root':record['catalog_root'], 'files':len(record['files']), 'packages':list(implement_catalog.PACKAGES)}))
"""
        argv = [sys.executable, "-B", "-c", command, str(catalog)]
        missing = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            cwd=self.root,
        )
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("required verifier dependency is missing", missing.stderr)
        shutil.copytree(
            SKILLS / "sdlc-workflow-test",
            catalog / "sdlc-workflow-test",
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", "*.pyo", ".install-source-id"
            ),
        )
        before = sorted(
            str(path.relative_to(self.root)) for path in self.root.rglob("*")
        )
        result = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            cwd=self.root,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(result.stdout)
        self.assertEqual(record["catalog_root"], str(catalog))
        self.assertGreater(record["files"], 0)
        self.assertTrue(set(record["packages"]).issubset(VERIFIER_CLOSURE))
        self.assertEqual(
            before,
            sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*")),
        )

    def test_phase_entries_do_not_borrow_installed_instruction_dependencies(
        self,
    ) -> None:
        self.complete()
        for name in ("implement", *PHASE_ENTRIES):
            with self.subTest(name=name):
                self.write(f"{name}/SKILL.md")
                result = self.check(selected=(name,))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("instruction dependencies", result.stderr)

    def test_selected_engineering_dependencies_require_actual_source_payloads(
        self,
    ) -> None:
        self.complete()
        for name in LEAD_CLOSURE:
            self.write(f"{name}/SKILL.md")
        for missing in ("align", "code-review", "apply-security", "linter"):
            with self.subTest(missing=missing):
                path = self.root / missing / "SKILL.md"
                original = path.read_bytes()
                path.unlink()
                try:
                    result = self.check(selected=LEAD_CLOSURE)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"{missing}/SKILL.md", result.stderr)
                finally:
                    path.write_bytes(original)

    def test_independent_engineering_skill_does_not_select_local_workflow(self) -> None:
        self.write("implement/SKILL.md")
        for name in INSTRUCTION_DEPENDENCIES:
            with self.subTest(name=name):
                self.write(f"{name}/SKILL.md")
                result = self.check(selected=(name,))
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_filtered_unrelated_skill_ignores_unselected_local_profiles(self) -> None:
        self.write("implement/SKILL.md")
        self.write("chosen/SKILL.md")
        result = self.check(selected=("chosen",))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.write("dest/worktree/SKILL.md", "# unrelated unmanaged tree\n")
        result = self.check_destination(("chosen",))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_filtered_unmanaged_selected_skill_is_refused_before_effects(self) -> None:
        self.write("chosen/SKILL.md")
        original = self.write("dest/chosen/SKILL.md", "# unmanaged\n")
        result = self.check_destination(("chosen",))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot be updated safely: chosen", result.stderr)
        self.assertEqual(original.read_text(), "# unmanaged\n")

    def test_filtered_combined_path_preserves_unselected_files_and_membership(
        self,
    ) -> None:
        manifest = self.catalog_fixture()
        custom_hook = self.write("agent/hooks/other.py", "# independent live patch\n")
        self.write("source/other/assets/hooks/other.py", "# older catalog bytes\n")
        self.write(
            "source/global-context-management/scripts/retire_workflow_capture.py",
            "raise SystemExit('must not invoke unrelated retirement')\n",
        )
        before = {
            path: path.read_bytes()
            for path in (self.root / "dest").rglob("*")
            if path.is_file() and path != manifest
        }
        result = self.combined_trace(("chosen",))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [line for line in result.stderr.splitlines() if line.startswith("SYNC ")],
            [f"SYNC {self.root / 'source/chosen'}/"],
        )
        self.assertNotIn("HOOK ", result.stderr)
        self.assertNotIn("SUPPORT ", result.stderr)
        self.assertEqual(custom_hook.read_text(), "# independent live patch\n")
        self.assertTrue(
            all(path.read_bytes() == value for path, value in before.items())
        )
        self.assertEqual(manifest.read_text(), "chosen\nother\nstale\n")
        self.assertEqual(
            (self.root / "dest/chosen/.install-source-id").read_text(),
            f"local:{self.root / 'source'}\n",
        )

    def test_filtered_hook_discovery_and_support_require_explicit_selection(
        self,
    ) -> None:
        self.catalog_fixture()
        self.write("source/chosen/assets/hooks/chosen.py")
        self.write("source/other/assets/hooks/other.py")
        refused = self.combined_trace(("chosen",))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("require --skill global-context-management", refused.stderr)
        self.assertNotIn("SYNC ", refused.stderr)
        self.assertNotIn("HOOK ", refused.stderr)
        result = self.combined_trace(("chosen", "global-context-management"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [line for line in result.stderr.splitlines() if line.startswith("HOOK ")],
            [f"HOOK {self.root / 'source/chosen/assets/hooks'}"],
        )
        self.assertIn("SUPPORT ", result.stderr)
        self.assertTrue((self.root / "dest/stale/SKILL.md").is_file())

    def test_full_combined_default_keeps_catalog_cleanup_and_hook_discovery(
        self,
    ) -> None:
        manifest = self.catalog_fixture()
        self.write("source/chosen/assets/hooks/chosen.py")
        self.write("source/other/assets/hooks/other.py")
        result = self.combined_trace(())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.root / "dest/stale").exists())
        self.assertFalse((self.root / "dest/unrecorded-stale").exists())
        self.assertEqual(
            manifest.read_text(), "chosen\nglobal-context-management\nother\n"
        )
        self.assertEqual(
            [line for line in result.stderr.splitlines() if line.startswith("HOOK ")],
            [
                f"HOOK {self.root / 'source/chosen/assets/hooks'}",
                f"HOOK {self.root / 'source/other/assets/hooks'}",
            ],
        )

    def test_session_start_registration_matches_selected_host_and_preserves_policy(
        self,
    ) -> None:
        # Execute only the installer's registration owner in disposable homes.
        # No payload synchronization, hook execution or native workload occurs.
        support = SKILLS / "global-context-management/scripts"
        spec = importlib.util.spec_from_file_location(
            "installer_hook_projection_test", support / "hook_runtime.py"
        )
        projector = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(projector)
        manifest = SKILLS / "sdlc-start/assets/hooks.json.template"
        source_hooks = json.loads(manifest.read_text())["hooks"]
        for host, settings_name in (
            ("codex", "hooks.json"),
            ("claude", "settings.json"),
        ):
            with self.subTest(host=host):
                home = self.root / host
                home.mkdir()
                settings = home / settings_name
                unrelated = {
                    "hooks": [{"type": "command", "command": "user-owned-start"}]
                }
                settings.write_text(
                    json.dumps(
                        {
                            "userPolicy": "preserved",
                            "hooks": {"SessionStart": [unrelated]},
                        }
                    )
                )
                command = [
                    sys.executable,
                    "-B",
                    "-c",
                    REGISTRATION,
                    str(home),
                    "0",
                    "1",
                    "",
                    "0",
                    "sdlc-start",
                    str(manifest),
                ]
                environment = {
                    **os.environ,
                    "SKILLS_INSTALL_AGENT": host,
                    "SKILLS_INSTALL_SUPPORT": str(support),
                    "SKILLS_INSTALL_PROJECTOR": str(support),
                }
                result = subprocess.run(
                    command,
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                expected = projector.project_hook_entries(source_hooks, home, host)
                expected["SessionStart"].insert(0, unrelated)
                actual = json.loads(settings.read_text())
                self.assertEqual(actual, {"userPolicy": "preserved", "hooks": expected})
                handler = actual["hooks"]["SessionStart"][1]["hooks"][0]
                self.assertIn(
                    "--hook session_start_local_workflow.py", handler["command"]
                )
                self.assertIn("--agent " + host, handler["command"])
                self.assertEqual(handler["timeout"], 10)
                before = {path: path.read_bytes() for path in home.iterdir()}
                repeated = subprocess.run(
                    command,
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(repeated.returncode, 0, repeated.stderr)
                self.assertEqual(
                    before, {path: path.read_bytes() for path in home.iterdir()}
                )

    def test_unknown_or_symlinked_selection_is_rejected_before_effects(self) -> None:
        self.catalog_fixture()
        for name in ("unknown", "linked"):
            if name == "linked":
                (self.root / "source/linked").symlink_to(self.root / "source/chosen")
            with self.subTest(name=name):
                result = self.combined_trace((name,))
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("not a regular source skill", result.stderr)
                self.assertNotIn("SYNC ", result.stderr)
                self.assertNotIn("HOOK ", result.stderr)

    def test_single_source_folder_rejects_skill_filter(self) -> None:
        self.write("source/SKILL.md")
        result = self.combined_trace(("chosen",))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("source skills catalog", result.stderr)
        self.assertFalse((self.root / "dest").exists())

    def test_help_describes_filter_closure_and_preservation(self) -> None:
        result = subprocess.run(
            ["bash", str(INSTALLER), "--help"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
            cwd=self.root,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for wording in ("--skill NAME", "combined mode only", "no stale cleanup"):
            self.assertIn(wording, result.stdout)
        for name in LEAD_CLOSURE:
            self.assertIn(name, result.stdout)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_selection_arguments_stop_before_source_or_destination(
        self,
    ) -> None:
        for arguments in (
            ["--skill"],
            ["--skill", "../chosen"],
            ["--skill", "chosen/name"],
            ["--skill", "chosen", "--skill", "chosen"],
            ["--skill", "chosen", "--install-all-hooks"],
            ["--install-hooks", "missing", "--skill", "chosen"],
            ["--remove-skill", "chosen", "--skill", "chosen"],
            ["--skill", "chosen", "--register-hooks"],
        ):
            with self.subTest(arguments=arguments):
                result = subprocess.run(
                    ["bash", str(INSTALLER), *arguments],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                    cwd=self.root,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--skill", result.stderr)
                self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
