import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from portable_edit_mcp import dispatch
from release_project_client import MAX_PACKAGE, MAX_RESPONSE, ReleaseProjects

CONFIG = {"TV7_BACKEND_URL": "http://127.0.0.1:8000", "TV7_ACCESS_TOKEN": "fixture-token",
          "TV7_CREATOR_PROFILE_ID": "example-profile"}


def record(profile="example-profile"):
    return {"id": 7, "creator_profile_id": profile, "version": 2, "execution": "planning_only"}


class Response:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, size):
        return self.body[:size]


class ReleaseProjectsTest(unittest.TestCase):
    def test_release_tools_are_opt_in(self):
        with patch.dict(os.environ, {}, clear=True):
            names = {tool["name"] for tool in dispatch(Path("."), "tools/list", {})["tools"]}
            self.assertNotIn("list_release_projects", names)
            self.assertIn("render_clip_batch", names)
        with patch.dict(os.environ, CONFIG):
            names = {tool["name"] for tool in dispatch(Path("."), "tools/list", {})["tools"]}
            self.assertIn("import_release_package", names)
            self.assertNotIn("publish", names)
            tools = {tool["name"]: tool for tool in dispatch(Path("."), "tools/list", {})["tools"]}
            self.assertTrue(tools["list_release_projects"]["annotations"]["readOnlyHint"])
            self.assertTrue(tools["import_release_package"]["annotations"]["destructiveHint"])

    def test_scope_and_compare_and_swap_are_preserved(self):
        with patch.dict(os.environ, CONFIG), patch.object(ReleaseProjects, "request") as request:
            request.side_effect = [record(), record()]
            result = ReleaseProjects().propose(7, 2, "2026-12-01")
            self.assertEqual(result["execution"], "planning_only")
            self.assertEqual(request.call_args_list[0].args, ("/api/v1/campaigns/7",))
            self.assertEqual(request.call_args_list[1].args, (
                "/api/v1/campaigns/7/propose", {"expected_version": 2, "start_date": "2026-12-01"}))
            request.reset_mock()
            request.side_effect = [record("another-profile")]
            with self.assertRaisesRegex(ValueError, "outside"):
                ReleaseProjects().propose(7, 2, "2026-12-01")
            self.assertEqual(request.call_count, 1, "Cross-profile writes must never be sent")

    def test_import_stays_under_root_and_binds_configured_profile(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, CONFIG), \
                patch.object(ReleaseProjects, "request", return_value=record()) as request:
            root = Path(directory).resolve()
            (root / "release.json").write_text('{"title":"Neutral example"}')
            client = ReleaseProjects()
            client.import_package(root, "release.json")
            self.assertEqual(request.call_args.args[1]["creator_profile_id"], "example-profile")
            for path in ("../outside.json", str(root / "release.json")):
                with self.assertRaises((ValueError, OSError)):
                    client.import_package(root, path)
            (root / "large.json").write_bytes(b" " * (MAX_PACKAGE + 1))
            with self.assertRaisesRegex(ValueError, "512 KiB"):
                client.import_package(root, "large.json")

    def test_origin_validation_prevents_cleartext_remote_credentials(self):
        for origin in ("http://example.com", "https://user:password@example.com",
                       "https://example.com/?token=value", "file:///tmp/backend", "https://example.com/api"):
            with self.subTest(origin=origin), patch.dict(os.environ, {**CONFIG, "TV7_BACKEND_URL": origin}):
                with self.assertRaises(ValueError):
                    ReleaseProjects()

    def test_http_errors_are_redacted_and_response_size_is_bounded(self):
        with patch.dict(os.environ, CONFIG):
            client = ReleaseProjects()
            with patch.object(client.opener, "open", side_effect=HTTPError(client.base, 409, "fixture-token", {}, None)):
                with self.assertRaisesRegex(ValueError, "conflict") as error:
                    client.get(7)
                self.assertNotIn("fixture-token", str(error.exception))
            with patch.object(client.opener, "open", return_value=Response(b" " * (MAX_RESPONSE + 1))):
                with self.assertRaisesRegex(ValueError, "limit"):
                    client.get(7)

    def test_transport_uses_bearer_and_rejects_redirects(self):
        with patch.dict(os.environ, CONFIG):
            client = ReleaseProjects()
            with patch.object(client.opener, "open", return_value=Response(json.dumps(record()).encode())) as opened:
                client.get(7)
                request = opened.call_args.args[0]
                self.assertEqual(request.get_header("Authorization"), "Bearer fixture-token")
                self.assertEqual(request.method, "GET")
            redirect = next(handler for handler in client.opener.handlers if type(handler).__name__ == "NoRedirect")
            self.assertIsNone(redirect.redirect_request(None, None, 302, "Found", {}, "https://elsewhere.example"))

    def test_invalid_arguments_and_foreign_list_are_rejected(self):
        with patch.dict(os.environ, CONFIG), patch.object(ReleaseProjects, "request", return_value=[record("other")]):
            client = ReleaseProjects()
            with self.assertRaisesRegex(ValueError, "outside"):
                client.list()
            for identifier in (True, "7", -1):
                with self.assertRaises(ValueError):
                    client.get(identifier)
            for start in ("20261201", "2026-02-30", 3):
                with self.assertRaises(ValueError):
                    client.propose(7, 2, start)
