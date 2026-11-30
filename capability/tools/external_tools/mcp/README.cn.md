# mcp

[English](README.md) | 中文

本进程只面向本机的 [MCPHub](https://github.com/samanhappy/mcphub)。服务器由 MCPHub 连接。本进程只列出并调用它已经提供的工具。

| 文件 | 职责 |
|---|---|
| `mcp_tool_manager_plugin.py` | 一次工具调用的 `load`，以及进程声明 `capability_profile` |
| `hub.json` | `url` 是网关地址，`key` 是它的 Bearer 密钥。默认地址是 `http://127.0.0.1:3000/mcp` |

`load` 只接受 `kind: tool`。名字为空或 `list` 时，返回 MCPHub 正在提供的工具。其他名字则调用那个工具。能力名仍是 `tools.mcp_tool_manager`。

`live_tool_schemas()` 在这个进程变为就绪时要这份名单，最多等两秒。名单写在 `ready` 行上。循环不会发送 `list`。网关没开或两秒内没有回答时，进程仍然就绪，`ready` 行说明 `MCPHub is not running`。网关开起来并且这个进程再次启动之后，工具才会装上。

MCPHub 的 `/mcp` 默认要 Bearer 密钥，除非在它的设置里关掉。密钥以 `Authorization: Bearer <密钥>` 发出。先读进程秘密 `MCPHUB_KEY`，再读同名环境变量，最后读 `hub.json` 的 `key`。没有密钥就不带这个请求头。网关回答 401 或 403 时，`ready` 行和失败的那次调用说的是网关拒绝了请求，不是没有运行。

内核不把名字像秘密的环境变量交给能力进程，所以在 shell 里设的 `MCPHUB_KEY` 到不了内核启动的进程。它要作为秘密送进来：`process start tools.mcp_tool_manager --env-file <文件> --env MCPHUB_KEY`。代理循环启动这个进程时不带这个选项，所以它读的是 `hub.json`。`hub.json` 在 git 里，写进去的密钥不要提交。

第一批服务器是 `time` 和 `fetch`。它们登记在网关里，不在本目录。网关没开时调用某一个工具，这一次调用仍然失败。
