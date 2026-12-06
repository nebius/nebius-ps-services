"""Offline fixture path boundaries; no server or runtime qualification."""

from __future__ import annotations

import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlencode

SPEC = importlib.util.spec_from_file_location(
    "oidc_fixture_paths", Path(__file__).parents[1] / "fixtures/oidc_profile.py"
)
assert SPEC and SPEC.loader
fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixture)

INVALID_HOSTS = (
    "",
    "unknown.issuer.example.invalid",
    "../approved-login.issuer.example.invalid",
    "/approved-login.issuer.example.invalid",
    "..\\approved-login.issuer.example.invalid",
    "%2e%2e%2fapproved-login.issuer.example.invalid",
    "approved-login.extra.issuer.example.invalid",
    "approved-login.issuer.example.invalid.attacker.invalid",
    "approved-loginissuer.example.invalid",
)


class FixturePathTests(unittest.TestCase):
    def test_declared_hosts_return_catalog_constants(self):
        for case in (*fixture.CASE_IDS, "preflight"):
            for host in (
                case + ".issuer.example.invalid",
                case.upper() + ".ISSUER.EXAMPLE.INVALID.",
            ):
                with self.subTest(host=host):
                    self.assertEqual(fixture.case_id_from_host(host), case)

    def test_unknown_and_malformed_hosts_are_rejected(self):
        for host in INVALID_HOSTS:
            with self.subTest(host=host):
                self.assertIsNone(fixture.case_id_from_host(host))

    def test_rejected_http_hosts_never_reach_filesystem(self):
        for host in INVALID_HOSTS:
            with (
                self.subTest(host=host),
                patch.object(
                    fixture, "case_file", side_effect=AssertionError("unexpected filesystem path")
                ),
                patch.object(
                    fixture, "read_json", side_effect=AssertionError("unexpected file read")
                ),
            ):
                handler = object.__new__(fixture.AuthorityHandler)
                handler.headers = {"Host": host}
                handler.send_error = Mock()
                handler.respond()
                handler.send_error.assert_called_once_with(400)

    def test_issuance_files_are_selected_by_exact_128_bit_code(self):
        class Selected(Exception):
            pass

        for code in ("0" * 32, "0" * 31 + "1", "0123456789abcdef" * 2, "f" * 32):
            with self.subTest(code=code), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                for name in (code, "e" * 32):
                    (root / (name + ".json")).write_text("{}")
                body = urlencode({"code": code}).encode()
                handler = object.__new__(fixture.AuthorityHandler)
                handler.headers = {"Content-Length": str(len(body))}
                handler.rfile = io.BytesIO(body)
                with (
                    patch.object(
                        fixture, "case_file", side_effect=lambda _case, name, root=root: root / name
                    ),
                    patch.object(fixture, "read_json", side_effect=Selected) as read,
                    self.assertRaises(Selected),
                ):
                    handler.token("approved-login", {}, "issuer")
                read.assert_called_once_with(root / (code + ".json"))

    def test_unissued_code_is_never_read(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ("e" * 32 + ".json")).write_text("{}")
            body = urlencode({"code": "f" * 32}).encode()
            handler = object.__new__(fixture.AuthorityHandler)
            handler.headers = {"Content-Length": str(len(body))}
            handler.rfile = io.BytesIO(body)
            with (
                patch.object(fixture, "case_file", side_effect=lambda _case, name: root / name),
                patch.object(
                    fixture, "read_json", side_effect=AssertionError("unexpected file read")
                ),
                self.assertRaises(FileNotFoundError),
            ):
                handler.token("approved-login", {}, "issuer")

    def test_invalid_token_filenames_never_reach_filesystem(self):
        for code in ("", "../secret", "/secret", "..\\secret", "a" * 31, "a" * 33, "g" * 32, "A" * 32, " 1", "-1"):
            with (
                self.subTest(code=code),
                patch.object(
                    fixture, "case_file", side_effect=AssertionError("unexpected filesystem path")
                ),
                patch.object(
                    fixture, "read_json", side_effect=AssertionError("unexpected file read")
                ),
            ):
                body = urlencode({"code": code}).encode()
                handler = object.__new__(fixture.AuthorityHandler)
                handler.headers = {"Content-Length": str(len(body))}
                handler.rfile = io.BytesIO(body)
                handler.send_body = Mock()
                handler.token("approved-login", {}, "issuer")
                handler.send_body.assert_called_once_with(400, b"{}")


if __name__ == "__main__":
    unittest.main()
