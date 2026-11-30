"""The loop writes command lines. A stand-in door returns the kernel's text."""

import json
from io import StringIO

import pytest

from capability.agent_loop.linope.loop import CommandResult, Loop


def _drive(loop: Loop, question: str) -> str:
    """Run one turn the way the door does, for a turn that does not fork."""

    loop.prepare(question)
    while True:
        step = loop.step()
        if step.get("forks") or step.get("await"):
            raise RuntimeError("The kernel runs these tools")
        line = str(step.get("line") or "")
        if step.get("pc") == "wait_tool" and not line:
            reply = loop._miss or CommandResult()
        else:
            reply = loop.submit(line)
        if step.get("pc") == "ask_model" and reply.error:
            raise RuntimeError(reply.error)
        done = loop.land(reply)
        if done is not None:
            return done


def _catalog() -> dict:
    return {
        "tools.glob": {
            "schemas": [{
                "name": "glob",
                "description": "Find files.",
                "parameters": {
                    "type": "object",
                    "properties": {"pattern": {"type": "string"}},
                    "required": ["pattern"],
                },
            }],
        },
        "tools.read": {
            "schemas": [{
                "name": "read",
                "description": "Read a file.",
                "parameters": {"type": "object", "properties": {"file_path": {"type": "string"}}},
            }],
        },
    }


def _settings(tools: list[str]) -> dict:
    return {"model": "model.openai_chat_model", "tools": tools}


def _turn(name: str, arguments: dict) -> str:
    return json.dumps({
        "type": "model_turn",
        "blocks": [{
            "type": "tool-call",
            "id": "call-1",
            "name": name,
            "arguments": arguments,
        }],
    }, ensure_ascii=False)


def test_a_tool_call_runs_and_the_next_reply_is_the_answer() -> None:
    lines: list[str] = []
    asked = {"n": 0}

    def submit(line: str) -> CommandResult:
        lines.append(line)
        if line == "model use model.openai_chat_model":
            return CommandResult(result={"configured": True})
        if line.startswith("model run -- "):
            asked["n"] += 1
            if asked["n"] == 1:
                return CommandResult(result=_turn("tools_glob", {"pattern": "*"}))
            return CommandResult(result="目录里有 README.md 和一个 src 文件夹。")
        if line == "process start tools.glob":
            return CommandResult(result={"processes": [{"pid": 8, "capability": "tools.glob"}]})
        if line == 'load tool 8 -- {"pattern": "*"}':
            return CommandResult(result="README.md\nsrc/")
        raise AssertionError(line)

    answer = _drive(
        Loop(_settings(["tools.glob"]), submit, catalog=_catalog(), identity="You are the linope agent."),
        "这个目录里有哪些文件？",
    )

    assert answer == "目录里有 README.md 和一个 src 文件夹。"
    assert "process start tools.glob" in lines
    assert 'load tool 8 -- {"pattern": "*"}' in lines
    assert lines[-1].startswith("model run -- ")
    assert "--share" not in "\n".join(lines)


def test_a_tool_call_keeps_arguments_that_arrive_as_text() -> None:
    lines: list[str] = []

    def submit(line: str) -> CommandResult:
        lines.append(line)
        if line.startswith("model use "):
            return CommandResult(result={"configured": True})
        if line == "process start tools.glob":
            return CommandResult(result={"processes": [{"pid": 8, "capability": "tools.glob"}]})
        if line == 'load tool 8 -- {"pattern": "*"}':
            return CommandResult(result="README.md")
        if line.startswith("model run -- "):
            if line.count("model run -- ") and "README.md" not in line:
                return CommandResult(result={
                    "type": "model_turn",
                    "blocks": [{
                        "type": "tool-call",
                        "id": "call-1",
                        "name": "tools_glob",
                        "arguments": "{\"pattern\": \"*\"}",
                    }],
                })
            return CommandResult(result="目录里有 README.md。")
        raise AssertionError(line)

    answer = _drive(Loop(_settings(["tools.glob"]), submit, catalog=_catalog(), identity=""), "有哪些文件？")

    assert answer == "目录里有 README.md。"
    assert 'load tool 8 -- {"pattern": "*"}' in lines


def test_a_text_reply_does_not_start_a_tool() -> None:
    lines: list[str] = []

    def submit(line: str) -> CommandResult:
        lines.append(line)
        if line.startswith("model use "):
            return CommandResult(result={"configured": True})
        if line.startswith("model run -- "):
            body = json.loads(line.split(" -- ", 1)[1])
            assert body["messages"][0]["content"] == "You are the linope agent."
            assert body["tools"][0]["name"] == "tools_glob"
            return CommandResult(result="目录里有 README.md。")
        raise AssertionError(line)

    answer = _drive(
        Loop(_settings(["tools.glob"]), submit, catalog=_catalog(), identity="You are the linope agent."),
        "这个目录里有哪些文件？",
    )

    assert answer == "目录里有 README.md。"
    assert not any(line.startswith("process start tools.") for line in lines)


def test_a_tool_error_is_given_back_to_the_model() -> None:
    asked = {"n": 0}

    def submit(line: str) -> CommandResult:
        if line.startswith("model use "):
            return CommandResult(result={"configured": True})
        if line == "process start tools.read":
            return CommandResult(result={"processes": [{"pid": 9, "capability": "tools.read"}]})
        if line.startswith("load tool "):
            return CommandResult(error="read-only file system")
        if line.startswith("model run -- "):
            asked["n"] += 1
            if asked["n"] == 1:
                return CommandResult(result=_turn("tools.read", {"file_path": "note.txt"}))
            body = json.loads(line.split(" -- ", 1)[1])
            tool = next(message for message in body["messages"] if message["role"] == "tool")
            assert tool["content"] == "read-only file system"
            assert tool["tool_call_id"] == "call-1"
            return CommandResult(result="The file is blocked.")
        raise AssertionError(line)

    answer = _drive(Loop(_settings(["tools.read"]), submit, catalog=_catalog(), identity=""), "read note.txt")

    assert answer == "The file is blocked."
    assert asked["n"] == 2


def test_a_second_question_sees_the_first_turn() -> None:
    saved: list[dict] = []
    bodies: list[dict] = []

    def submit(line: str) -> CommandResult:
        if line.startswith("model use "):
            return CommandResult(result={"configured": True})
        if line.startswith("show "):
            return CommandResult(result={"memory": {"items": saved}})
        if line.startswith("model run -- "):
            bodies.append(json.loads(line.split(" -- ", 1)[1]))
            return CommandResult(result="hello")
        raise AssertionError(line)

    loop = Loop(_settings(["tools.glob"]), submit, catalog=_catalog(), identity="")
    loop.bind(41, "41")
    loop._model_ready = True
    assert _drive(loop, "first") == "hello"
    assert loop.memory_rows() == []
    saved.extend([
        {"kind": "user", "content": "first", "seq": 1, "real": "message/0"},
        {"kind": "model", "content": "hello", "seq": 2, "real": "message/1"},
    ])
    assert _drive(loop, "second") == "hello"
    messages = bodies[-1]["messages"]
    assert messages[-3] == {"role": "user", "content": "first"}
    assert messages[-2] == {"role": "assistant", "content": "hello"}
    assert messages[-1] == {"role": "user", "content": "second"}


def test_two_tool_calls_open_two_threads() -> None:
    catalog = _catalog()
    catalog["tools.weather"] = {
        "schemas": [{
            "name": "weather",
            "description": "Weather.",
            "parameters": {"type": "object", "properties": {"day": {"type": "string"}}},
        }],
    }

    def submit(line: str) -> CommandResult:
        if line.startswith("show "):
            return CommandResult(result="{}")
        raise AssertionError(line)

    loop = Loop(
        {"model": "model.openai_chat_model", "tools": ["tools.read", "tools.weather"]},
        submit,
        catalog=catalog,
        identity="",
    )
    loop.bind(41, "41")
    assert loop.thread_id == "41"
    loop._model_ready = True
    loop._pids["tools.read"] = 8
    loop._pids["tools.weather"] = 9
    loop.prepare("读一下 note.txt，再查一下今天的天气。")
    assert loop.land(CommandResult(result=json.dumps({
        "type": "model_turn",
        "blocks": [
            {"type": "tool-call", "id": "call-1", "name": "tools.read", "arguments": {"file_path": "note.txt"}},
            {"type": "tool-call", "id": "call-2", "name": "tools.weather", "arguments": {"day": "today"}},
        ],
    }, ensure_ascii=False))) is None
    forks = loop.step()
    assert [item["id"] for item in forks["forks"]] == ["", ""]
    assert [item["registers"]["call_id"] for item in forks["forks"]] == ["call-1", "call-2"]
    assert "pc" not in forks["forks"][0]
    loop.land_signal([{"call_id": "call-2", "result": "sunny", "error": ""}])
    assert loop.step()["pc"] == "ask_model"


def test_the_first_signal_asks_the_model_before_the_other_tool() -> None:
    catalog = _catalog()
    catalog["tools.weather"] = {
        "schemas": [{
            "name": "weather",
            "description": "Weather.",
            "parameters": {"type": "object", "properties": {"day": {"type": "string"}}},
        }],
    }

    def submit(line: str) -> CommandResult:
        if line.startswith("show "):
            return CommandResult(result="{}")
        raise AssertionError(line)

    loop = Loop(
        {"model": "model.openai_chat_model", "tools": ["tools.read", "tools.weather"]},
        submit,
        catalog=catalog,
        identity="",
    )
    loop.bind(41, "41")
    loop._model_ready = True
    loop._pids["tools.read"] = 8
    loop._pids["tools.weather"] = 9
    loop.prepare("今天天气怎么样，帮我分析 Linope。")
    opening = loop.step()
    assert opening["pc"] == "ask_model"
    assert loop.land(CommandResult(result=json.dumps({
        "type": "model_turn",
        "blocks": [
            {"type": "tool-call", "id": "call-1", "name": "tools.read", "arguments": {"file_path": "note.txt"}},
            {"type": "tool-call", "id": "call-2", "name": "tools.weather", "arguments": {"day": "today"}},
        ],
    }, ensure_ascii=False))) is None
    forks = loop.step()
    assert [item["registers"]["call_id"] for item in forks["forks"]] == ["call-1", "call-2"]
    loop.land_signal([{"call_id": "call-2", "result": "sunny", "error": ""}])
    assert [call_id for call_id, _name in loop._unanswered()] == ["call-1"]
    weather = loop.step()
    assert weather["pc"] == "ask_model"
    weather_messages = json.dumps(json.loads(weather["line"].split(" -- ", 1)[1])["messages"], ensure_ascii=False)
    assert "sunny" in weather_messages
    assert "call-1" not in weather_messages
    assert loop.land(CommandResult(result="先看到晴。")) is None
    assert loop.step().get("await") is True
    loop.land_signal([{"call_id": "call-1", "result": "note", "error": ""}])
    reading = loop.step()
    assert reading["pc"] == "ask_model"
    reading_messages = json.loads(reading["line"].split(" -- ", 1)[1])["messages"]
    assert reading_messages[-1] == {"role": "user", "content": "tools.read finished:\nnote"}
    assert "call-1" not in json.dumps(reading_messages, ensure_ascii=False)
    assert loop.land(CommandResult(result="明天记得带伞。")) == "明天记得带伞。"


def test_a_queued_signal_lands_before_the_model_is_asked_again() -> None:
    catalog = _catalog()
    catalog["tools.weather"] = {
        "schemas": [{
            "name": "weather",
            "description": "Weather.",
            "parameters": {"type": "object", "properties": {"day": {"type": "string"}}},
        }],
    }

    def submit(line: str) -> CommandResult:
        if line.startswith("show "):
            return CommandResult(result="{}")
        raise AssertionError(line)

    loop = Loop(
        {"model": "model.openai_chat_model", "tools": ["tools.read", "tools.weather"]},
        submit,
        catalog=catalog,
        identity="",
    )
    loop.bind(41, "41")
    loop._model_ready = True
    loop._pids["tools.read"] = 8
    loop._pids["tools.weather"] = 9
    loop.prepare("今天天气怎么样，帮我分析 Linope。")
    assert loop.land(CommandResult(result=json.dumps({
        "type": "model_turn",
        "blocks": [
            {"type": "tool-call", "id": "call-1", "name": "tools.read", "arguments": {"file_path": "note.txt"}},
            {"type": "tool-call", "id": "call-2", "name": "tools.weather", "arguments": {"day": "today"}},
        ],
    }, ensure_ascii=False))) is None
    loop.step()
    loop.land_signal([{"call_id": "call-2", "result": "sunny", "error": ""}])
    assert loop.step()["pc"] == "ask_model"
    assert loop.land(CommandResult(result={
        "type": "signals",
        "items": [{"call_id": "call-1", "result": "note", "error": ""}],
    })) is None
    messages = json.loads(loop.step()["line"].split(" -- ", 1)[1])["messages"]
    assert {"role": "tool", "name": "tools.weather", "tool_call_id": "call-2", "content": "sunny"} in messages
    assert {"role": "tool", "name": "tools.read", "tool_call_id": "call-1", "content": "note"} in messages
    assert not any("finished:" in str(item.get("content") or "") for item in messages)
    assert loop.land(CommandResult(result="目录里有这些。")) == "目录里有这些。"


def _assert_results_follow_their_calls(messages: list[dict]) -> None:
    """What the chat API checks: tool results sit directly after the calls they answer."""

    waiting: set[str] = set()
    for message in messages:
        if message["role"] == "tool":
            assert message["tool_call_id"] in waiting, message
            waiting.discard(message["tool_call_id"])
            continue
        assert not waiting, f"{sorted(waiting)} had no result before {message}"
        content = message.get("content")
        if message["role"] == "assistant" and isinstance(content, list):
            waiting = {block["id"] for block in content if block.get("type") == "tool-call"}
    assert not waiting, f"{sorted(waiting)} had no result"


def test_a_late_result_does_not_split_the_next_calls_from_their_results() -> None:
    catalog = _catalog()
    catalog["tools.weather"] = {
        "schemas": [{
            "name": "weather",
            "description": "Weather.",
            "parameters": {"type": "object", "properties": {"day": {"type": "string"}}},
        }],
    }

    def submit(line: str) -> CommandResult:
        if line.startswith("show "):
            return CommandResult(result="{}")
        raise AssertionError(line)

    def calls(first: str, second: str) -> CommandResult:
        return CommandResult(result={
            "type": "model_turn",
            "blocks": [
                {"type": "tool-call", "id": first, "name": "tools.read", "arguments": {"file_path": "note.txt"}},
                {"type": "tool-call", "id": second, "name": "tools.weather", "arguments": {"day": "today"}},
            ],
        })

    loop = Loop(
        {"model": "model.openai_chat_model", "tools": ["tools.read", "tools.weather"]},
        submit,
        catalog=catalog,
        identity="",
    )
    loop.bind(41, "41")
    loop._model_ready = True
    loop._pids["tools.read"] = 8
    loop._pids["tools.weather"] = 9
    loop.prepare("读一下 note.txt，再查一下今天的天气。")
    assert loop.land(calls("call-1", "call-2")) is None
    loop.step()
    loop.land_signal([{"call_id": "call-2", "result": "sunny", "error": ""}])
    assert loop.step()["pc"] == "ask_model"
    assert loop.land(calls("call-3", "call-4")) is None
    loop.step()
    loop.land_signal([{"call_id": "call-1", "result": "note", "error": ""}])
    assert loop.step()["pc"] == "ask_model"
    assert loop.land(CommandResult(result={
        "type": "signals",
        "items": [{"call_id": "call-3", "result": "note again", "error": ""}],
    })) is None

    messages = json.loads(loop.step()["line"].split(" -- ", 1)[1])["messages"]

    _assert_results_follow_their_calls(messages)
    assert messages[-2:] == [
        {"role": "user", "content": "tools.read finished:\nnote"},
        {"role": "user", "content": "tools.read finished:\nnote again"},
    ]
    assert {"role": "tool", "name": "tools.weather", "tool_call_id": "call-2", "content": "sunny"} in messages
    sent = json.dumps(messages, ensure_ascii=False)
    assert "call-1" not in sent
    assert "call-3" not in sent
    assert "call-4" not in sent


def test_saved_rows_keep_tool_results_beside_their_calls() -> None:
    from capability.agent_loop.linope import memory

    def model_row(*ids: str) -> dict:
        return {"kind": "model", "content": json.dumps({
            "type": "model_turn",
            "blocks": [
                {"type": "tool-call", "id": call_id, "name": "tools.read", "arguments": {}}
                for call_id in ids
            ],
            "finish_reason": "stop",
        })}

    def tool_row(call_id: str, output: str) -> dict:
        return {"kind": "tool", "content": json.dumps({
            "type": "tool-result",
            "request_id": call_id,
            "name": "tools.read",
            "output": output,
        })}

    messages = memory.messages_from_rows([
        {"kind": "user", "content": "read both"},
        model_row("call-1", "call-2"),
        tool_row("call-2", "two"),
        model_row("call-3", "call-4"),
        tool_row("call-1", "one"),
        tool_row("call-3", "three"),
        tool_row("call-4", "four"),
        {"kind": "model", "content": "done"},
    ])

    assert [message["role"] for message in messages] == [
        "user", "assistant", "tool", "assistant", "user", "user", "user", "assistant",
    ]
    assert messages[2]["tool_call_id"] == "call-2"
    assert [message["content"] for message in messages[4:7]] == [
        "tools.read finished:\none",
        "tools.read finished:\nthree",
        "tools.read finished:\nfour",
    ]


def test_the_next_model_line_keeps_the_reasoning() -> None:
    def submit(line: str) -> CommandResult:
        if line.startswith("show "):
            return CommandResult(result="{}")
        raise AssertionError(line)

    loop = Loop(
        {"model": "model.openai_chat_model", "tools": ["tools.read", "tools.glob"]},
        submit,
        catalog=_catalog(),
        identity="",
    )
    loop.bind(41, "41")
    loop._model_ready = True
    loop._pids["tools.read"] = 8
    loop._pids["tools.glob"] = 9
    loop.prepare("读配置，再找文件。")
    assert loop.land(CommandResult(result={
        "type": "model_turn",
        "blocks": [
            {"type": "reasoning", "text": "read the file first"},
            {"type": "tool-call", "id": "call-1", "name": "tools.read", "arguments": {"file_path": "capability/agent_loop/linope.json"}},
            {"type": "tool-call", "id": "call-2", "name": "tools.glob", "arguments": {"pattern": "*.json"}},
        ],
    })) is None
    loop.step()
    loop.land_signal([{"call_id": "call-1", "result": "tools.read", "error": ""}])
    messages = json.loads(loop.step()["line"].split(" -- ", 1)[1])["messages"]
    assistant = next(item for item in messages if item["role"] == "assistant")
    assert assistant["reasoning_content"] == "read the file first"

    spoken = Loop(
        {"model": "model.openai_chat_model", "tools": ["tools.read"]},
        submit,
        catalog=_catalog(),
        identity="",
    )
    spoken._model_ready = True
    spoken.prepare("hi")
    assert spoken.land(CommandResult(result={
        "type": "model_turn",
        "blocks": [
            {"type": "reasoning", "text": "just answer"},
            {"type": "text", "text": "hello"},
        ],
    })) == "hello"
    assert spoken.messages[-1]["reasoning_content"] == "just answer"


def test_the_stdio_door_returns_the_model_text(monkeypatch) -> None:
    import capability.agent_loop.linope.__main__ as door

    inbound = StringIO("\n".join([
        json.dumps({
            "activation": {
                "pid": 4,
                "resource_context": {
                    "settings": {"model": "model.openai_chat_model", "tools": ["tools.glob"]},
                },
            },
        }),
        json.dumps({"operation": "load", "kind": "message", "thread": "4", "body": "hi"}),
        json.dumps({"event": "command_result", "thread": "4", "result": "", "error": ""}),
        json.dumps({
            "event": "command_result",
            "thread": "4",
            "result": {"facts": {"pid": 4}, "links": []},
            "error": "",
        }),
        json.dumps({"event": "command_result", "thread": "4", "result": "hello", "error": ""}),
        json.dumps({"event": "command_result", "thread": "4", "result": "", "error": ""}),
    ]) + "\n")
    outbound = StringIO()
    monkeypatch.setattr(door.sys, "stdin", inbound)
    monkeypatch.setattr(door.sys, "stdout", outbound)

    door.main()

    lines = [json.loads(line) for line in outbound.getvalue().splitlines() if line.strip()]
    assert lines[0]["event"] == "ready"
    assert lines[0]["pid"] == 4
    assert any(
        item.get("event") == "command" and item["line"] == "model use model.openai_chat_model"
        for item in lines
    )
    assert lines[0]["threads"] is True
    assert lines[-1]["event"] == "result"
    assert lines[-1]["result"] == "hello"
    assert lines[-1]["rows"] == []
    assert lines[-1]["thread"] == "4"
    assert any(item.get("event") == "command" and item.get("line") == "show 4" for item in lines)


def test_an_open_turn_does_not_see_another_open_turn() -> None:
    def submit(line: str) -> CommandResult:
        if line.startswith("show ") or line.startswith("model use "):
            return CommandResult(result={})
        raise AssertionError(line)

    loop = Loop(_settings(["tools.read"]), submit, catalog=_catalog(), identity="")
    loop.bind(41, "41")
    loop._model_ready = True
    loop._pids["tools.read"] = 8
    loop.prepare("read")
    assert loop.land(CommandResult(result=_turn("tools.read", {"file_path": "note.txt"}))) is None
    other = loop.open_turn("41.t1")
    other.prepare("hello")
    assert "read" not in json.dumps(other.messages, ensure_ascii=False)
    assert other.land(CommandResult(result="hi")) == "hi"
    assert "hello" not in json.dumps(loop.messages, ensure_ascii=False)


def test_two_tools_that_share_a_call_name_fail() -> None:
    catalog = {
        "tools.a.b": {"schemas": [{"name": "b", "description": "", "parameters": {}}]},
        "tools.a_b": {"schemas": [{"name": "b", "description": "", "parameters": {}}]},
    }
    with pytest.raises(ValueError, match="tools_a_b"):
        Loop(_settings(["tools.a.b", "tools.a_b"]), lambda _line: CommandResult(), catalog=catalog, identity="")


def test_a_tool_without_a_schema_is_read_when_it_starts() -> None:
    lines: list[str] = []

    def submit(line: str) -> CommandResult:
        lines.append(line)
        if line == "process start tools.other":
            return CommandResult(result={"processes": [{
                "pid": 9,
                "capability": "tools.other",
                "schemas": [{"name": "other", "description": "Other", "parameters": {"type": "object"}}],
            }]})
        raise AssertionError(line)

    loop = Loop(_settings(["tools.other"]), submit, catalog={"tools.other": {}}, identity="")
    assert loop.tools == ()
    assert loop.collect_reported_tools() == ""
    assert [(tool.capability, tool.name, tool.remote_name) for tool in loop.tools] == [
        ("tools.other", "other", "other")
    ]
    assert loop.collect_reported_tools() == ""
    assert lines == ["process start tools.other"]


def test_an_empty_start_is_said_once_and_tried_again() -> None:
    lines: list[str] = []
    starts = {"n": 0}

    def submit(line: str) -> CommandResult:
        lines.append(line)
        if line == "process stop 9":
            return CommandResult(result={"stopped": 9})
        if line == "process start tools.other":
            starts["n"] += 1
            if starts["n"] == 1:
                return CommandResult(result={"processes": [{
                    "pid": 9,
                    "capability": "tools.other",
                    "note": "not ready",
                }]})
            return CommandResult(result={"processes": [{
                "pid": 10,
                "capability": "tools.other",
                "schemas": [{"name": "other", "description": "", "parameters": {}}],
            }]})
        raise AssertionError(line)

    loop = Loop(_settings(["tools.other"]), submit, catalog={"tools.other": {}}, identity="")
    assert loop.collect_reported_tools() == "not ready"
    assert loop.collect_reported_tools() == ""
    assert [tool.name for tool in loop.tools] == ["other"]
    assert lines == ["process start tools.other", "process stop 9", "process start tools.other"]


def test_a_start_that_offers_nothing_is_said_once() -> None:
    lines: list[str] = []

    def submit(line: str) -> CommandResult:
        lines.append(line)
        if line.startswith("process stop "):
            return CommandResult(result={"stopped": 9})
        if line == "process start tools.other":
            return CommandResult(result={"processes": [{"pid": 9, "capability": "tools.other"}]})
        raise AssertionError(line)

    loop = Loop(_settings(["tools.other"]), submit, catalog={"tools.other": {}}, identity="")
    assert loop.collect_reported_tools() == "tools.other offered no tools"
    assert loop.collect_reported_tools() == ""
    assert loop.tools == ()
    assert lines == ["process start tools.other", "process stop 9", "process start tools.other"]


def test_a_start_that_fails_fails_the_turn() -> None:
    def submit(line: str) -> CommandResult:
        if line == "process start tools.other":
            return CommandResult(error="Unknown capability instance 'tools.other'")
        raise AssertionError(line)

    loop = Loop(_settings(["tools.other"]), submit, catalog={"tools.other": {}}, identity="")
    with pytest.raises(RuntimeError, match="Unknown capability"):
        loop.collect_reported_tools()


def _reported_rows() -> list[dict]:
    return [{
        "name": "time-get_current_time",
        "description": "Current time",
        "parameters": {
            "type": "object",
            "properties": {"timezone": {"type": "string"}},
        },
    }, {
        "name": "fetch-fetch",
        "description": "Fetch a page",
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    }]


def test_a_reported_tool_is_called_with_its_name() -> None:
    lines: list[str] = []
    asked = {"n": 0}

    def submit(line: str) -> CommandResult:
        lines.append(line)
        if line == "process start tools.remote_source":
            return CommandResult(result={"processes": [{
                "pid": 12,
                "capability": "tools.remote_source",
                "schemas": _reported_rows(),
            }]})
        if line == "model use model.openai_chat_model":
            return CommandResult(result={"configured": True})
        if line.startswith("model run -- "):
            asked["n"] += 1
            if asked["n"] == 1:
                assert "time-get_current_time" in line
                assert "fetch-fetch" in line
                return CommandResult(result=_turn("time-get_current_time", {"timezone": "UTC"}))
            return CommandResult(result="现在是 UTC 零点。")
        if line == 'load tool 12 -- {"name": "time-get_current_time", "arguments": {"timezone": "UTC"}}':
            return CommandResult(result="2026-11-20T00:00:00Z")
        if line.startswith("show "):
            return CommandResult(result={})
        raise AssertionError(line)

    loop = Loop(
        {"model": "model.openai_chat_model", "tools": ["tools.remote_source"]},
        submit,
        catalog={"tools.remote_source": {}},
        identity="",
    )
    assert loop.collect_reported_tools() == ""
    answer = _drive(loop, "现在几点？")

    assert answer == "现在是 UTC 零点。"
    assert lines[0] == "process start tools.remote_source"
    body = json.loads(lines[2].split(" -- ", 1)[1])
    assert [tool["name"] for tool in body["tools"]] == ["time-get_current_time", "fetch-fetch"]
    assert lines.count("process start tools.remote_source") == 1


def test_a_turn_returns_the_tool_rows_it_produced() -> None:
    asked = {"n": 0}

    def submit(line: str) -> CommandResult:
        if line.startswith("show ") or line.startswith("model use "):
            return CommandResult(result={})
        if line.startswith("model run -- "):
            asked["n"] += 1
            if asked["n"] == 1:
                return CommandResult(result=_turn("tools.read", {"file_path": "note.txt"}))
            return CommandResult(result="The file is note.")
        if line.startswith("load tool "):
            return CommandResult(result="note")
        raise AssertionError(line)

    loop = Loop(_settings(["tools.read"]), submit, catalog=_catalog(), identity="")
    loop.bind(4, "4")
    loop._model_ready = True
    loop._pids["tools.read"] = 8
    assert _drive(loop, "read note") == "The file is note."
    rows = loop.memory_rows()
    assert [row["kind"] for row in rows] == ["model", "tool"]
    model = json.loads(rows[0]["content"])
    assert model["blocks"][-1]["id"] == "call-1"
    assert model["blocks"][-1]["name"] == "tools.read"
    assert json.loads(rows[1]["content"]) == {
        "type": "tool-result",
        "request_id": "call-1",
        "name": "tools.read",
        "output": "note",
    }


def test_a_new_turn_reads_tool_rows_and_drops_the_unfinished_question() -> None:
    model_row = json.dumps({
        "type": "model_turn",
        "blocks": [{
            "type": "tool-call",
            "id": "call-1",
            "name": "tools.read",
            "arguments": {"file_path": "note.txt"},
        }],
        "finish_reason": "stop",
    }, ensure_ascii=False)
    tool_row = json.dumps({
        "type": "tool-result",
        "request_id": "call-1",
        "name": "tools.read",
        "output": "note",
    }, ensure_ascii=False)
    saved = [
        {"kind": "user", "content": "read note", "seq": 1, "real": "message/0"},
        {"kind": "model", "content": model_row, "seq": 2, "real": "message/1"},
        {"kind": "tool", "content": tool_row, "seq": 3, "real": "artifact/0"},
        {"kind": "model", "content": "The file is note.", "seq": 4, "real": "message/2"},
        {"kind": "user", "content": "again", "seq": 5, "real": "message/3"},
    ]
    bodies: list[dict] = []

    def submit(line: str) -> CommandResult:
        if line.startswith("show "):
            return CommandResult(result={"memory": {"items": saved}})
        if line.startswith("model run -- "):
            bodies.append(json.loads(line.split(" -- ", 1)[1]))
            return CommandResult(result="ok")
        raise AssertionError(line)

    loop = Loop(_settings(["tools.read"]), submit, catalog=_catalog(), identity="")
    loop.bind(5, "5")
    loop._model_ready = True
    assert _drive(loop, "again") == "ok"
    assert bodies[0]["messages"] == [
        {"role": "user", "content": "read note"},
        {
            "role": "assistant",
            "content": [{
                "type": "tool-call",
                "id": "call-1",
                "name": "tools.read",
                "arguments": {"file_path": "note.txt"},
            }],
        },
        {"role": "tool", "content": "note", "tool_call_id": "call-1", "name": "tools.read"},
        {"role": "assistant", "content": "The file is note."},
        {"role": "user", "content": "again"},
    ]
