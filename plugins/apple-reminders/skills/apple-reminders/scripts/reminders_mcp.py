#!/usr/bin/env python3
# no-report
"""Compact stdlib-only stdio MCP server for Apple Reminders.

Shares the exact fail-closed RemindersService policy gate in reminders_ctl.py so direct MCP tool
calls enforce cloud_lists, private_lists redaction, 6-char ID collision checks, and hidden-Unicode
guards identically to the CLI.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import reminders_ctl

SERVER_NAME = "apple-reminders"
SERVER_VERSION = "0.1.0"
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "reminders_lists",
        "description": "List allowed Apple Reminders lists, open item counts, safe aliases, cloud routing notes, and hidden private/unclassified counts.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "reminders_query",
        "description": "Query reminders in allowed cloud_lists. Returns compact 1-line rows ('id | state | due | pri | list | title') by default to save tokens.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "lists": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list names or aliases; defaults to all cloud_lists.",
                },
                "state": {
                    "type": "string",
                    "enum": ["open", "completed", "all"],
                    "default": "open",
                },
                "due": {
                    "type": "string",
                    "enum": [
                        "any",
                        "overdue",
                        "today",
                        "due-or-overdue",
                        "tomorrow",
                        "7d",
                        "none",
                    ],
                    "default": "any",
                },
                "search": {
                    "type": "string",
                    "description": "Case-insensitive substring filter.",
                },
                "include_notes": {
                    "type": "boolean",
                    "default": False,
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 50,
                },
                "format": {
                    "type": "string",
                    "enum": ["compact", "json"],
                    "default": "compact",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "reminders_get",
        "description": "Fetch full details (notes, URL, recurrence, full UID) for one or more 6-char reminder ID prefixes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "lists": {
                    "type": "array",
                    "items": {"type": "string"},
                },
            },
            "required": ["ids"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reminders_add",
        "description": "Add one or more reminders in a single EventKit commit. Use YYYY-MM-DD for all-day or YYYY-MM-DDTHH:MM for local timed alerts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "list": {"type": "string"},
                            "due": {
                                "type": "string",
                                "description": "YYYY-MM-DD | YYYY-MM-DDTHH:MM | today | tomorrow",
                            },
                            "priority": {
                                "type": "string",
                                "enum": ["none", "high", "medium", "low"],
                            },
                            "recur": {
                                "type": "string",
                                "description": "daily | weekly | biweekly | monthly | yearly | every:N:unit",
                            },
                            "notes": {"type": "string"},
                            "url": {"type": "string"},
                        },
                        "required": ["title"],
                        "additionalProperties": False,
                    },
                },
                "create_list": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["items"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reminders_update",
        "description": "Batch-update or move one or more reminders by 6-char ID prefix without clobbering unset fields.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "title": {"type": "string"},
                "due": {"type": "string"},
                "clear_due": {"type": "boolean"},
                "priority": {
                    "type": "string",
                    "enum": ["none", "high", "medium", "low"],
                },
                "recur": {
                    "type": "string",
                    "description": "daily | weekly | biweekly | monthly | yearly | every:N:unit | none",
                },
                "notes": {"type": "string"},
                "clear_notes": {"type": "boolean"},
                "url": {"type": "string"},
                "clear_url": {"type": "boolean"},
                "to_list": {"type": "string"},
                "completed": {"type": "boolean"},
                "create_list": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["ids"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reminders_complete",
        "description": "Mark one or more reminders complete (or undo completion) by 6-char ID prefix in one commit.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "undo": {"type": "boolean", "default": False},
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["ids"],
            "additionalProperties": False,
        },
    },
    {
        "name": "reminders_delete",
        "description": "Delete one or more reminders by explicit 6-char ID prefix (supports dry_run).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["ids"],
            "additionalProperties": False,
        },
    },
]


def _text_result(text: str, *, is_error: bool = False) -> dict[str, Any]:
    res: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if is_error:
        res["isError"] = True
    return res


def _require_list_arg(
    value: Any, field: str, *, required: bool = False
) -> list[Any] | None:
    if value is None:
        if required:
            raise ValueError(f"'{field}' must be a JSON array.")
        return None
    if not isinstance(value, list):
        raise ValueError(f"'{field}' must be a JSON array.")  # noqa: TRY004
    return value


def dispatch_tool_call(
    name: str,
    arguments: dict[str, Any] | None,
    *,
    policy_path: Path | None = None,
    backend: Callable[
        [dict[str, Any]], dict[str, Any]
    ] = reminders_ctl.invoke_eventkit_backend,
) -> dict[str, Any]:
    if arguments is not None and not isinstance(arguments, dict):
        return _text_result(
            "ERROR: tool arguments must be a JSON object.", is_error=True
        )
    args = arguments or {}
    try:
        policy = reminders_ctl.load_policy(policy_path)
        # MCP sessions always run in cloud-safe mode (local_private=False).
        svc = reminders_ctl.RemindersService(
            policy, backend=backend, local_private=False
        )

        if name == "reminders_lists":
            res = svc.list_calendars()
            lines = [
                f"{'*' if e['is_default'] else ' '} {e['open_count']:>3} open | {e['title']}"
                for e in res["lists"]
            ]
            if not res["policy_exists"]:
                lines.append(f"[policy missing at {res['policy_path']}]")
            if res["private_hidden_count"]:
                lines.append(f"[hidden: {res['private_hidden_count']} private list(s)]")
            if res["unclassified_hidden_count"]:
                lines.append(
                    f"[hidden: {res['unclassified_hidden_count']} unclassified list(s) — classify in {res['policy_path']}]"
                )
            if res["aliases"]:
                pairs = ", ".join(
                    f"{k}->{v}" for k, v in sorted(res["aliases"].items())
                )
                lines.append(f"aliases: {pairs}")
            if res.get("routing_notes"):
                lines.append("routing_notes:")
                lines.append(res["routing_notes"])
            return _text_result("\n".join(lines) if lines else "(no visible lists)")

        if name == "reminders_query":
            lists = _require_list_arg(args.get("lists"), "lists")
            res = svc.query(
                lists=lists,
                state=str(args.get("state") or "open"),
                due=str(args.get("due") or "any"),
                search=str(args.get("search") or ""),
                limit=int(args.get("limit") or 50),
            )
            if args.get("format") == "json":
                return _text_result(json.dumps(res, indent=2))
            include_notes = bool(args.get("include_notes"))
            lines = [
                reminders_ctl.format_compact_row(it, include_notes=include_notes)
                for it in res["items"]
            ]
            if not lines:
                lines.append("(no matching reminders)")
            elif res["truncated"]:
                lines.append(
                    f"(showing {res['returned']} of {res['total_matched']} matches)"
                )
            return _text_result("\n".join(lines))

        if name == "reminders_get":
            ids = _require_list_arg(args.get("ids"), "ids", required=True)
            lists = _require_list_arg(args.get("lists"), "lists")
            assert ids is not None
            items = svc.get_by_ids(ids, lists=lists)
            return _text_result(json.dumps({"items": items}, indent=2))

        if name == "reminders_add":
            raw_items = _require_list_arg(args.get("items"), "items", required=True)
            assert raw_items is not None
            if not all(isinstance(it, dict) for it in raw_items):
                raise ValueError("Each item in 'items' must be a JSON object.")
            res = svc.add_items(
                raw_items,
                create_list=bool(args.get("create_list")),
                dry_run=bool(args.get("dry_run")),
            )
            if res["dry_run"]:
                lines = [
                    f"[dry-run add] {p['list']} | {p['title']}" for p in res["planned"]
                ]
            else:
                lines = [reminders_ctl.format_compact_row(it) for it in res["items"]]
            return _text_result("\n".join(lines))

        if name == "reminders_update":
            ids = _require_list_arg(args.get("ids"), "ids", required=True)
            assert ids is not None
            patch = {
                k: args[k]
                for k in (
                    "title",
                    "due",
                    "clear_due",
                    "priority",
                    "recur",
                    "notes",
                    "clear_notes",
                    "url",
                    "clear_url",
                    "to_list",
                    "completed",
                )
                if k in args
            }
            res = svc.update_items(
                ids,
                patch,
                create_list=bool(args.get("create_list")),
                dry_run=bool(args.get("dry_run")),
            )
            shown = res["targets"] if res["dry_run"] else res["items"]
            prefix = "[dry-run update] " if res["dry_run"] else ""
            return _text_result(
                "\n".join(prefix + reminders_ctl.format_compact_row(it) for it in shown)
            )

        if name == "reminders_complete":
            ids = _require_list_arg(args.get("ids"), "ids", required=True)
            assert ids is not None
            res = svc.update_items(
                ids,
                {"completed": not bool(args.get("undo"))},
                dry_run=bool(args.get("dry_run")),
            )
            shown = res["targets"] if res["dry_run"] else res["items"]
            prefix = "[dry-run] " if res["dry_run"] else ""
            return _text_result(
                "\n".join(prefix + reminders_ctl.format_compact_row(it) for it in shown)
            )

        if name == "reminders_delete":
            ids = _require_list_arg(args.get("ids"), "ids", required=True)
            assert ids is not None
            res = svc.delete_items(
                ids,
                dry_run=bool(args.get("dry_run")),
            )
            prefix = "[dry-run delete] " if res["dry_run"] else "[deleted] "
            return _text_result(
                "\n".join(
                    prefix + reminders_ctl.format_compact_row(it) for it in res["items"]
                )
            )

        return _text_result(f"Unknown tool: {name}", is_error=True)

    except subprocess.TimeoutExpired as exc:
        return _text_result(
            f"ERROR: EventKit helper timed out ({exc}); check current reminder state before retrying.",
            is_error=True,
        )
    except (
        reminders_ctl.PolicyError,
        reminders_ctl.ValidationError,
        reminders_ctl.BackendError,
        ValueError,
        TypeError,
        AttributeError,
        OSError,
    ) as exc:
        return _text_result(f"ERROR: {exc}", is_error=True)


def handle_rpc_message(
    msg: dict[str, Any],
    *,
    policy_path: Path | None = None,
    backend: Callable[
        [dict[str, Any]], dict[str, Any]
    ] = reminders_ctl.invoke_eventkit_backend,
) -> dict[str, Any] | None:
    method = msg.get("method")
    msg_id = msg.get("id")
    raw_params = msg.get("params")

    if msg_id is None:
        return None

    if raw_params is not None and not isinstance(raw_params, dict):
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "error": {"code": -32602, "message": "Invalid params: expected object"},
        }
    params: dict[str, Any] = raw_params or {}

    if method == "initialize":
        client_ver = str(params.get("protocolVersion") or DEFAULT_PROTOCOL_VERSION)
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": client_ver,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }

    if method == "ping":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {}}

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        if not params.get("name"):
            return {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32602, "message": "Missing tool name"},
            }
        tool_res = dispatch_tool_call(
            str(params["name"]),
            params.get("arguments"),
            policy_path=policy_path,
            backend=backend,
        )
        return {"jsonrpc": "2.0", "id": msg_id, "result": tool_res}

    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio() -> int:
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer

    while True:
        first_line = stdin.readline()
        if not first_line:
            return 0
        stripped = first_line.strip()
        if not stripped:
            continue

        use_headers = first_line.lower().startswith(b"content-length:")
        if use_headers:
            raw_len = first_line.split(b":", 1)[1].strip()
            while True:
                hdr = stdin.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break
            try:
                length = int(raw_len)
            except ValueError:
                continue
            if length <= 0:
                continue
            body = stdin.read(length)
        else:
            body = stripped

        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue

        try:
            reply = handle_rpc_message(payload)
        except Exception as exc:  # noqa: BLE001
            msg_id = payload.get("id")
            if msg_id is None:
                continue
            reply = {
                "jsonrpc": "2.0",
                "id": msg_id,
                "error": {"code": -32603, "message": f"Internal error: {exc}"},
            }
        if reply is None:
            continue
        encoded = json.dumps(reply, separators=(",", ":")).encode("utf-8")
        if use_headers:
            stdout.write(f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii"))
            stdout.write(encoded)
        else:
            stdout.write(encoded + b"\n")
        stdout.flush()


if __name__ == "__main__":
    raise SystemExit(serve_stdio())
