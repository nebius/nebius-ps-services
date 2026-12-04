"""Sensitive material must not inherit a neighboring placeholder exemption."""

import json
import unittest

from workflow_security import SensitiveTextStream, contains_sensitive, python_reference_spans


class SensitiveTextTests(unittest.TestCase):
    def test_annotation_only_symbol_is_not_a_credential_value(self):
        source = "secret: ProtectedLocation | None\n"
        self.assertTrue(contains_sensitive(source))
        self.assertFalse(contains_sensitive(source, reference_spans=python_reference_spans(source)))

    def test_annotation_span_cannot_exempt_initialized_or_other_assignment(self):
        for source in (
            "secret: ProtectedLocation = '" + "A" * 24 + "'\n",
            "secret: ProtectedLocation | None\ntoken = '" + "B" * 24 + "'\n",
        ):
            self.assertTrue(contains_sensitive(source, reference_spans=python_reference_spans(source)))

    def test_standard_field_list_prose_is_not_a_literal(self):
        field = "client_secret"
        prose = "Secret: " + field + " plus future declared_expires_at, labeled administrator-supplied."
        for text in (prose, json.dumps({"description": prose}), "/** " + prose + " */"):
            with self.subTest(container=text[:12]):
                self.assertFalse(contains_sensitive(text))
                raw = text.encode()
                for split in range(len(raw) + 1):
                    screen = SensitiveTextStream()
                    screen.feed(raw[:split])
                    screen.feed(raw[split:])
                    self.assertFalse(screen.finish())

    def test_field_prose_requires_exact_unquoted_colon_and_field_context(self):
        field = "client_secret"
        context = " plus future declared_expires_at, labeled administrator-supplied."
        cases = [
            "Secret: " + field,
            "Secret=" + field + context,
            "Secret: '" + field + "'" + context,
            'Secret: "' + field + '"' + context,
            "Password: " + field + context,
            "Token: " + field + context,
            "Secret: " + field + " plus a word.",
            "Secret: " + field + " plus future declared_expires_at_extra",
        ]
        for value in (field.upper(), "x" + field, field + "_x", "custom_secret", "A" * 20):
            cases.append("Secret: " + value + context)
        for index, text in enumerate(cases):
            with self.subTest(case=index):
                self.assertTrue(contains_sensitive(text))

    def test_field_prose_never_hides_another_assignment(self):
        prose = "Secret: " + "client_secret" + " plus expires_at, described fields. "
        for sensitive in (
            "password=" + "A" * 20,
            "token='" + "B" * 20 + "'",
            "GITHUB_TOKEN=" + "g" * 30,
        ):
            for text in (prose + sensitive, sensitive + " " + prose):
                self.assertTrue(contains_sensitive(text))
                raw = text.encode()
                for split in range(len(raw) + 1):
                    screen = SensitiveTextStream()
                    screen.feed(raw[:split])
                    screen.feed(raw[split:])
                    self.assertTrue(screen.finish())

    def test_placeholder_words_do_not_hide_other_values(self):
        synthetic = "A" * 20
        for text in (
            "example: password=" + synthetic,
            "token=placeholder; password=" + synthetic,
            "password=" + synthetic + " # redacted example",
            "example: https://service.internal/diagnostics",
            "example: -----BEGIN PRIVATE KEY-----",
        ):
            with self.subTest(case=text.split(":", 1)[0]):
                self.assertTrue(contains_sensitive(text))

    def test_placeholder_values_and_dynamic_lookups_remain_allowed(self):
        for text in (
            "token=placeholder",
            "password=not-a-secret",
            "secret='redacted'",
            "token = client.cookies['csrf']",
        ):
            with self.subTest(text=text):
                self.assertFalse(contains_sensitive(text))

    def test_dynamic_keyword_arguments_allow_one_trailing_separator(self):
        for expression in (
            'os.environ.get("DB_PASSWORD", "placeholder")',
            'client.cookies["csrf"]',
            'client.cookies["csrf"].value',
        ):
            for separator in (",", ";"):
                with self.subTest(expression=expression, separator=separator):
                    self.assertFalse(
                        contains_sensitive(f"+    password={expression}{separator}")
                    )

    def test_separator_normalization_preserves_literal_and_ambiguity_guards(self):
        synthetic = "A" * 20
        for rhs in (
            synthetic + ",",
            '"' + synthetic + '",',
            "os.environ.get(",
            'os.environ.get("DB_PASSWORD"),,',
            'os.environ.get("DB_PASSWORD"),;',
            'os.environ.get("DB_PASSWORD");,',
            'os.environ.get("DB_PASSWORD"), "' + synthetic + '",',
            'os.environ.get("DB_PASSWORD"), token=' + synthetic,
        ):
            with self.subTest(rhs=rhs):
                self.assertTrue(contains_sensitive("password=" + rhs))


if __name__ == "__main__":
    unittest.main()
