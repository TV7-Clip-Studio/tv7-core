#!/usr/bin/env python3
"""Local stdio MCP adapter for the portable edit tools."""

import argparse
from release_project_client import ReleaseProjects, configured
from project_media_client import ProjectMedia, media_configured
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from portable_edit import execute, validate, within
from portable_edit_batch import render_batch

MAX_MESSAGE = 256_000


def schema(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


STRING = {"type": "string"}
TOOLS = {
    "render_clip_batch": (
        "Render exactly count distinct clips. Supply the overall brief and agent-authored "
        "edit plans, optionally with a prompt per clip. Variations may share cuts and use different FX.",
        {"count": {"type": "integer", "minimum": 1, "maximum": 8}, "brief": STRING,
         "clips": {"type": "array", "minItems": 1, "maxItems": 8,
                   "items": {"type": "object", "required": ["edit"],
                             "properties": {"edit": {"type": "object"}, "prompt": STRING},
                             "additionalProperties": False}}, "output": STRING},
    ),
    "inspect_edit": ("Inspect a saved edit plan and its source timing.", {"plan": STRING}),
    "save_edit": ("Validate and save a new project-relative JSON plan.",
                  {"output": STRING, "draft": {"type": "object"}}),
    "render_preview": ("Render a saved edit as a local MP4.", {"plan": STRING, "output": STRING}),
    "export_timeline": ("Export a saved edit as local FCPXML.", {"plan": STRING, "output": STRING}),
}


RELEASE_TOOLS = {
    "list_release_projects": ("List release packages in the configured creator profile.", {}),
    "get_release_project": ("Read a scoped release package, reviews and date proposals.",
                            {"campaign_id": {"type": "integer", "minimum": 1}}),
    "import_release_package": ("Import project-relative package JSON as metadata. A new revision clears earlier reviews and dates. No cloud media transfer or publishing.",
                               {"package_path": STRING}),
    "propose_release_dates": ("Save two daily proposed dates using the current release version. Does not publish.",
                              {"campaign_id": {"type": "integer", "minimum": 1},
                               "expected_version": {"type": "integer", "minimum": 1},
                               "start_date": {"type": "string", "format": "date"}}),
}


PROJECT_MEDIA_TOOLS = {
    "connect_release_media": ("Connect exact local renders to Engine for Studio playback. Reads configured media roots only; never uploads to cloud.", {"package_path": STRING}),
    "get_producer_settings": ("Read the configured profile's imported creative and release defaults.", {}),
}


def dispatch(root, method, params):
    available = {**TOOLS, **(RELEASE_TOOLS if configured() else {}), **(PROJECT_MEDIA_TOOLS if media_configured() else {})}
    if method == "initialize":
        requested = params.get("protocolVersion")
        supported = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        version = requested if requested in supported else supported[-1]
        return {"protocolVersion": version, "capabilities": {"tools": {}},
                "serverInfo": {"name": "tv7-portable-edit", "version": "0.2.0"}}
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [{"name": name, "description": description,
                           "inputSchema": schema(properties),
                           **({"annotations": {
                               "readOnlyHint": name in ("list_release_projects", "get_release_project"),
                               "destructiveHint": name == "import_release_package",
                               "openWorldHint": True,
                           }} if name in RELEASE_TOOLS else {})}
                          for name, (description, properties) in available.items()]}
    if method != "tools/call":
        raise LookupError("Method not found")

    try:
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or name not in available:
            raise ValueError("Unknown tool")
        if not isinstance(arguments, dict) or set(arguments) != set(available[name][1]):
            raise ValueError("Invalid tool arguments")
        if name in PROJECT_MEDIA_TOOLS:
            media = ProjectMedia()
            result = media.settings() if name == "get_producer_settings" else media.connect(root, **arguments)
        elif name in RELEASE_TOOLS:
            client = ReleaseProjects()
            if name == "list_release_projects":
                result = client.list()
            elif name == "get_release_project":
                result = client.get(**arguments)
            elif name == "import_release_package":
                result = client.import_package(root, **arguments)
                if media_configured():
                    try:
                        result["local_media"] = ProjectMedia().connect(root, **arguments)
                    except (ValueError, OSError):
                        result["local_media"] = {"connected": [], "errors": [{"message": "Package saved; local media connection failed. Retry connect_release_media."}]}
            else:
                result = client.propose(**arguments)
        elif name == "render_clip_batch":
            result = render_batch(root, **arguments)
        elif name == "save_edit":
            draft = arguments["draft"]
            output = within(root, arguments["output"], exists=False)
            if output.suffix != ".json":
                raise ValueError("Choose a new JSON file")
            _, frames = validate(root, draft)
            with TemporaryDirectory(dir=output.parent, prefix=".tv7-") as directory:
                temp = Path(directory) / "draft.json"
                temp.write_text(json.dumps(draft, indent=2) + "\n")
                output.hardlink_to(temp)
            result = {"output": str(output.relative_to(root)), "frames": frames}
        else:
            action = {"inspect_edit": "inspect", "render_preview": "preview",
                      "export_timeline": "fcpxml"}[name]
            result = execute(root, action, arguments["plan"], arguments.get("output"))
        return {"content": [{"type": "text", "text": json.dumps(result)}]}
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        return {"isError": True, "content": [{"type": "text", "text": str(error)}]}


def serve(root):
    while line := sys.stdin.buffer.readline(MAX_MESSAGE + 1):
        if len(line) > MAX_MESSAGE:
            return
        response = {"jsonrpc": "2.0", "id": None}
        try:
            message = json.loads(line)
            if not isinstance(message, dict):
                raise TypeError()
            method = message.get("method")
            params = message.get("params", {})
            response["id"] = message.get("id")
            if message.get("jsonrpc") != "2.0" or not isinstance(method, str):
                raise TypeError()
            if "id" not in message:
                continue
            if not isinstance(params, dict):
                raise TypeError()
            response["result"] = dispatch(root, method, params)
        except LookupError:
            response["error"] = {"code": -32601, "message": "Method not found"}
        except (json.JSONDecodeError, UnicodeDecodeError):
            response["error"] = {"code": -32700, "message": "Invalid JSON"}
        except TypeError:
            response["error"] = {"code": -32600, "message": "Invalid request"}
        print(json.dumps(response), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_dir() or root == Path(root.anchor):
        parser.error("Choose a project directory")
    serve(root)


if __name__ == "__main__":
    main()
