<h1 align="center" id="top">Chain-of-Thought Stripping</h1>
<p align="center">轻量的 Responses API 本地代理，剥离历史请求中的加密思维链，保留压缩后的上下文。</p>
<p align="center"><a href="./README.md">English</a> | 简体中文</p>

<p align="center">
  <a href="./cot_strip.py"><img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9%2B-3776AB" /></a>
  <a href="./LICENSE"><img alt="AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-52a67c" /></a>
</p>

## 功能

当网关把相邻两轮请求分配给不同的后端时，新后端可能无法识别上一轮生成的引用。将 `cot_strip.py` 放在 Codex 和网关之间，即可在转发时清理这些字段。

| 功能 | 处理方式 |
| --- | --- |
| 思维链剥离 | 移除顶层的 `previous_response_id`，清理普通输入项的 `id` 和 `encrypted*` 字段。 |
| 上下文压缩兼容 | 完整保留 `compaction`、`compaction_summary` 和 `context_compaction`，包括恢复上下文需要的加密内容。 |
| 工具调用 | 保留 `call_id`、工具参数、执行结果和消息正文。 |
| 流式响应 | 收到 SSE 数据即转发，同时传递上游状态码和 `x-codex-turn-state` 等路由响应头。 |

字段清理适用于发往 `/v1/responses` 和 `/v1/responses/compact` 的未压缩 JSON。客户端需要提供对话历史和网关凭据，后端仍需支持读取已有的压缩项。

## 快速开始

使用 Python 3.9 或更高版本，仅依赖标准库。将下方的 `https://gateway.example.com` 换成你的网关地址，省略末尾的 `/v1`。

```sh
git clone git@github.com:VirtualGemini/chain-of-thought-stripping.git
cd chain-of-thought-stripping
python3 -I cot_strip.py 18081 https://gateway.example.com
```

在 `~/.codex/config.toml` 当前使用的模型提供商配置段中设置以下两项，然后重启 Codex。

```toml
base_url = "http://127.0.0.1:18081/v1"
wire_api = "responses"
```

代理监听 `127.0.0.1`，支持 HTTP GET 和 POST。发送 POST 请求时需指定正文长度，最大支持 128 MiB。

## 配置

| 环境变量 | 说明 |
| --- | --- |
| `UPSTREAM` | 网关地址。启动命令省略地址时必填。 |
| `PORT` | 本地端口，默认 `18081`。 |
| `LOG` | 日志文件路径，默认输出到标准错误。可通过 `auth` 短指纹对比同一次运行中的鉴权头是否一致。 |
| `DUMP_DIR` | 转发后的 POST 正文保存目录，默认关闭。文件可能包含对话正文和工具输出。 |

执行 `python3 -m unittest -v`，通过本地模拟网关运行测试。

## 许可证

[GNU Affero General Public License v3.0 only](./LICENSE)
