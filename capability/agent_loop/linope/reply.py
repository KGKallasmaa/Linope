"""Turn one kernel reply into a value the loop can use.

The model-result format is imported here and nowhere else in this directory.
"""

from __future__ import annotations

import json
from typing import Any

from capability.model.model_runtime.blocks import (
    ModelTurn,
    ReasoningBlock,
    TextBlock,
    ToolCallBlock,
    turn_from_payload,
)

__all__ = [
    "ModelTurn",
    "ReasoningBlock",
    "TextBlock",
    "ToolCallBlock",
    "arguments",
    "as_text",
    "json_object",
    "parse_page",
    "parse_turn",
    "queued_signals",
    "reported_row",
    "rows_of",
    "signal_rows",
]


def parse_turn(raw: Any) -> ModelTurn:
    """One model turn. Plain text stays one text block."""

    if isinstance(raw, dict):
        turn = turn_from_payload(raw)
        if turn is not None:
            return turn
    text = raw.strip() if isinstance(raw, str) else str(raw or "")
    if text.startswith("{"):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            turn = turn_from_payload(payload)
            if turn is not None:
                return turn
    return ModelTurn(blocks=(TextBlock(text=raw),))


def signal_rows(raw: Any) -> list[dict[str, Any]]:
    """Completion signals. A broken body fails here."""

    if isinstance(raw, str):
        if not raw.strip():
            return []
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError("The kernel returned a broken command result") from exc
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        raise RuntimeError("The kernel returned a broken command result")
    return [item for item in raw if isinstance(item, dict)]


def queued_signals(raw: Any) -> list[dict[str, Any]] | None:
    """Signals the kernel returned instead of running the model. None for anything else."""

    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            return None
    if not isinstance(raw, dict) or raw.get("type") != "signals":
        return None
    items = raw.get("items")
    if not isinstance(items, list):
        return None
    return [item for item in items if isinstance(item, dict)]


def as_text(value: Any) -> str:
    """One value as text. A mapping is JSON."""

    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def arguments(value: Any) -> dict[str, Any]:
    """Tool arguments. A JSON object that arrived as text is still that object."""

    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else {}
        except json.JSONDecodeError:
            return {}
    if isinstance(value, dict):
        return value
    return {}


def json_object(value: Any) -> str:
    """One JSON object. Anything else is wrapped."""

    if isinstance(value, str):
        try:
            parsed = json.loads(value) if value else {}
        except json.JSONDecodeError:
            parsed = {"value": value}
    elif isinstance(value, dict):
        parsed = value
    elif value is None:
        parsed = {}
    else:
        parsed = {"value": value}
    if not isinstance(parsed, dict):
        parsed = {"value": parsed}
    return json.dumps(parsed, ensure_ascii=False)


def parse_page(value: Any) -> dict[str, Any] | None:
    """Validate a structured process page returned by the kernel."""

    if isinstance(value, dict):
        payload = value
    elif isinstance(value, str):
        raw = value.strip()
        if not raw:
            return None
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return None
    else:
        return None
    if not isinstance(payload, dict):
        return None
    return payload


def rows_of(page: dict[str, Any]) -> list[dict[str, Any]]:
    """Memory rows on this page. A page with no memory has none."""

    memory = page.get("memory")
    if not isinstance(memory, dict):
        return []
    items = memory.get("items")
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def reported_row(value: Any, capability: str) -> dict[str, Any] | None:
    """The started process row for this capability."""

    if isinstance(value, str):
        try:
            value = json.loads(value) if value.strip() else None
        except json.JSONDecodeError:
            return None
    rows = value.get("processes") if isinstance(value, dict) else None
    if not isinstance(rows, list):
        return None
    matched = [
        row for row in rows
        if isinstance(row, dict) and str(row.get("capability") or "") == capability
    ]
    if matched:
        return matched[0]
    for row in rows:
        if isinstance(row, dict) and "pid" in row:
            return row
    return None
