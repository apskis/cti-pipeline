"""The Splunk bridge must refuse unsafe settings and never show the token."""

import importlib.util
import io
import os
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

LAUNCHER = Path(__file__).resolve().parent.parent / "core" / "threatpipe" / "splunk_launcher.py"
spec = importlib.util.spec_from_file_location("splunk_launcher", LAUNCHER)
sl = importlib.util.module_from_spec(spec)
sys.modules["splunk_launcher"] = sl  # dataclasses looks its module up by name
spec.loader.exec_module(sl)

LOCAL = "https://host.docker.internal:8089/services/mcp"
REMOTE = "https://splunk.example.com:8089/services/mcp"
TOKEN = "not-a-real-token"


def env(**extra: str) -> dict[str, str]:
    return {"SPLUNK_MCP_URL": LOCAL, "SPLUNK_MCP_TOKEN": TOKEN, **extra}


class LoadSettings(unittest.TestCase):
    def refuse(self, settings: dict[str, str]) -> str:
        with self.assertRaises(sl.ConfigError) as caught:
            sl.load_settings(settings)
        message = str(caught.exception)
        self.assertNotIn("\n", message)
        self.assertNotIn(TOKEN, message)
        return message

    def test_token_becomes_a_bearer_header_and_tls_is_checked(self) -> None:
        settings = sl.load_settings(env())
        self.assertEqual(settings.authorization, f"Bearer {TOKEN}")
        self.assertTrue(settings.verify_tls)

    def test_pasted_bearer_word_and_windows_line_end_are_forgiven(self) -> None:
        settings = sl.load_settings(env(SPLUNK_MCP_TOKEN=f"Bearer {TOKEN}\r"))
        self.assertEqual(settings.authorization, f"Bearer {TOKEN}")

    def test_auth_header_is_used_as_given_and_the_token_wins(self) -> None:
        only_header = {"SPLUNK_MCP_URL": LOCAL, "AUTH_HEADER": "Splunk abc"}
        self.assertEqual(sl.load_settings(only_header).authorization, "Splunk abc")
        self.assertEqual(sl.load_settings(env(AUTH_HEADER="Splunk abc")).authorization, f"Bearer {TOKEN}")

    def test_vault_is_read_only_when_nothing_else_is_set(self) -> None:
        with mock.patch.object(sl, "_vault_header", return_value="Bearer from-vault") as vault:
            sl.load_settings(env(KEY_VAULT_URL="https://v"))
            vault.assert_not_called()
            settings = sl.load_settings({"SPLUNK_MCP_URL": LOCAL, "KEY_VAULT_URL": "https://v"})
        self.assertEqual(settings.authorization, "Bearer from-vault")

    def test_missing_settings_are_named(self) -> None:
        self.assertIn("SPLUNK_MCP_URL", self.refuse(env(SPLUNK_MCP_URL=" ")))
        self.assertIn("SPLUNK_MCP_TOKEN", self.refuse({"SPLUNK_MCP_URL": LOCAL}))

    def test_unsafe_addresses_are_refused(self) -> None:
        for url in ("ftp://localhost/x", "localhost:8089", "https://u:p@localhost/x",
                    "http://splunk.example.com/services/mcp", "https://[bad"):
            with self.subTest(url=url):
                self.refuse(env(SPLUNK_MCP_URL=url))

    def test_a_broken_token_is_refused_without_repeating_it(self) -> None:
        self.refuse(env(SPLUNK_MCP_TOKEN=f"{TOKEN} {TOKEN}"))
        self.refuse({"SPLUNK_MCP_URL": LOCAL, "AUTH_HEADER": f"Bearer {TOKEN}\nX-Other: 1"})

    def test_unverified_tls_is_for_this_machine_only(self) -> None:
        for host in sl.LOCAL_HOSTS:
            with self.subTest(host=host):
                settings = sl.load_settings(env(SPLUNK_MCP_URL=f"https://{host}:8089/x",
                                                SPLUNK_MCP_VERIFY_TLS="false"))
                self.assertFalse(settings.verify_tls)
        for host in ("splunk.example.com", "localhost.example.com", "10.0.0.5"):
            with self.subTest(host=host):
                self.assertIn(host, self.refuse(env(SPLUNK_MCP_URL=f"https://{host}:8089/x",
                                                    SPLUNK_MCP_VERIFY_TLS="false")))
        self.refuse(env(SPLUNK_MCP_VERIFY_TLS="maybe"))
        self.assertTrue(sl.load_settings(env(SPLUNK_MCP_URL=REMOTE)).verify_tls)


class NeverShowsTheToken(unittest.TestCase):
    def test_repr_hides_it(self) -> None:
        self.assertNotIn(TOKEN, repr(sl.load_settings(env())))

    def test_a_failed_check_hides_it(self) -> None:
        async def fail(_: object) -> list[str]:
            raise ExceptionGroup("wrapped", [RuntimeError(f"bad header Bearer {TOKEN}")])

        err = io.StringIO()
        with mock.patch.object(sl, "list_tools", fail), redirect_stderr(err):
            self.assertEqual(sl.check(sl.load_settings(env())), 1)
        self.assertIn("bad header", err.getvalue())
        self.assertNotIn(TOKEN, err.getvalue())

    def test_a_splunk_without_the_search_tool_fails_the_check(self) -> None:
        async def only_info(_: object) -> list[str]:
            return ["splunk_get_info"]

        err = io.StringIO()
        with mock.patch.object(sl, "list_tools", only_info), redirect_stderr(err):
            self.assertEqual(sl.check(sl.load_settings(env())), 1)
        self.assertIn("splunk_run_query", err.getvalue())

    def test_a_missing_setting_is_one_line_on_stderr(self) -> None:
        err = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), redirect_stderr(err):
            self.assertEqual(sl.main([]), 1)
        self.assertEqual(len(err.getvalue().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
