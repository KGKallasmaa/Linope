"""Model messages and memory rows. Neither side keeps a turn."""

from __future__ import annotations

import json
from typing import Any

from capability.agent_loop.linope.reply import (
    ModelTurn,
    ReasoningBlock,
    TextBlock,
    ToolCallBlock,
    as_text,
    parse_turn,
)


def named_calls(turn: ModelTurn) -> tuple[ToolCallBlock, ...]:
    """Tool calls that have a name. A missing id is filled in."""

    named = [block for block in turn.tool_calls() if block.name]
    calls: list[ToolCallBlock] = []
    for index, block in enumerate(named, start=1):
        if block.id:
            calls.append(block)
            continue
        calls.append(ToolCallBlock(
            name=block.name,
            arguments=block.arguments,
            id=f"call-{index}",
            index=block.index,
        ))
    return tuple(calls)


def assistant_message(content: Any, turn: ModelTurn) -> dict[str, Any]:
    """One assistant row. Thinking stays beside the words the model already said."""

    message: dict[str, Any] = {"role": "assistant", "content": content}
    reasoning = "".join(
        block.text for block in turn.blocks if isinstance(block, ReasoningBlock) and block.text
    )
    if reasoning:
        message["reasoning_content"] = reasoning
    return message


def assistant_blocks(turn: ModelTurn, calls: tuple[ToolCallBlock, ...]) -> list[dict[str, Any]]:
    """Text and tool calls from one turn, in the order the model sent them."""

    blocks: list[dict[str, Any]] = [
        {"type": "text", "text": block.text}
        for block in turn.blocks
        if isinstance(block, TextBlock) and block.text
    ]
    for call in calls:
        blocks.append({
            "type": "tool-call",
            "id": call.id,
            "name": call.name,
            "arguments": call.arguments,
        })
    return blocks


def row_from_message(message: dict[str, Any]) -> dict[str, str] | None:
    """One memory line for a message this turn produced."""

    role = str(message.get("role") or "")
    if role == "tool" or (role == "user" and message.get("tool_call_id")):
        payload = {
            "type": "tool-result",
            "request_id": str(message.get("tool_call_id") or ""),
            "name": str(message.get("name") or ""),
            "output": message.get("output", message.get("content")),
        }
        return {"kind": "tool", "content": json.dumps(payload, ensure_ascii=False)}
    if role != "assistant":
        return None
    content = message.get("content")
    reasoning = str(message.get("reasoning_content") or "")
    if isinstance(content, list) or reasoning:
        blocks: list[dict[str, Any]] = []
        if reasoning:
            blocks.append({"type": "reasoning", "text": reasoning})
        if isinstance(content, list):
            blocks.extend(block for block in content if isinstance(block, dict))
        elif content:
            blocks.append({"type": "text", "text": str(content)})
        payload = {"type": "model_turn", "blocks": blocks, "finish_reason": "stop"}
        return {"kind": "model", "content": json.dumps(payload, ensure_ascii=False)}
    return {"kind": "model", "content": str(content or "")}


def messages_from_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rebuild model messages from memory rows."""

    messages: list[dict[str, Any]] = []
    for row in rows:
        kind = str(row.get("kind") or "")
        content = str(row.get("content") or "")
        if kind == "system":
            messages.append({"role": "system", "content": content})
            continue
        if kind == "user":
            messages.append({"role": "user", "content": content})
            continue
        if kind == "model":
            messages.append(_from_model_row(content))
            continue
        if kind != "tool":
            continue
        restored = _from_tool_row(content)
        if restored is None:
            messages.append({"role": "user", "content": content})
            continue
        call_id = str(restored.get("tool_call_id") or "")
        if call_id and holds_call(messages, call_id):
            messages.append(restored)
            continue
        name = str(restored.get("name") or "")
        output = restored.get("content")
        messages.append({
            "role": "user",
            "content": f"{name} finished:\n{as_text(output)}",
            "tool_call_id": call_id,
            "name": name,
            "output": output,
        })
    return messages


def _from_model_row(content: str) -> dict[str, Any]:
    turn = parse_turn(content)
    calls = named_calls(turn)
    if calls:
        return assistant_message(assistant_blocks(turn, calls), turn)
    return assistant_message(turn.text(), turn)


def _from_tool_row(content: str) -> dict[str, Any] | None:
    try:
        payload = json.loads(content) if content.startswith("{") else None
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict) or payload.get("type") != "tool-result":
        return None
    message: dict[str, Any] = {
        "role": "tool",
        "content": payload.get("output"),
        "tool_call_id": str(payload.get("request_id") or ""),
    }
    if payload.get("name"):
        message["name"] = str(payload["name"])
    return message


def holds_call(messages: list[dict[str, Any]], call_id: str) -> bool:
    """Whether a tool result for this call can be the next message.

    The chat API wants tool results directly after the assistant message that
    made the calls. Only other tool results may sit in between.
    """

    for message in reversed(messages):
        role = message.get("role")
        if role == "tool":
            continue
        if role != "assistant":
            return False
        content = message.get("content")
        if not isinstance(content, list):
            return False
        return any(
            isinstance(block, dict)
            and block.get("type") == "tool-call"
            and str(block.get("id") or "") == call_id
            for block in content
        )
    return False
