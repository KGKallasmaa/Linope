"""live_tool_schemas reads the list MCPHub is already serving."""

import json
from contextlib import asynccontextmanager

import httpx
import pytest

import capability.tools.external_tools.mcp.mcp_tool_manager_plugin as plugin


@pytest.fixture(autouse=True)
def _no_key_from_this_machine(monkeypatch, tmp_path) -> None:
    """Each test names its own hub file and key. Nothing comes from this machine."""

    monkeypatch.delenv(plugin._KEY_ENV, raising=False)
    monkeypatch.setattr(plugin, "_HUB_FILE", tmp_path / "hub.json")
    monkeypatch.setattr("kernel.environment.current_room", lambda: None)


def _hub_file(tmp_path, **fields) -> None:
    (tmp_path / "hub.json").write_text(json.dumps(fields), encoding="utf-8")


def _answering_hub(monkeypatch) -> dict:
    """A hub that answers. The request it was sent is kept."""

    seen: dict = {}

    @asynccontextmanager
    async def streamable_http_client(url, http_client):
        seen["url"] = url
        seen["authorization"] = http_client.headers.get("Authorization")
        yield None, None, None

    async def use_session(session_streams, name, arguments):
        del session_streams, name, arguments
        return json.dumps({"success": True, "tools": []})

    monkeypatch.setattr(plugin, "streamable_http_client", streamable_http_client)
    monkeypatch.setattr(plugin, "_use_session", use_session)
    return seen


def _answering_with(monkeypatch, status: int) -> None:
    """A hub that answers with this status, wrapped the way the transport wraps it."""

    def streamable_http_client(*_args, **_kwargs):
        request = httpx.Request("POST", "http://127.0.0.1:3000/mcp")
        error = httpx.HTTPStatusError(
            f"HTTP {status}",
            request=request,
            response=httpx.Response(status, request=request),
        )
        raise ExceptionGroup("unhandled errors in a TaskGroup", [error])

    monkeypatch.setattr(plugin, "streamable_http_client", streamable_http_client)


def test_live_tool_schemas_returns_name_description_and_parameters(monkeypatch) -> None:
    async def load(kind, body, timeout=None):
        del kind, body
        assert timeout is plugin._LIST_TIMEOUT
        return json.dumps({
            "success": True,
            "tools": [{
                "name": "time-get_current_time",
                "description": "Current time",
                "parameters": {"type": "object", "properties": {"timezone": {"type": "string"}}},
                "extra": True,
            }],
        })

    monkeypatch.setattr(plugin, "_load", load)

    assert plugin.live_tool_schemas() == [{
        "name": "time-get_current_time",
        "description": "Current time",
        "parameters": {"type": "object", "properties": {"timezone": {"type": "string"}}},
    }]


def test_live_tool_schemas_rejects_an_empty_list(monkeypatch) -> None:
    async def load(kind, body, timeout=None):
        del kind, body, timeout
        return json.dumps({"success": True, "tools": []})

    monkeypatch.setattr(plugin, "_load", load)

    with pytest.raises(RuntimeError, match="MCPHub returned no tools"):
        plugin.live_tool_schemas()


def test_live_tool_schemas_reports_a_down_hub(monkeypatch) -> None:
    async def load(kind, body, timeout=None):
        del kind, body, timeout
        raise plugin.HubDown("MCPHub is not running at http://127.0.0.1:3000/mcp")

    monkeypatch.setattr(plugin, "_load", load)

    with pytest.raises(RuntimeError, match="Its tools are added once it is running"):
        plugin.live_tool_schemas()


def test_a_slow_list_is_reported_as_down(monkeypatch) -> None:
    def streamable_http_client(*_args, **_kwargs):
        raise TimeoutError("slow")

    monkeypatch.setattr(plugin, "streamable_http_client", streamable_http_client)

    with pytest.raises(RuntimeError, match="MCPHub is not running at http://127.0.0.1:3000/mcp"):
        plugin.live_tool_schemas()


def test_a_refused_connection_is_hub_down(monkeypatch) -> None:
    def streamable_http_client(*_args, **_kwargs):
        raise ConnectionError("refused")

    monkeypatch.setattr(plugin, "streamable_http_client", streamable_http_client)

    with pytest.raises(plugin.HubDown, match="MCPHub is not running at http://127.0.0.1:3000/mcp"):
        plugin.load("tool", {"name": "time-get_current_time", "arguments": {}})


def test_a_request_without_a_key_carries_no_authorization(monkeypatch) -> None:
    seen = _answering_hub(monkeypatch)

    plugin.load("tool", {"name": "list"})

    assert seen == {"url": "http://127.0.0.1:3000/mcp", "authorization": None}


def test_the_key_in_the_hub_file_is_sent_as_a_bearer_key(monkeypatch, tmp_path) -> None:
    _hub_file(tmp_path, url="http://127.0.0.1:3100/mcp", key=" from-file ")
    seen = _answering_hub(monkeypatch)

    plugin.load("tool", {"name": "list"})

    assert seen == {"url": "http://127.0.0.1:3100/mcp", "authorization": "Bearer from-file"}


def test_the_environment_key_wins_over_the_hub_file(monkeypatch, tmp_path) -> None:
    _hub_file(tmp_path, key="from-file")
    monkeypatch.setenv("MCPHUB_KEY", "from-environment")
    seen = _answering_hub(monkeypatch)

    plugin.load("tool", {"name": "list"})

    assert seen["authorization"] == "Bearer from-environment"


def _room_with(tmp_path, **secrets):
    """A room whose identity holds these named secrets, the way the kernel hands them over."""

    from types import SimpleNamespace

    from kernel.environment.identity import IdentityDoor

    env = tmp_path / "secrets.env"
    env.write_text("".join(f"{name}={value}\n" for name, value in secrets.items()), encoding="utf-8")
    return SimpleNamespace(identity=IdentityDoor(
        pid=41,
        capability_id="tools.mcp_tool_manager",
        secret_file=str(env),
        secret_names=tuple(secrets),
    ))


def test_a_process_secret_wins_over_the_environment(monkeypatch, tmp_path) -> None:
    room = _room_with(tmp_path, MCPHUB_KEY="from-secret")
    monkeypatch.setenv("MCPHUB_KEY", "from-environment")
    monkeypatch.setattr("kernel.environment.current_room", lambda: room)

    assert plugin.hub_key() == "from-secret"


def test_a_process_without_that_secret_reads_the_hub_file(monkeypatch, tmp_path) -> None:
    room = _room_with(tmp_path, OTHER_KEY="unrelated")
    _hub_file(tmp_path, key="from-file")
    monkeypatch.setattr("kernel.environment.current_room", lambda: room)

    assert plugin.hub_key() == "from-file"


@pytest.mark.parametrize("status", [401, 403])
def test_a_hub_that_asks_for_a_key_is_denied_not_down(monkeypatch, status) -> None:
    _answering_with(monkeypatch, status)

    with pytest.raises(plugin.HubDenied) as caught:
        plugin.load("tool", {"name": "time-get_current_time", "arguments": {}})

    text = str(caught.value)
    assert f"denied the request (HTTP {status})" in text
    assert 'Put it in hub.json as "key"' in text
    assert "not running" not in text


def test_a_key_the_hub_turns_away_is_named(monkeypatch, tmp_path) -> None:
    _hub_file(tmp_path, key="wrong")
    _answering_with(monkeypatch, 401)

    with pytest.raises(plugin.HubDenied) as caught:
        plugin.load("tool", {"name": "list"})

    assert str(caught.value) == (
        "MCPHub at http://127.0.0.1:3000/mcp denied the key it was given (HTTP 401). "
        'Check "key" in hub.json.'
    )


def test_a_denied_environment_key_points_at_the_environment(monkeypatch, tmp_path) -> None:
    _hub_file(tmp_path, key="unused")
    monkeypatch.setenv("MCPHUB_KEY", "wrong")
    _answering_with(monkeypatch, 403)

    with pytest.raises(plugin.HubDenied) as caught:
        plugin.load("tool", {"name": "list"})

    assert str(caught.value) == (
        "MCPHub at http://127.0.0.1:3000/mcp denied the key it was given (HTTP 403). "
        "Check MCPHUB_KEY."
    )


def test_live_tool_schemas_says_denied_in_its_own_words(monkeypatch) -> None:
    _answering_with(monkeypatch, 401)

    with pytest.raises(RuntimeError) as caught:
        plugin.live_tool_schemas()

    text = str(caught.value)
    assert "denied the request (HTTP 401)" in text
    assert "not running" not in text
    assert "once it is running" not in text


def test_another_failing_status_is_still_reported_as_down(monkeypatch) -> None:
    _answering_with(monkeypatch, 500)

    with pytest.raises(plugin.HubDown, match="MCPHub is not running at http://127.0.0.1:3000/mcp"):
        plugin.load("tool", {"name": "list"})
