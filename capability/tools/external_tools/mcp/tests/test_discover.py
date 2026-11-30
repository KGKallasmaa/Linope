"""live_tool_schemas reads the list MCPHub is already serving."""

import json

import pytest

import capability.tools.external_tools.mcp.mcp_tool_manager_plugin as plugin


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
