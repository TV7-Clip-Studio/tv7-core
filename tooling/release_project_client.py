"""Bounded, profile-scoped Backend calls for the local portable MCP bridge."""

from datetime import date
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from portable_edit import within

MAX_PACKAGE = 512 * 1024
MAX_RESPONSE = 2 * 1024 * 1024


def configured():
    return all(os.environ.get(key, "").strip() for key in (
        "TV7_BACKEND_URL", "TV7_ACCESS_TOKEN", "TV7_CREATOR_PROFILE_ID"))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ReleaseProjects:
    def __init__(self):
        if not configured():
            raise ValueError("Release tools require Backend URL, access token and creator profile configuration")
        base = os.environ["TV7_BACKEND_URL"].rstrip("/")
        parsed = urlsplit(base)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or
                parsed.username or parsed.password or parsed.query or parsed.fragment or
                parsed.path not in ("", "/") or
                (parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"))):
            raise ValueError("Backend must be an HTTPS origin or a loopback HTTP origin")
        self.base = base
        self.token = os.environ["TV7_ACCESS_TOKEN"].strip()
        self.profile = os.environ["TV7_CREATOR_PROFILE_ID"].strip()
        if any(c in self.token for c in "\r\n") or len(self.profile) > 80:
            raise ValueError("Invalid release tool configuration")
        self.opener = build_opener(NoRedirect())

    def request(self, path, payload=None):
        request = Request(self.base + path, method="POST" if payload is not None else "GET",
                          data=json.dumps(payload).encode() if payload is not None else None,
                          headers={"Authorization": "Bearer " + self.token,
                                   "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with self.opener.open(request, timeout=20) as response:
                body = response.read(MAX_RESPONSE + 1)
        except HTTPError as error:
            messages = {401: "Sign in again and refresh the configured access token",
                        403: "Release project access denied", 404: "Release project not found",
                        409: "Release version or reservation conflict; read the project again",
                        422: "Release package or proposal failed Backend validation"}
            raise ValueError(messages.get(error.code, "Backend release request failed") +
                             f" (HTTP {error.code})") from None
        except (URLError, TimeoutError, OSError):
            raise ValueError("Backend release service could not be reached") from None
        if len(body) > MAX_RESPONSE:
            raise ValueError("Backend release response exceeds the local limit")
        try:
            return json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise ValueError("Backend returned an invalid release response") from None

    def scoped(self, record):
        if not isinstance(record, dict) or record.get("creator_profile_id") != self.profile:
            raise ValueError("Release project is outside the configured creator profile")
        return record

    def list(self):
        rows = self.request("/api/v1/campaigns?" + urlencode({"creator_profile_id": self.profile}))
        if not isinstance(rows, list):
            raise ValueError("Backend returned an invalid release list")
        return [self.scoped(row) for row in rows]

    def get(self, campaign_id):
        if type(campaign_id) is not int or campaign_id < 1:
            raise ValueError("Choose a positive release project ID")
        return self.scoped(self.request(f"/api/v1/campaigns/{campaign_id}"))

    def import_package(self, root, package_path):
        path = within(root, package_path)
        if path.suffix.lower() != ".json":
            raise ValueError("Choose a project-relative JSON release package")
        with path.open("rb") as file:
            body = file.read(MAX_PACKAGE + 1)
        if len(body) > MAX_PACKAGE:
            raise ValueError("Release package exceeds 512 KiB")
        try:
            package = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise ValueError("Choose a valid JSON release package") from None
        if not isinstance(package, dict):
            raise ValueError("Release package must be an object")
        return self.scoped(self.request("/api/v1/campaigns", {
            "creator_profile_id": self.profile, "package": package,
        }))

    def propose(self, campaign_id, expected_version, start_date):
        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("Use the current positive release version")
        if not isinstance(start_date, str):
            raise ValueError("Use a YYYY-MM-DD start date")
        try:
            if date.fromisoformat(start_date).isoformat() != start_date:
                raise ValueError()
        except ValueError:
            raise ValueError("Use a YYYY-MM-DD start date") from None
        self.get(campaign_id)  # Never mutate a campaign in a different configured profile.
        return self.scoped(self.request(f"/api/v1/campaigns/{campaign_id}/propose", {
            "expected_version": expected_version, "start_date": start_date,
        }))
