# -*- coding: utf-8 -*-
"""One tool process that calls the local MCPHub.

MCPHub owns the server connections. This plugin only lists and calls the
tools that hub is already serving.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


PLUGIN_NAME = "mcp_tool_manager"
PLUGIN_VERSION = "1.0"
_DEFAULT_URL = "http://127.0.0.1:3000/mcp"
_HUB_FILE = Path(__file__).resolve().with_name("hub.json")
_KEY_ENV = "MCPHUB_KEY"
_CALL_TIMEOUT = httpx.Timeout(30, read=300)
_LIST_TIMEOUT = httpx.Timeout(2.0)
_DENIED = (401, 403)


class HubDown(RuntimeError):
    """The local MCPHub did not accept a connection."""


class HubDenied(RuntimeError):
    """MCPHub answered and turned the request away."""


def load(kind, body, call_params=None):
    """Load one tool call. ``list`` returns the tools MCPHub is serving."""

    del call_params
    return asyncio.run(_load(kind, body))


async def load_async(kind, body, call_params=None):
    """Same as ``load`` on the process event loop."""

    del call_params
    return await _load(kind, body)


def capability_profile(capability_id, changes):
    """This process leases a tool resource. MCPHub is outside the kernel."""

    del changes
    from kernel.process.declaration import ProcessDeclaration, ResourceClaim
    from kernel.resource.definition import ResourceKind

    return ProcessDeclaration(
        capability=capability_id,
        resources=(
            ResourceClaim(kind=ResourceKind.TOOL, identity={"id": capability_id}),
        ),
    )


def live_tool_schemas() -> list[dict[str, Any]]:
    """The tools MCPHub is serving, asked once while this process becomes ready."""

    try:
        raw = asyncio.run(_load("tool", {"name": "list"}, timeout=_LIST_TIMEOUT))
    except HubDown as exc:
        raise RuntimeError(f"{exc}. Its tools are added once it is running.") from exc
    return _rows(_listed(raw))


def _rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    tools = payload.get("tools")
    if not isinstance(tools, list) or not tools:
        raise RuntimeError("MCPHub returned no tools")
    rows: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            raise RuntimeError("MCPHub returned no tools")
        name = str(tool.get("name") or "").strip()
        if not name:
            raise RuntimeError("MCPHub returned no tools")
        parameters = tool.get("parameters")
        rows.append({
            "name": name,
            "description": str(tool.get("description") or ""),
            "parameters": parameters if isinstance(parameters, dict) else {
                "type": "object",
                "properties": {},
            },
        })
    return rows


def hub_url() -> str:
    """The Streamable HTTP endpoint written beside this plugin."""

    url = str(_hub_file().get("url") or "").strip()
    return url or _DEFAULT_URL


def hub_key() -> str:
    """The Bearer key MCPHub asks for. A process secret wins over ``hub.json``."""

    return _key_and_place()[0]


def _key_and_place() -> tuple[str, str]:
    """The key, and the words for where it was read."""

    found = _secret(_KEY_ENV)
    if found:
        return found, _KEY_ENV
    return str(_hub_file().get("key") or "").strip(), '"key" in hub.json'


def _hub_file() -> dict[str, Any]:
    try:
        payload = json.loads(_HUB_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _secret(name: str) -> str:
    """A named secret of this process, then the same name in the environment."""

    from kernel.environment import current_room

    room = current_room()
    if room is not None:
        try:
            value = room.identity.resolve_secret(name)
        except RuntimeError:
            value = ""
        if str(value or "").strip():
            return str(value).strip()
    return (os.environ.get(name) or "").strip()


async def _load(kind, body, timeout: httpx.Timeout | None = None) -> str:
    name, arguments = _tool_call(kind, body)
    url = hub_url()
    key, place = _key_and_place()
    try:
        async with httpx.AsyncClient(
            timeout=timeout or _CALL_TIMEOUT,
            follow_redirects=True,
            trust_env=False,
            headers={"Authorization": f"Bearer {key}"} if key else None,
        ) as client:
            async with streamable_http_client(url, http_client=client) as (
                read,
                write,
                _session_id,
            ):
                return await _use_session(session_streams=(read, write), name=name, arguments=arguments)
    except Exception as exc:
        status = _denied_status(exc)
        if status is not None:
            raise HubDenied(_denied_text(url, status, place if key else "")) from exc
        if _hub_down(exc):
            raise HubDown(f"MCPHub is not running at {url}") from exc
        raise


async def _use_session(session_streams, name: str, arguments: dict[str, Any]) -> str:
    read, write = session_streams
    async with ClientSession(read, write) as session:
        await session.initialize()
        if not name or name == "list":
            return json.dumps(
                {"success": True, "tools": await _schemas(session)},
                ensure_ascii=False,
            )
        result = await session.call_tool(name, arguments)
    if getattr(result, "isError", False):
        text = _content_text(result)
        raise RuntimeError(text or f"MCP tool failed: {name}")
    return _content_text(result)


async def _schemas(session: ClientSession) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        page = await session.list_tools(cursor)
        for tool in page.tools:
            schema = getattr(tool, "inputSchema", None)
            if not isinstance(schema, dict) or not schema:
                schema = {"type": "object", "properties": {}}
            found.append({
                "name": str(tool.name),
                "description": str(getattr(tool, "description", "") or ""),
                "parameters": schema,
            })
        cursor = getattr(page, "nextCursor", None)
        if not cursor:
            return found


def _listed(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError as exc:
            raise RuntimeError("MCPHub returned no tools") from exc
    if not isinstance(raw, dict) or raw.get("success") is not True:
        message = str(raw.get("error") or "").strip() if isinstance(raw, dict) else ""
        raise RuntimeError(message or "MCPHub returned no tools")
    return raw


def _tool_call(kind, body) -> tuple[str, dict[str, Any]]:
    if kind != "tool":
        raise ValueError(f"This process cannot load {kind}")
    if isinstance(body, str):
        body = {"name": body}
    if body is None:
        body = {}
    if not isinstance(body, dict):
        raise TypeError("tool content must be a mapping")
    arguments = body.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise TypeError("arguments must be a mapping")
    return str(body.get("name") or ""), dict(arguments)


def _content_text(result: Any) -> str:
    parts: list[str] = []
    for block in getattr(result, "content", ()) or ():
        text = getattr(block, "text", None)
        if text:
            parts.append(str(text))
    if parts:
        return "\n".join(parts)
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return json.dumps(structured, ensure_ascii=False)
    return ""


def _denied_status(exc: BaseException) -> int | None:
    """The 401 or 403 MCPHub answered with. The transport wraps it in a group."""

    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status if status in _DENIED else None
    nested = getattr(exc, "exceptions", None)
    if isinstance(nested, tuple):
        for item in nested:
            status = _denied_status(item)
            if status is not None:
                return status
    return None


def _denied_text(url: str, status: int, place: str) -> str:
    """``place`` is where the key that was sent came from. Empty when none was sent."""

    if place:
        return f"MCPHub at {url} denied the key it was given (HTTP {status}). Check {place}."
    return (
        f"MCPHub at {url} denied the request (HTTP {status}). "
        f'It asks for a Bearer key. Put it in hub.json as "key".'
    )


def _hub_down(exc: BaseException) -> bool:
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return True
    name = type(exc).__name__
    if name in {
        "ConnectError",
        "ConnectTimeout",
        "ReadTimeout",
        "NetworkError",
        "HTTPStatusError",
        "RemoteProtocolError",
    }:
        return True
    nested = getattr(exc, "exceptions", None)
    if isinstance(nested, tuple) and nested:
        return any(_hub_down(item) for item in nested)
    return False
