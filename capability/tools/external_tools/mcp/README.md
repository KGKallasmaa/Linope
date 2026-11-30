# mcp

English | [中文](README.cn.md)

One tool process in front of a local [MCPHub](https://github.com/samanhappy/mcphub). MCPHub connects the servers. This process only lists and calls the tools that hub is serving.

| File | Role |
|---|---|
| `mcp_tool_manager_plugin.py` | `load` for one tool call, and `capability_profile` for the process |
| `hub.json` | The hub address. The default is `http://127.0.0.1:3000/mcp` |

`load` accepts `kind: tool`. An empty name or `list` returns the tools MCPHub is serving. Any other name calls that tool. The capability name stays `tools.mcp_tool_manager`.

`live_tool_schemas()` asks for that list while this process is becoming ready, and waits at most two seconds. The list goes out on the `ready` line. The loop does not send `list`. If the hub is not running or does not answer in time, the process still becomes ready and the `ready` line says `MCPHub is not running`. The tools are added once the hub is running and this process is started again.

The first servers are `time` and `fetch`. They are registered in the hub, not in this directory. A call to one tool while the hub is down still fails that call.
