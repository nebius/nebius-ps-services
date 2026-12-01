"""Synthetic archive controls and separately identified live macOS ABI checks."""
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch

import workflow_author_native as native
from workflow_state import WorkflowError, digest

SESSION = "11111111-2222-3333-4444-555555555555"
ARCHIVE = f"2026/01/01/rollout-2026-01-01T00-00-00-{SESSION}.jsonl"


def record(payload):
    return {"type": "response_item", "payload": payload}


def call(identity, code):
    return record({"type": "custom_tool_call", "name": "exec", "call_id": identity, "input": code})


def output(identity, value):
    return record({"type": "custom_tool_call_output", "call_id": identity, "output": [
        {"type": "input_text", "text": "Script completed\nWall time 1.0 seconds\nOutput:\n"},
        {"type": "input_text", "text": json.dumps(value)},
    ]})


def chunk(text, *, session=None, exit_code=None):
    value = {"chunk_id": "fixture", "wall_time_seconds": 0.01, "output": text}
    if session is not None:
        value["session_id"] = session
    if exit_code is not None:
        value["exit_code"] = exit_code
    return value


class TerminalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        self.path = self.home / "sessions" / ARCHIVE
        self.path.parent.mkdir(parents=True, mode=0o700)
        self.invocation = {"argv": ["/usr/bin/python3", "/fixture/owner.py", "--operation-id", "op",
                                    "--nonce", "nonce with 'quotes' and $(literal)"],
                           "cwd": "/fixture/work", "operation_id": "op", "nonce": "nonce",
                           "source_sha256": "a" * 64, "executable_sha256": "b" * 64}
        self.owner = {"operation_id": "op", "nonce": "nonce", "status": "body_finished"}
        self.expected = {**self.invocation, "result_sha256": digest(self.owner)}
        self.reference = {"archive": ARCHIVE, "call_id": "call_original"}
        self.rows = [{"type": "session_meta", "payload": {"id": SESSION}},
                     call("call_original", native.canonical_exec_call(self.invocation)),
                     output("call_original", chunk(json.dumps(self.owner), exit_code=0))]
        self.addCleanup(patch.stopall)
        patch.object(native, "agent_home", return_value=self.home).start()
        patch.object(native, "agent_name", return_value="codex").start()

    def save(self):
        self.path.write_bytes(b"".join(json.dumps(x).encode() + b"\n" for x in self.rows))
        self.path.chmod(0o644)  # Actual host archives are not necessarily 0600.

    def verify(self):
        return native.verify_exec_terminal(self.reference, session=SESSION,
                                           expected_invocation=self.expected)

    def reject(self):
        self.save()
        with self.assertRaises(WorkflowError):
            self.verify()

    def test_growth_past_old_archive_cap_preserves_old_and_current_proofs(self):
        self.save()
        original = self.verify()
        selected = [{"line": row["line"], "sha256": row["sha256"],
                     "type": self.rows[row["line"] - 1]["payload"]["type"],
                     "call_id": "call_original"} for row in original["evidence"]]
        # Real bytes, not a patched cap or sparse file. Synthetic host records;
        # no live archive, workflow owner, native tool or product is invoked.
        filler = json.dumps({"type": "event_msg", "payload": "x" * (1024 * 1024)}).encode() + b"\n"
        with self.path.open("ab") as stream:
            for _ in range(257):
                stream.write(filler)
            stream.write(json.dumps(call("call_current", native.canonical_exec_call(self.invocation))).encode() + b"\n")
            stream.write(json.dumps(output("call_current", chunk(json.dumps(self.owner), exit_code=0))).encode() + b"\n")
        self.assertGreater(self.path.stat().st_size, 256 * 1024 * 1024)
        tracemalloc.start()
        try:
            self.assertEqual(self.verify(), original)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 32 * 1024 * 1024, "reader retained archive-sized data")
        self.reference["call_id"] = "call_current"
        self.assertEqual(self.verify()["exit_code"], 0)
        from workflow_material_adoption_integration import _native_rows
        observed = _native_rows({"records": selected, "archive": ARCHIVE, "native_session": SESSION})
        self.assertEqual(set(observed), {2, 3})
        self.assertEqual(observed[2], self.rows[1]["payload"])

    def test_original_terminal_and_active_coordinator_need_no_thread_stop(self):
        self.save()
        result = self.verify()
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["session"], SESSION)
        self.assertEqual(result["call_id"], "call_original")
        self.assertEqual(result["invocation_sha256"], native.invocation_digest(self.invocation))
        self.assertEqual(result["result_sha256"], digest(self.owner))
        self.assertEqual([r["line"] for r in result["evidence"]], [2, 3])

    def test_outer_completed_with_nested_session_is_not_terminal(self):
        self.rows[-1] = output("call_original", chunk(json.dumps(self.owner), session=17))
        self.reject()

    def test_exact_aborted_empty_poll_keeps_original_terminal_chain(self):
        self.rows[-1] = output("call_original", chunk("", session=17))
        self.rows.extend([
            call("call_aborted", native.canonical_poll_call(17)),
            record({"type": "custom_tool_call_output", "call_id": "call_aborted",
                    "output": "aborted before dispatch"}),
            call("call_terminal", native.canonical_poll_call(17)),
            output("call_terminal", chunk(json.dumps(self.owner), exit_code=0)),
        ])
        self.save()
        proof = self.verify()
        self.assertEqual(proof["exit_code"], 0)
        self.assertEqual([r["line"] for r in proof["evidence"]], list(range(2, 8)))
        self.rows[4]["payload"]["output"] = "aborted after dispatch"
        self.reject()

    def test_aborted_initial_call_is_not_body_or_terminal_proof(self):
        self.rows[-1] = record({"type": "custom_tool_call_output", "call_id": "call_original",
                               "output": "aborted before dispatch"})
        self.reject()

    def test_follow_original_session_and_accumulate_original_chunks(self):
        text = json.dumps(self.owner)
        self.rows[-1] = output("call_original", chunk(text[:15], session=17))
        self.rows.extend([
            call("call_poll1", native.canonical_poll_call(17)),
            output("call_poll1", chunk(text[15:25], session=17)),
            call("call_poll2", native.canonical_poll_call(17)),
            output("call_poll2", chunk(text[25:], exit_code=0)),
        ])
        self.save()
        self.assertEqual(len(self.verify()["evidence"]), 6)

    def test_wrong_session_poll_cannot_close(self):
        self.rows[-1] = output("call_original", chunk("", session=17))
        self.rows.extend([call("call_other", native.canonical_poll_call(18)),
                          output("call_other", chunk(json.dumps(self.owner), exit_code=0))])
        self.reject()

    def test_changed_session_within_chain_is_rejected(self):
        self.rows[-1] = output("call_original", chunk("", session=17))
        self.rows.extend([call("call_poll", native.canonical_poll_call(17)),
                          output("call_poll", chunk("", session=18))])
        self.reject()

    def test_unsupported_interposed_session_interaction_cannot_be_hidden(self):
        for code in (
            'text(await tools.write_stdin({"session_id":17,"chars":"input"}));\n',
            'const result=await tools.write_stdin({"session_id":17,"chars":""});text(result);\n',
            'const poll=tools["write"+"_stdin"];text(await poll({"session_id":17}));\n',
        ):
            with self.subTest(code=code):
                self.rows = self.rows[:2] + [
                    output("call_original", chunk("", session=17)),
                    call("call_interposed", code),
                    output("call_interposed", chunk("", session=17)),
                    call("call_poll", native.canonical_poll_call(17)),
                    output("call_poll", chunk(json.dumps(self.owner), exit_code=0)),
                ]
                self.reject()

    def test_unknown_interposed_tools_fail_closed_without_js_inference(self):
        for interposed in (
            call("call_unknown", 'text(await tools.exec_command({"cmd":"true"}));\n'),
            record({"type": "function_call", "name": "write_stdin", "call_id": "call_unknown",
                    "arguments": '{"session_id":17,"chars":"input"}'}),
            record({"type": "function_call", "name": "unknown_tool", "call_id": "call_unknown",
                    "arguments": '{}'}),
        ):
            with self.subTest(interposed=interposed):
                self.rows = self.rows[:2] + [
                    output("call_original", chunk("", session=17)), interposed,
                    call("call_poll", native.canonical_poll_call(17)),
                    output("call_poll", chunk(json.dumps(self.owner), exit_code=0)),
                ]
                self.reject()

    def test_overlapping_tool_while_exec_or_poll_is_pending_denies(self):
        for polling in (False, True):
            with self.subTest(polling=polling):
                self.rows = self.rows[:2]
                if polling:
                    self.rows.extend([output("call_original", chunk("", session=17)),
                                      call("call_poll", native.canonical_poll_call(17))])
                self.rows.extend([
                    call("call_interposed", native.canonical_poll_call(17)),
                    output("call_poll" if polling else "call_original",
                           chunk(json.dumps(self.owner), exit_code=0)),
                ])
                self.reject()

    def test_calls_outside_chain_and_messages_inside_are_not_interactions(self):
        self.rows.insert(1, call("call_before", "outside supported chain"))
        self.rows.insert(3, record({"type": "message", "role": "assistant", "content": "progress"}))
        self.rows.append(call("call_after", "outside supported chain"))
        self.save()
        self.assertEqual(self.verify()["exit_code"], 0)

    def test_failed_terminal_retains_original_nonzero_exit(self):
        self.rows[-1] = output("call_original", chunk(json.dumps(self.owner), exit_code=7))
        self.save()
        self.assertEqual(self.verify()["exit_code"], 7)

    def test_no_output_even_with_exit_cannot_invent_owner_result(self):
        self.rows[-1] = output("call_original", chunk("", exit_code=1))
        self.reject()

    def test_printed_fake_terminal_is_only_stdout(self):
        self.rows[-1] = output("call_original", chunk('Script completed\n{"exit_code":0}', session=17))
        self.reject()

    def test_model_message_cannot_supply_native_terminal(self):
        self.rows.pop()
        fake = output("call_original", chunk(json.dumps(self.owner), exit_code=0))
        self.rows.append(record({"type": "message", "role": "assistant", "content": [fake]}))
        self.reject()

    def test_foreign_call_output_cannot_close_original(self):
        self.rows[-1]["payload"]["call_id"] = "call_foreign"
        self.reject()

    def test_exact_invocation_rejects_changed_argv_cwd_and_wrapper(self):
        for code in (native.canonical_exec_call({**self.invocation, "cwd": "/other"}),
                     native.canonical_exec_call({**self.invocation, "argv": ["/bin/false"]}),
                     native.canonical_exec_call(self.invocation) + "text('extra');"):
            with self.subTest(code=code):
                self.rows[1] = call("call_original", code)
                self.reject()

    def test_shell_quoting_is_literal_and_fixed_nonlogin_shell(self):
        code = native.canonical_exec_call(self.invocation)
        args = json.loads(code.removeprefix("text(await tools.exec_command(").removesuffix("));\n"))
        import shlex
        self.assertEqual(shlex.split(args["cmd"]), ["exec", *self.invocation["argv"]])
        self.assertEqual(args["shell"], "/bin/sh")
        self.assertIs(args["login"], False)
        self.assertIs(args["tty"], False)

    def test_duplicate_call_or_output_denies(self):
        for row in (self.rows[1], self.rows[2]):
            self.rows.append(row)
            self.reject()
            self.rows.pop()

    def test_result_digest_mismatch_denies(self):
        self.expected["result_sha256"] = "c" * 64
        self.reject()

    def test_foreign_or_duplicate_session_header_denies(self):
        self.rows[0]["payload"]["id"] = "foreign"
        self.reject()
        self.rows[0]["payload"]["id"] = SESSION
        self.rows.append(self.rows[0])
        self.reject()

    def test_partial_native_result_stays_pending(self):
        self.save()
        raw = self.path.read_bytes()
        self.path.write_bytes(raw[:-2])
        with self.assertRaises(WorkflowError):
            self.verify()

    def test_later_partial_record_does_not_invent_or_erase_terminal(self):
        self.save()
        with self.path.open("ab") as stream:
            stream.write(b'{"type":')
        self.assertEqual(self.verify()["exit_code"], 0)

    def test_outer_script_running_is_unknown_even_if_stdout_looks_terminal(self):
        self.rows[-1]["payload"]["output"][0]["text"] = "Script running with cell ID abc\n"
        self.reject()

    def test_ambiguous_bool_exit_and_session_plus_exit_rejected(self):
        for value in (chunk(json.dumps(self.owner), exit_code=True),
                      chunk(json.dumps(self.owner), exit_code=0, session=17)):
            self.rows[-1] = output("call_original", value)
            self.reject()

    def test_copied_archive_outside_host_namespace_denies(self):
        self.save()
        for path in (str(self.path), "../copied.jsonl", "2026/01/01/copied.jsonl"):
            with self.subTest(path=path):
                self.reference["archive"] = path
                with self.assertRaises(WorkflowError):
                    self.verify()

    def test_symlink_hardlink_and_writable_archive_denied(self):
        self.save()
        original = self.path.with_suffix(".original")
        self.path.rename(original)
        self.path.symlink_to(original)
        with self.assertRaises(WorkflowError):
            self.verify()
        self.path.unlink()
        os.link(original, self.path)
        with self.assertRaises(WorkflowError):
            self.verify()
        original.unlink()
        self.path.chmod(0o666)
        with self.assertRaises(WorkflowError):
            self.verify()

    def test_unsafe_directory_and_oversized_record_deny(self):
        self.save()
        self.path.parent.chmod(0o777)
        with self.assertRaises(WorkflowError):
            self.verify()
        self.path.parent.chmod(0o700)
        with patch.object(native, "MAX_LINE", 1), self.assertRaises(WorkflowError):
            self.verify()

    def between_scans(self, change):
        scan = native._scan_records
        calls = 0
        def observed(*args):
            nonlocal calls
            result = scan(*args)
            calls += 1
            if calls == 1:
                change()
            return result
        return patch.object(native, "_scan_records", side_effect=observed)

    def test_append_after_snapshot_is_excluded_until_next_fresh_read(self):
        self.save()
        original = self.verify()
        def append():
            with self.path.open("ab") as stream:
                stream.write(json.dumps(self.rows[1]).encode() + b"\n")
        with self.between_scans(append):
            self.assertEqual(self.verify(), original)
        with self.assertRaises(WorkflowError):
            self.verify()  # The next prefix includes the duplicate original call.

    def test_same_length_prefix_mutation_between_scans_denies(self):
        self.rows.append(record({"type": "message", "content": "before"}))
        self.save()
        def mutate():
            raw = self.path.read_bytes()
            self.path.write_bytes(raw.replace(b"before", b"after!"))
        with self.between_scans(mutate), self.assertRaisesRegex(WorkflowError, "changed while reading"):
            self.verify()

    def test_truncation_replacement_and_permission_change_deny(self):
        for kind in ("truncate", "replace", "mode"):
            with self.subTest(kind=kind):
                self.save()
                def mutate():
                    if kind == "truncate":
                        self.path.write_bytes(self.path.read_bytes()[:-1])
                    elif kind == "replace":
                        other = self.path.with_suffix(".replacement")
                        other.write_bytes(self.path.read_bytes())
                        other.chmod(0o644)
                        other.replace(self.path)
                    else:
                        self.path.chmod(0o666)
                with self.between_scans(mutate), self.assertRaises(WorkflowError):
                    self.verify()

    def test_symlink_ancestry_denies(self):
        self.save()
        parent = self.path.parent
        moved = parent.with_name("moved")
        parent.rename(moved)
        parent.symlink_to(moved, target_is_directory=True)
        with self.assertRaises(WorkflowError):
            self.verify()

    def test_foreign_archive_owner_denies(self):
        from types import SimpleNamespace
        self.save()
        original = native.os.fstat
        inode = self.path.stat().st_ino
        def foreign(fd):
            value = original(fd)
            if value.st_ino == inode:
                return SimpleNamespace(st_mode=value.st_mode, st_uid=os.getuid() + 1)
            return value
        with patch.object(native.os, "fstat", side_effect=foreign), self.assertRaises(WorkflowError):
            self.verify()

    def test_duplicate_future_poll_before_chain_or_after_terminal_denies(self):
        for at_start, duplicate_output in ((True, False), (True, True), (False, False), (False, True)):
            with self.subTest(at_start=at_start, duplicate_output=duplicate_output):
                self.rows = self.rows[:2] + [output("call_original", chunk("", session=17)),
                    call("call_poll", native.canonical_poll_call(17)),
                    output("call_poll", chunk(json.dumps(self.owner), exit_code=0))]
                duplicate = self.rows[-1 if duplicate_output else -2]
                self.rows.insert(1 if at_start else len(self.rows), duplicate)
                self.reject()
                self.rows = [self.rows[0], call("call_original", native.canonical_exec_call(self.invocation))]

    def test_trailing_malformed_json_still_denies_completed_chain(self):
        self.save()
        with self.path.open("ab") as stream:
            stream.write(b'{"type":1,"type":2}\n')
        with self.assertRaisesRegex(WorkflowError, "duplicate native JSON key"):
            self.verify()

    def test_bounded_read_requests_and_partial_line(self):
        import io
        raw = b"".join(json.dumps(x).encode() + b"\n" for x in self.rows) + b'{"partial":'
        sizes = []
        class Bounded(io.BytesIO):
            def read(self, *args):
                raise AssertionError("whole archive read is forbidden")
            def readline(self, size=-1):
                self_size = size
                sizes.append(self_size)
                if not 0 < size <= native.MAX_LINE + 1:
                    raise AssertionError("unbounded line request")
                return super().readline(size)
        selected = []
        result = native._scan_records(Bounded(raw), len(raw), SESSION,
                                      lambda number, data, payload: selected.append(number))
        self.assertEqual(result, hashlib.sha256(raw).hexdigest())
        self.assertEqual(selected, [2, 3])
        self.assertTrue(sizes)

    def test_historical_selection_is_bounded_and_rechecks_exact_rows(self):
        from workflow_material_adoption_integration import _native_rows
        self.save()
        lines = self.path.read_bytes().splitlines(keepends=True)
        requested = [{"line": n, "sha256": hashlib.sha256(lines[n - 1]).hexdigest(),
                      "type": self.rows[n - 1]["payload"]["type"], "call_id": "call_original"}
                     for n in (2, 3)]
        review = {"records": requested, "archive": ARCHIVE, "native_session": SESSION}
        self.assertEqual(set(_native_rows(review)), {2, 3})
        with patch.object(native, "MAX_SELECTED_BYTES", 1), self.assertRaisesRegex(WorkflowError, "exceeds bound"):
            _native_rows(review)
        for key, value in (("sha256", "a" * 64), ("type", "function_call"),
                           ("call_id", "call_foreign"), ("line", 4)):
            with self.subTest(key=key):
                changed = {**review, "records": [{**requested[0], key: value}]}
                with self.assertRaises(WorkflowError):
                    _native_rows(changed)
        def mutate():
            before = self.path.read_bytes()
            after = before.replace(b"call_original", b"call_changed!")
            self.assertNotEqual(before, after)
            self.assertEqual(len(before), len(after))
            self.path.write_bytes(after)
        with self.between_scans(mutate), self.assertRaisesRegex(WorkflowError, "changed while reading"):
            _native_rows(review)

    def test_poll_count_and_output_limits_remain_bounded(self):
        self.rows = self.rows[:2] + [output("call_original", chunk("", session=17))]
        for index in range(1024):
            identity = "call_poll" + str(index)
            self.rows += [call(identity, native.canonical_poll_call(17)),
                          output(identity, chunk("", session=17))]
        self.save()
        with self.assertRaisesRegex(WorkflowError, "poll chain exceeds bound"):
            self.verify()
        self.rows = self.rows[:2] + [output("call_original", chunk(json.dumps(self.owner), exit_code=0))]
        self.save()
        with patch.object(native, "MAX_OUTPUT", 1), self.assertRaises(WorkflowError):
            self.verify()

    def test_duplicate_native_json_key_denies(self):
        # The nested object is itself a JSON string in the native record.
        self.rows[-1]["payload"]["output"][1]["text"] = '{"exit_code":7,"exit_code":0}'
        self.reject()

    def test_missing_or_unsupported_host_evidence_denies(self):
        with self.assertRaises(WorkflowError):
            self.verify()
        self.save()
        with patch.object(native, "agent_name", return_value="claude"), self.assertRaises(WorkflowError):
            self.verify()


class IdentityTests(unittest.TestCase):
    def info(self, **changes):
        info = native._BsdInfo()
        for key, value in {"pid": os.getpid(), "ppid": os.getppid(), "uid": os.getuid(), "status": 2,
                           "start_sec": 123, "start_usec": 456, **changes}.items():
            setattr(info, key, value)
        return info

    def test_abi_layout_matches_public_header(self):
        self.assertEqual(ctypes.sizeof(native._BsdInfo), 136)
        self.assertEqual(native._BsdInfo.start_sec.offset, 120)
        self.assertEqual(native._BsdInfo.start_usec.offset, 128)

    def test_invalid_pid_and_unsupported_platform_have_no_fallback(self):
        for pid in (True, 0, -1, 2**31, "1"):
            with self.subTest(pid=pid), self.assertRaises(WorkflowError):
                native.observe_owned_process(pid)
        with patch.object(native.sys, "platform", "unsupported"), self.assertRaises(WorkflowError):
            native.self_process_identity()

    def test_reused_birth_boot_or_foreign_identity_denies(self):
        for first, second in ((self.info(), self.info(start_usec=457)),
                              (self.info(uid=os.getuid() + 1), self.info()),
                              (self.info(start_sec=0), self.info()),
                              (self.info(start_usec=1000000), self.info()),
                              (self.info(status=5), self.info())):
            with patch.object(native.sys, "platform", "darwin"), \
                    patch.object(native, "_darwin_boot", return_value=SESSION), \
                    patch.object(native, "_darwin_process", side_effect=[first, second]), \
                    self.assertRaises(WorkflowError):
                native.self_process_identity()
        with patch.object(native.sys, "platform", "darwin"), \
                patch.object(native, "_darwin_boot", side_effect=[SESSION, "changed"]), \
                patch.object(native, "_darwin_process", return_value=self.info()), \
                self.assertRaises(WorkflowError):
            native.self_process_identity()

    def test_unavailable_os_api_denies(self):
        with patch.object(native.sys, "platform", "darwin"), \
                patch.object(native.ctypes, "CDLL", side_effect=OSError("unavailable")), \
                self.assertRaises(WorkflowError):
            native.self_process_identity()

    @unittest.skipUnless(sys.platform == "darwin", "actual macOS ABI qualification")
    def test_actual_self_birth_is_stable_without_subprocess_probe(self):
        with patch.object(subprocess, "Popen", side_effect=AssertionError("no probe subprocess")):
            first = native.self_process_identity()
            self.assertEqual(first, native.self_process_identity())
        self.assertEqual(first["pid"], os.getpid())
        self.assertEqual(set(first), {"pid", "boot_id", "start_identity"})
        self.assertTrue(first["start_identity"].startswith("darwin-proc-bsdinfo:"))

    @unittest.skipUnless(sys.platform == "darwin", "actual owned macOS child qualification")
    def test_actual_direct_child_identity_and_natural_exit(self):
        child = subprocess.Popen([sys.executable, "-B", "-c", "import sys; sys.stdin.read()"],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            first = native.observe_owned_process(child.pid)
            self.assertEqual(first, native.observe_owned_process(child.pid))
            self.assertEqual(first["pid"], child.pid)
        finally:
            child.communicate(timeout=5)
        self.assertEqual(child.returncode, 0)
        with self.assertRaises(WorkflowError):
            native.observe_owned_process(child.pid)


if __name__ == "__main__":
    unittest.main()
