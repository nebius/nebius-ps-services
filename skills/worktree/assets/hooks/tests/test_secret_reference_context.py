#!/usr/bin/env python3
"""Focused syntax boundaries for credential-reference screening."""

from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

import test_local_workflow_hooks as hook_tests


HOOK_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOOK_DIR))

from lib.sdlc_policy import secret_finding  # noqa: E402


class SecretReferenceContextTests(unittest.TestCase):
    reference = "current_location"
    sentinel = "DEFAULT_LOCATION"

    def call(self, value: str, key: str = "secret") -> str:
        return "result = binding(owner, " + key + "=" + value + ")"

    def header(self, value: str, key: str = "secret") -> str:
        return "def binding(owner, *, " + key + "=" + value + ", **kwargs):"

    def multiline_call(self, value: str, key: str = "secret") -> str:
        return "result = binding(\n    " + key + "=" + value + ",\n)"

    def patch(self, source: str, operation: str = "Add") -> str:
        marker = "@@\n" if operation == "Update" else ""
        return (
            "*** Begin Patch\n*** " + operation + " File: src/module.py\n"
            + marker + "\n".join("+" + line for line in source.split("\n"))
            + "\n*** End Patch\n"
        )

    def assert_blocked(self, source: str, rule: str = "generic-assignment") -> dict:
        if not source.startswith("*** Begin Patch"):
            source = self.patch(source)
        finding = secret_finding(source, native_patch=True)
        self.assertIsNotNone(finding)
        self.assertEqual(finding["rule"], rule)
        self.assertEqual(set(finding), {"detector", "source_sha256", "rule", "line", "column"})
        return finding

    def test_two_retained_reference_shapes_in_complete_added_files(self) -> None:
        sources = (
            self.call(self.reference),
            self.header(self.sentinel) + "\n    pass",
            self.sentinel + " = object()\n" + self.header(self.sentinel) + "\n    return owner",
            "def scenario():\n    " + self.call(self.reference),
        )
        for source in sources:
            with self.subTest(shape=sources.index(source)):
                self.assertIsNone(secret_finding(self.patch(source), native_patch=True))

    def test_parameter_and_call_reference_variants(self) -> None:
        for key in ("password", "secret", "token"):
            variants = (
                self.call(self.reference, key),
                self.header(self.sentinel, key) + "\n    pass",
                "async " + self.header(self.sentinel, key) + "\n    pass",
                "def binding(" + key + "=" + self.sentinel + ", /):\n    pass",
                "def scenario():\n\t" + self.call(self.reference, key),
            )
            for source in variants:
                with self.subTest(key=key, variant=variants.index(source)):
                    self.assertIsNone(secret_finding(self.patch(source), native_patch=True))

    def test_runtime_generated_tuple_assignment_in_complete_added_file(self) -> None:
        source = "access, " + "secret" + " = secrets.token_hex(16), secrets.token_hex(32)"
        for prefix in ("", "def fixture():\n    "):
            with self.subTest(nested=bool(prefix)):
                self.assertIsNone(secret_finding(self.patch(prefix + source), native_patch=True))

    def test_multiline_keyword_reference_and_runtime_call(self) -> None:
        for key in ("password", "secret", "token"):
            for value in (self.reference, "secrets.token_urlsafe(24)", "secrets.token_urlsafe(\n        24\n    )"):
                for prefix in ("", "def fixture():\n"):
                    source = self.multiline_call(value, key)
                    if prefix:
                        source = prefix + "\n".join("    " + line for line in source.splitlines())
                    with self.subTest(key=key, value=value, nested=bool(prefix)):
                        self.assertIsNone(secret_finding(self.patch(source), native_patch=True))

    def test_line_expression_wrapped_literals_are_not_exempt(self) -> None:
        literal = repr("q" * 24)
        expressions = (
            "credential_factory(" + literal + ")",
            "credential_factory(b" + literal + ")",
            "credential_factory(r" + literal + ")",
            "credential_factory(f" + literal + ")",
            "credential_factory(f'{current_location}')",
            "credential_factory(t'{current_location}')",
            "credential_store[" + literal + "]",
            "credential_store[" + literal + "].value",
            "credential_factory(" + literal + ").value",
            "credential_factory(nested_factory([" + literal + "]))",
            "credential_factory(current_location, fallback=" + literal + ")",
        )
        for key in ("password", "secret", "token"):
            for expression in expressions:
                source = key + "=" + expression
                variants = (source, source + ";", self.patch(source), self.patch(source, "Update"))
                for index, value in enumerate(variants):
                    with self.subTest(key=key, expression=expression, variant=index):
                        finding = secret_finding(value, native_patch=True)
                        self.assertIsNotNone(finding)
                        self.assertNotIn("q" * 24, json.dumps(finding))

    def test_line_expression_literal_free_generation_and_reference_controls(self) -> None:
        expressions = (
            "secrets.token_urlsafe(24)", "credential_factory(current_location)",
            "credential_store[current_location]", "credential_store[current_location].value",
            "os.environ.get(credential_key)", "form.querySelector(selector_reference).value",
        )
        for expression in expressions:
            for ending in ("", ";"):
                source = "token" + "=" + expression + ending
                with self.subTest(expression=expression, ending=ending):
                    self.assertIsNone(secret_finding(source))
                    self.assertIsNone(secret_finding(self.patch(source), native_patch=True))
        self.assertIsNone(secret_finding(self.patch(self.multiline_call(self.reference)), native_patch=True))

    def test_literal_lookup_keys_are_ambiguous_without_resolving_identity(self) -> None:
        for expression in (
            "os.environ.get('DB_PASSWORD')", "os.environ.get('DB_PASSWORD', 'placeholder')",
            "credential_store['CREDENTIAL_KEY']", "form.querySelector('[name=csrfmiddlewaretoken]').value",
        ):
            with self.subTest(expression=expression):
                self.assertIsNotNone(secret_finding("token" + "=" + expression))

    def test_formatted_keyword_and_tuple_values_cannot_use_native_spans(self) -> None:
        for prefix in ("f", "t"):
            expression = "credential_factory(" + prefix + "'{current_location}')"
            with self.subTest(prefix=prefix):
                self.assert_blocked(self.multiline_call(expression))
                self.assert_blocked("access, " + "secret" + " = secrets.token_hex(16), " + expression)

    def test_wrapped_literal_multiline_adjacent_provider_and_coordinate_controls(self) -> None:
        literal = repr("q" * 24)
        unsafe = "token" + "=credential_factory(" + literal + ")"
        safe = "secret" + "=secrets.token_urlsafe(24)"
        sources = (
            "token" + "=credential_factory(\n    " + literal + "\n)",
            self.multiline_call("credential_factory(" + literal + ")"),
            safe + "; " + unsafe, unsafe + "; " + safe, safe + "\n" + unsafe,
            "# " + unsafe, "text = '''\n" + unsafe + "\n'''",
        )
        for source in sources:
            with self.subTest(shape=sources.index(source)):
                self.assert_blocked(source)
        line = "préfixe = 'é'; " + unsafe
        finding = self.assert_blocked(line)
        self.assertEqual((finding["line"], finding["column"]), (3, line.index("token=") + 2))
        for key, rule in (("GITHUB_TOKEN", "github-token"), ("YC_TOKEN", "yc-token")):
            self.assert_blocked(safe + "\n" + key + "=" + "q" * 24, rule)

    def test_multiline_keyword_literals_and_wrappers_remain_screened(self) -> None:
        literal = repr("q" * 24)
        values = (
            literal, "b" + literal, "secrets.token_urlsafe(" + literal + ")",
            "secrets.token_urlsafe(str(" + literal + "))",
            "secrets.token_urlsafe([" + literal + "][0])",
            "secrets.token_urlsafe(bytes(b" + literal + "))",
            "secrets.token_urlsafe(f" + literal + ")",
            "secrets.token_urlsafe(\n        " + literal + "\n    )",
        )
        for value in values:
            with self.subTest(value=value):
                self.assert_blocked(self.multiline_call(value))
        safe = self.multiline_call("secrets.token_urlsafe(24)")
        for source in (
            safe + "\n" + self.call(literal, "token"),
            safe.replace(",\n)", ", token=" + literal + ",\n)"),
            safe.replace(",\n)", ",\n    token=" + literal + ",\n)"),
        ):
            self.assert_blocked(source)

    def test_multiline_keyword_contexts_and_mixed_patch_stay_fail_closed(self) -> None:
        source = self.multiline_call("secrets.token_urlsafe(24)")
        self.assert_blocked(self.patch(source, "Update"))
        self.assertIsNotNone(secret_finding(source))
        self.assertIsNotNone(secret_finding(self.patch(source)))
        for invalid in (
            source[:-1], source + ")", "text = '''\n" + source + "\n'''",
            "\n".join("# " + line for line in source.splitlines()),
            source.replace("secrets.token_urlsafe(24)", "secrets.token_urlsafe(24) + current_location"),
        ):
            self.assert_blocked(invalid)
        update = self.patch("unrelated = 1", "Update").removesuffix("*** End Patch\n")
        added = self.patch(source).removeprefix("*** Begin Patch\n")
        self.assertIsNone(secret_finding(update + added, native_patch=True))
        changed = self.patch(source, "Update").removesuffix("*** End Patch\n")
        self.assert_blocked(changed + added)

    def test_raw_and_byte_prefix_literals_are_screened_without_ast_context(self) -> None:
        canary = "q" * 24
        prefixes = ("b", "B", "r", "R", "br", "bR", "Br", "BR", "rb", "rB", "Rb", "RB")
        for prefix in prefixes:
            for quote in ("'", '"'):
                for key in ("password", "secret", "token"):
                    value = prefix + quote + canary + quote
                    source = self.multiline_call(value, key)
                    with self.subTest(prefix=prefix, quote=quote, key=key):
                        self.assert_blocked(source)
                        self.assert_blocked(self.patch(source, "Update"))
                        finding = secret_finding(key + "=" + value)
                        self.assertIsNotNone(finding)
                        self.assertNotIn(canary, json.dumps(finding))
        # The existing twelve-character threshold and unquoted identifiers are
        # unchanged; prefix recognition requires the immediately following quote.
        for prefix in prefixes:
            self.assertIsNone(secret_finding("token=" + prefix + repr("q" * 11)))
        for identifier in ("b" * 12, "r" * 12, "br" * 6, "rb" * 6):
            self.assertIsNotNone(secret_finding("token=" + identifier))
        for value in ("b'not-a-secret'", "r'example'", "br'<token>'"):
            self.assertIsNone(secret_finding("token=" + value))

    def test_prefixed_literals_adjacent_to_generated_values_and_providers(self) -> None:
        canary = "q" * 24
        safe = self.multiline_call("secrets.token_urlsafe(24)")
        literal = "br" + repr(canary)
        for source in (
            safe + "\n" + self.call(literal, "token"),
            safe.replace(",\n)", ", token=" + literal + ",\n)"),
            safe.replace(",\n)", ",\n    token=" + literal + ",\n)"),
        ):
            self.assert_blocked(source)
        line = "préfixe = 'é'; token=" + literal
        finding = self.assert_blocked(safe + "\n" + line)
        self.assertEqual((finding["line"], finding["column"]), (6, line.index("token=") + 2))
        for key, rule in (("GITHUB_TOKEN", "github-token"), ("YC_TOKEN", "yc-token")):
            self.assert_blocked(safe + "\n" + key + "=" + canary, rule)

    def test_multiline_keyword_utf8_coordinates_and_bounds(self) -> None:
        source = self.multiline_call("secrets.token_urlsafe(24)").replace(
            "    ", "    label='é', ", 1
        )
        self.assertIsNone(secret_finding(self.patch(source), native_patch=True))
        line = source.splitlines()[1].removesuffix(",") + ", token='" + "q" * 24 + "',"
        finding = self.assert_blocked(source.replace(source.splitlines()[1], line))
        self.assertEqual((finding["line"], finding["column"]), (4, line.index("token=") + 2))
        for prefix in ("# invalid \ud800\n", "# boundary\v", "#" + "a" * (1024 * 1024) + "\n"):
            self.assert_blocked(prefix + source)
        self.assert_blocked(source.replace("label='é'", "label='" + "é" * 2050 + "'"))
        for key, rule in (("GITHUB_TOKEN", "github-token"), ("NEBIUS_API_KEY", "nebius-assignment")):
            self.assert_blocked(source + "\n" + key + "=" + "q" * 32, rule)

    def test_protected_read_tuple_assignment_in_complete_added_file(self) -> None:
        source = (
            "ca, " + "token" + " = protected_read(runtime.ca_file, 65536), "
            "protected_read(runtime.token_file, 16384)"
        )
        for prefix in ("", "def fixture():\n    "):
            with self.subTest(nested=bool(prefix)):
                self.assertIsNone(secret_finding(self.patch(prefix + source), native_patch=True))
        self.assert_blocked(self.patch(source, "Update"))
        self.assert_blocked(source.replace("protected_read(runtime.token_file, 16384)", repr("q" * 24)))

    def test_tuple_assignment_exemption_requires_complete_nonliteral_source(self) -> None:
        source = "access, " + "secret" + " = secrets.token_hex(16), secrets.token_hex(32)"
        self.assert_blocked(self.patch(source, "Update"))
        self.assertIsNotNone(secret_finding(source))
        self.assert_blocked("text = '''\n" + source + "\n'''")
        self.assert_blocked("# " + source)
        self.assert_blocked(source.replace("secrets.token_hex(32)", repr("q" * 24)))
        self.assert_blocked(source.replace("access, ", "*access, "))
        self.assert_blocked(source + ", secrets.token_hex(8)")
        self.assert_blocked(source + "; " + "token='" + "q" * 24 + "'")

    def test_tuple_assignment_wrapped_literals_remain_screened(self) -> None:
        source = "access, " + "secret" + " = secrets.token_hex(16), secrets.token_hex(32)"
        literal = repr("q" * 24)
        for expression in ("str(" + literal + ")", "[" + literal + "][0]", "bytes(b" + literal + ")"):
            for prefix in ("", "def fixture():\n    "):
                with self.subTest(expression=expression, nested=bool(prefix)):
                    self.assert_blocked(self.patch(prefix + source.replace("secrets.token_hex(32)", expression)))

    def test_deep_dotted_reference_does_not_recurse_while_spelling(self) -> None:
        source = "access, " + "secret" + " = " + "a." * 700 + "generate(16), secrets.token_hex(32)"
        # Parsing may fail closed on a host with a lower AST recursion bound.
        # Reference spelling must never raise another recursive-walk error.
        secret_finding(self.patch(source), native_patch=True)

    def test_partial_update_and_bare_input_never_establish_source_context(self) -> None:
        call = self.call(self.reference)
        # The existing file could enclose this exact hunk in a multiline
        # string. Its unchanged context is not supplied to the detector.
        update = (
            "*** Begin Patch\n*** Update File: src/module.py\n@@\n-"
            + call + "\n+" + call + "\n*** End Patch\n"
        )
        self.assert_blocked(update)
        self.assert_blocked(update.replace("@@\n", "*** Move to: src/moved.py\n@@\n"))
        self.assert_blocked(self.patch(call, "Update"))
        self.assert_blocked(self.patch(self.header(self.sentinel)))
        for source in (call, self.header(self.sentinel), "echo " + call):
            with self.subTest(kind=source.split()[0]):
                self.assertIsNotNone(secret_finding(source))

    def test_mixed_patch_grants_only_complete_add_body_spans(self) -> None:
        prefix = (
            "*** Begin Patch\n*** Update File: src/adapter.py\n"
            "@@\n-old_name = 1\n+new_name = 1\n"
        )
        added = self.patch(self.call(self.reference)).removeprefix("*** Begin Patch\n")
        self.assertIsNone(secret_finding(prefix + added, native_patch=True))
        changed = prefix.replace("+new_name = 1", "+" + self.call(self.reference))
        self.assert_blocked(changed + added)

    def test_adjacent_generated_literals_are_scanned_independently(self) -> None:
        canary = "q" * 24
        safe = self.call(self.reference)
        assignments = ("token=" + canary, "password='" + canary + "'")
        for assignment in assignments:
            for source in (safe + "; " + assignment, assignment + "; " + safe, safe + "\n" + assignment):
                with self.subTest(position=source.index(assignment), quoted="'" in assignment):
                    finding = self.assert_blocked(source)
                    self.assertNotIn(canary, json.dumps(finding))
        source = "binding(" + "secret=" + self.reference + ", token='" + canary + "')"
        self.assert_blocked(source)
        source = self.header(self.sentinel).replace(
            ", **kwargs", ", token='" + canary + "', **kwargs"
        ) + "\n    pass"
        self.assert_blocked(source)

    def test_quoted_defaults_and_calls_plain_assignments_and_shell_are_denied(self) -> None:
        for value in (self.reference, self.sentinel):
            for quoted in ("'" + value + "'", '"' + value + '"'):
                self.assert_blocked(self.call(quoted))
                self.assert_blocked(self.header(quoted) + "\n    pass")
            plain = "secret=" + value
            for source in (plain, "export " + plain, plain + " command true", "echo " + self.call(value)):
                self.assert_blocked(source)

    def test_malformed_multiline_and_ambiguous_contexts_are_denied(self) -> None:
        call = self.call(self.reference)
        cases = (
            call[:-1],
            call + ")",
            self.header(self.sentinel).replace("*, ", "*,\n    "),
            self.header(self.sentinel)[:-1],
            "text = '" + call + "'",
            "text = '''\n" + call + "\n'''",
            "text = '''\n" + call,
            "# " + call,
            "echo '\n" + call,
            "+" + call,
            "# invalid \ud800\n" + call,
            "# boundary\v" + call,
            self.patch(call).replace("*** End Patch\n", ""),
        )
        for index, source in enumerate(cases):
            with self.subTest(case=index):
                self.assert_blocked(source)

    def test_whole_identifier_span_required(self) -> None:
        for value in (self.reference + ".value", self.reference + ":other", self.reference + "/extra"):
            self.assert_blocked(self.call(value))
        self.assert_blocked(self.call(self.reference) + " # " + "secret=" + self.reference)

    def test_unicode_and_patch_coordinates_are_value_free(self) -> None:
        canary = "q" * 24
        safe = "préfixe = 'é'; " + self.call(self.reference)
        self.assertIsNone(secret_finding(self.patch(safe), native_patch=True))
        line = safe + "; token='" + canary + "'"
        patch = self.patch(line)
        finding = self.assert_blocked(patch)
        self.assertEqual(finding["line"], 3)
        self.assertEqual(finding["column"], line.index("token=") + 2)
        self.assertEqual(finding["source_sha256"], hashlib.sha256((HOOK_DIR / "lib/sdlc_policy.py").read_bytes()).hexdigest())
        self.assertNotIn(canary, json.dumps(finding))
        self.assertNotIn(self.reference, json.dumps(finding))

    def test_context_and_line_bounds_fail_closed(self) -> None:
        self.assert_blocked("prefix = '" + "a" * 4096 + "'; " + self.call(self.reference))
        self.assert_blocked("prefix = '" + "é" * 2050 + "'; " + self.call(self.reference))
        self.assert_blocked("#" + "a" * (1024 * 1024) + "\n" + self.call(self.reference))

    def test_add_looking_text_requires_native_origin(self) -> None:
        patch = self.patch(self.call(self.reference))
        self.assertIsNotNone(secret_finding(patch))
        self.assertIsNone(secret_finding(patch, native_patch=True))

    def test_provider_rules_and_existing_lookup_guards_are_preserved(self) -> None:
        canary = "q" * 32
        for key, rule in (("GITHUB_TOKEN", "github-token"), ("NEBIUS_API_KEY", "nebius-assignment"), ("YC_TOKEN", "yc-token")):
            source = self.call(self.reference) + "; " + key + "=" + canary
            self.assert_blocked(source, rule)
        private_marker = "-----BEGIN " + "PRIVATE KEY-----"
        self.assert_blocked(self.call(self.reference) + "; " + private_marker, "private-key")
        lookup = "const " + "token" + " = form.querySelector('[name=csrfmiddlewaretoken]').value;"
        self.assertIsNotNone(secret_finding(lookup))
        self.assertIsNone(secret_finding(lookup.replace("'[name=csrfmiddlewaretoken]'", "selector_reference")))
        self.assertIsNone(secret_finding("Secret: " + "client_secret" + " plus expires_at, described fields."))
        self.assertIsNone(secret_finding("NEBIUS_PROFILE=public-profile-name"))

    def test_pem_delimiter_literals_in_complete_parser(self) -> None:
        for label in ("PRIVATE KEY", "RSA PRIVATE KEY", "EC PRIVATE KEY", "ENCRYPTED PRIVATE KEY"):
            marker = "-----BEGIN " + label + "-----"
            for prefix in ("", "b", "r", "br", "rb", "B", "R"):
                for quote in ("'", '"'):
                    value = prefix + quote + marker + quote
                    for source in (
                        "def check(raw):\n    return raw.count(" + value + ") == 1",
                        "pairs = ((" + value + ", b'end'),)",
                        "préfixe = 'é'; pairs = ((" + value + ", b'end'),)",
                    ):
                        with self.subTest(label=label, prefix=prefix, quote=quote, source=source):
                            self.assertIsNone(secret_finding(self.patch(source), native_patch=True))

    def test_pem_payloads_and_ambiguous_context_stay_blocked(self) -> None:
        marker = "-----BEGIN " + "PRIVATE KEY-----"
        for value in (
            repr(marker + "\n" + "q" * 64),
            repr(marker + "extra"),
            repr("extra" + marker),
            repr(marker) + " " + repr("q" * 64),
            repr(marker) + " + " + repr("q" * 64),
            "f" + repr(marker),
            "'''" + marker + "'''",
        ):
            with self.subTest(value=value):
                self.assert_blocked("value = " + value, "private-key")
        source = "pairs = ((b" + repr(marker) + ", b'end'),)"
        for value in (source, self.patch(source, "Update"), self.patch(source).replace("*** End Patch", "")):
            with self.subTest(context=value):
                self.assertIsNotNone(secret_finding(value, native_patch=True))
        self.assertIsNotNone(secret_finding(self.patch(source)))
        self.assert_blocked("# " + source, "private-key")
        self.assert_blocked("text = '''\n" + source + "\n'''", "private-key")

    def test_pem_exception_is_exact_and_other_findings_are_preserved(self) -> None:
        marker = "-----BEGIN " + "PRIVATE KEY-----"
        source = "marker = " + repr(marker)
        key_bearing = source + "; value = " + repr(marker + "\n" + "q" * 64)
        result = self.assert_blocked(key_bearing, "private-key")
        self.assertEqual(result["column"], key_bearing.rindex(marker) + 2)
        self.assert_blocked(source + "; token=" + repr("q" * 32))
        self.assert_blocked(source + "; GITHUB_TOKEN=" + "q" * 32, "github-token")
        self.assert_blocked("prefix = '" + "a" * 4096 + "'; " + source, "private-key")
        self.assert_blocked("#" + "a" * (1024 * 1024) + "\n" + source, "private-key")

    def test_chained_cleanup_store_targets(self) -> None:
        for field in ("password", "secret", "token"):
            targets = ("value.key", "value.provider." + field, "value.provider.credential")
            source = " = ".join((*targets, "None"))
            with self.subTest(field=field):
                self.assertIsNone(secret_finding(self.patch(source), native_patch=True))
                self.assertIsNone(secret_finding(self.patch("def clear():\n    " + source), native_patch=True))
                self.assert_blocked(" = ".join((*targets, repr("q" * 32))))
                self.assert_blocked(" = ".join((*targets, "factory(" + repr("q" * 32) + ")")))
                self.assert_blocked(source + "; " + self.call(repr("q" * 32)))
                self.assert_blocked(self.patch(source, "Update"))
                self.assert_blocked("# " + source)
                self.assert_blocked("text = '''\n" + source + "\n''' ")


class NativePatchOriginTests(unittest.TestCase):
    def test_wrapped_literal_denial_preserves_all_tool_origins(self) -> None:
        fixture = hook_tests.LocalHookTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        source = "token" + "=credential_factory(" + repr("q" * 24) + ")"
        patch = "*** Begin Patch\n*** Add File: src/new.py\n+" + source + "\n*** End Patch\n"
        fixture.denied(hook_tests.PRE.evaluate(fixture.payload("apply_patch", values={"patch": patch})))
        for tool, field in (("Write", "content"), ("Edit", "new_string"), ("Bash", "command")):
            with self.subTest(tool=tool):
                fixture.denied(hook_tests.PRE.evaluate(fixture.payload(tool, values={
                    "file_path": str(fixture.task / "src/new.py"), field: source,
                    "native_patch": True,
                })))

    def test_prefixed_literals_are_denied_for_every_tool_origin(self) -> None:
        fixture = hook_tests.LocalHookTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        for prefix in ("b", "r", "br", "rb"):
            source = "result = binding(\n    " + "secret=" + prefix + repr("q" * 24) + ",\n)"
            patch = (
                "*** Begin Patch\n*** Add File: src/new.py\n"
                + "\n".join("+" + line for line in source.splitlines()) + "\n*** End Patch\n"
            )
            fixture.denied(hook_tests.PRE.evaluate(fixture.payload("apply_patch", values={"patch": patch})))
            for tool, field in (("Write", "content"), ("Edit", "new_string"), ("Bash", "command")):
                with self.subTest(prefix=prefix, tool=tool):
                    fixture.denied(hook_tests.PRE.evaluate(fixture.payload(tool, values={
                        "file_path": str(fixture.task / "src/new.py"), field: patch,
                        "native_patch": True,
                    })))

    def test_same_bytes_allowed_only_for_actual_apply_patch_tool(self) -> None:
        fixture = hook_tests.LocalHookTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        sources = (
            "result = binding(" + "secret=" + "current_location" + ")",
            "access, " + "secret" + " = secrets.token_hex(16), secrets.token_hex(32)",
            "ca, " + "token" + " = protected_read(runtime.ca_file, 65536), "
            "protected_read(runtime.token_file, 16384)",
            "result = binding(\n    " + "secret" + "=secrets.token_urlsafe(24),\n)",
            "result = binding(\n    " + "secret" + "=current_location,\n)",
            "pairs = ((" + repr(("-----BEGIN " + "PRIVATE KEY-----").encode()) + ", b'end'),)",
            " = ".join(("value.key", "value.provider.token", "value.provider.service_token", "None")),
        )
        for source in sources:
            patch = (
                "*** Begin Patch\n*** Add File: src/new.py\n"
                + "\n".join("+" + line for line in source.splitlines()) + "\n*** End Patch\n"
            )
            actual = fixture.payload("apply_patch", values={"patch": patch})
            self.assertEqual(hook_tests.PRE.evaluate(actual), {})
            for tool, field in (("Write", "content"), ("Edit", "new_string"), ("Bash", "command")):
                with self.subTest(tool=tool, source=sources.index(source)):
                    payload = fixture.payload(tool, values={
                        "file_path": str(fixture.task / "src/new.py"), field: patch,
                        "native_patch": True,
                    })
                    result = hook_tests.PRE.evaluate(payload)
                    fixture.denied(result)
                    self.assertIn("secret", result["hookSpecificOutput"]["permissionDecisionReason"].lower())


if __name__ == "__main__":
    unittest.main()
