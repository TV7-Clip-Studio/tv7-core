"""Local Engine handoff. Only read media below explicitly configured roots."""
import itertools
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from release_project_client import NoRedirect, MAX_PACKAGE, MAX_RESPONSE
from portable_edit import within


def media_configured():
    return bool(os.environ.get("TV7_ENGINE_URL", "").strip())


class ProjectMedia:
    def __init__(self):
        self.base = os.environ.get("TV7_ENGINE_URL", "").rstrip("/")
        parsed = urlsplit(self.base)
        if parsed.scheme not in ("http", "https") or parsed.hostname not in ("127.0.0.1", "localhost", "::1") or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
            raise ValueError("Engine must be a loopback origin")
        self.token = os.environ.get("TV7_ENGINE_TOKEN", "").strip()
        if any(ord(char) < 33 or ord(char) > 126 for char in self.token):
            raise ValueError("Invalid Engine token configuration")
        self.opener = build_opener(NoRedirect())

    def request(self, path, data=None, headers=None):
        configured_headers = {"Authorization": "Bearer " + self.token} if self.token else {}
        request = Request(self.base + path, data=data, headers={**configured_headers, **(headers or {})})
        try:
            with self.opener.open(request, timeout=120) as response:
                body = response.read(MAX_RESPONSE + 1)
        except HTTPError as error:
            raise ValueError(f"Engine media request failed (HTTP {error.code})") from None
        except (URLError, TimeoutError, OSError):
            raise ValueError("Engine media service unavailable") from None
        if len(body) > MAX_RESPONSE:
            raise ValueError("Engine response exceeds limit")
        return json.loads(body)

    def settings(self):
        profile = os.environ.get("TV7_CREATOR_PROFILE_ID", "").strip()
        if not profile:
            raise ValueError("Configure one creator profile before reading settings")
        workspace = self.request("/v1/workspace")
        for item in workspace["profiles"]:
            if item["id"] == profile:
                return {"creator_profile_id": profile, "producer_settings": item.get("producerSettings")}
        raise ValueError("Configured creator profile not found")

    def connect(self, root, package_path):
        path = within(root, package_path)
        with path.open("rb") as file:
            body = file.read(MAX_PACKAGE + 1)
        if len(body) > MAX_PACKAGE:
            raise ValueError("Release package exceeds 512 KiB")
        package = json.loads(body)
        if not isinstance(package, dict):
            raise ValueError("Expected a release package object")
        roots = [root]
        extra = json.loads(os.environ.get("TV7_MEDIA_ALLOWED_ROOTS", "[]"))
        if not isinstance(extra, list) or len(extra) > 10 or any(not isinstance(p, str) or not Path(p).is_absolute() for p in extra):
            raise ValueError("Configure at most ten explicit absolute media roots")
        roots.extend(Path(p).resolve(strict=True) for p in extra)
        if any(allowed == Path(allowed.anchor) for allowed in roots):
            raise ValueError("Do not grant a filesystem root")
        assets = package.get("assets", [])
        if not isinstance(assets, list) or len(assets) > 100:
            raise ValueError("Expected a bounded release asset list")
        report = {"connected": [], "errors": []}
        for asset in assets:
            if not isinstance(asset, dict):
                raise ValueError("Invalid asset metadata")
            if asset.get("role") not in ("master", "clip"):
                continue
            identifier = asset.get("asset_id", "unknown")
            try:
                checksum = asset.get("sha256", "")
                if not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum):
                    raise ValueError("Invalid media checksum")
                uri = asset.get("uri")
                if not isinstance(uri, str) or uri.startswith(("http:", "https:")):
                    raise ValueError("Choose local producer media")
                source = Path(uri)
                if not source.is_absolute():
                    source = root / source
                source = source.resolve(strict=True)
                if not any(source.is_relative_to(allowed) and source != allowed for allowed in roots):
                    raise ValueError("Media is outside the configured roots")
                size = source.stat().st_size
                if source.suffix.lower() not in (".mp4", ".m4v") or not source.is_file() or size <= 0 or size > 512 * 1024 * 1024:
                    raise ValueError("Expected an MP4 render below 512 MiB")
                boundary = "tv7-project-media"
                prefix = f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="render.mp4"\r\nContent-Type: video/mp4\r\n\r\n'.encode()
                suffix = f"\r\n--{boundary}--\r\n".encode()
                with source.open("rb") as file:
                    chunks = iter(lambda: file.read(1024 * 1024), b"")
                    self.request("/v1/project-assets/" + checksum, itertools.chain((prefix,), chunks, (suffix,)), {
                        "Content-Type": "multipart/form-data; boundary=" + boundary,
                        "Content-Length": str(len(prefix) + size + len(suffix)),
                    })
                report["connected"].append(identifier)
            except (ValueError, OSError) as error:
                message = str(error) if isinstance(error, ValueError) else "Local media is missing or unreadable"
                report["errors"].append({"asset_id": identifier, "message": message})
        return report
