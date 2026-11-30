# mcp

English | [中文](README.cn.md)

One tool process in front of a local [MCPHub](https://github.com/samanhappy/mcphub). MCPHub connects the servers. This process only lists and calls the tools that hub is serving.

| File | Role |
|---|---|
| `mcp_tool_manager_plugin.py` | `load` for one tool call, and `capability_profile` for the process |
| `hub.json` | The hub address in `url`, and its Bearer key in `key`. The default address is `http://127.0.0.1:3000/mcp` |

`load` accepts `kind: tool`. An empty name or `list` returns the tools MCPHub is serving. Any other name calls that tool. The capability name stays `tools.mcp_tool_manager`.

`live_tool_schemas()` asks for that list while this process is becoming ready, and waits at most two seconds. The list goes out on the `ready` line. The loop does not send `list`. If the hub is not running or does not answer in time, the process still becomes ready and the `ready` line says `MCPHub is not running`. The tools are added once the hub is running and this process is started again.

MCPHub asks for a Bearer key on `/mcp` unless that is turned off in its settings. The key is sent as `Authorization: Bearer <key>`. It is read from the process secret `MCPHUB_KEY`, then from the environment variable of that name, then from `key` in `hub.json`. With no key, no header is sent. When the hub answers 401 or 403, the `ready` line and the failed call say the hub denied the request, not that it is not running.

The kernel does not pass secret-like variable names to a capability process, so `MCPHUB_KEY` set in the shell does not reach a process the kernel starts. It arrives as a secret with `process start tools.mcp_tool_manager --env-file <file> --env MCPHUB_KEY`. The agent loop starts this process without that option, so it reads `hub.json`. `hub.json` is tracked by git. Keep a key written there out of commits.

The first servers are `time` and `fetch`. They are registered in the hub, not in this directory. A call to one tool while the hub is down still fails that call.
