<h1 align="center" id="top">Chain-of-Thought Stripping</h1>
<p align="center">A local Responses API proxy that strips encrypted reasoning from replayed input and preserves compacted context.</p>
<p align="center">English | <a href="./README.zh-CN.md">简体中文</a></p>

<p align="center">
  <a href="./cot_strip.py"><img alt="Python 3.9+" src="https://img.shields.io/badge/Python-3.9%2B-3776AB" /></a>
  <a href="./LICENSE"><img alt="AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-52a67c" /></a>
</p>

## Features

When a gateway routes successive turns to different backends, a backend may reject references issued by another one. Run `cot_strip.py` between Codex and your gateway to clean up replayed requests.

| Feature | Behavior |
| --- | --- |
| Reasoning cleanup | Removes top-level `previous_response_id` and drops `id` and `encrypted*` fields from ordinary input items. |
| Context compaction | Keeps `compaction`, `compaction_summary` and `context_compaction` items intact, including their encrypted payloads. |
| Tool calls | Preserves `call_id`, arguments, results and message content. |
| Streaming | Forwards SSE data as it arrives, along with upstream status codes and routing headers such as `x-codex-turn-state`. |

Filtering applies to uncompressed JSON sent to `/v1/responses` and `/v1/responses/compact`. The client must supply the conversation history and its own gateway credentials. A backend must still be able to read the saved compaction item.

## Quick start

Use Python 3.9 or later. The script uses the standard library. Replace `https://gateway.example.com` with your gateway address, omitting the trailing `/v1`.

```sh
git clone git@github.com:VirtualGemini/chain-of-thought-stripping.git
cd chain-of-thought-stripping
python3 -I cot_strip.py 18081 https://gateway.example.com
```

In the active provider section of `~/.codex/config.toml`, set the following two fields and restart Codex.

```toml
base_url = "http://127.0.0.1:18081/v1"
wire_api = "responses"
```

The listener binds to `127.0.0.1`. Use GET or POST over HTTP. POST bodies must have a known length and fit within 128 MiB.

## Configuration

| Environment variable | Purpose |
| --- | --- |
| `UPSTREAM` | Gateway URL. Required when omitted from the command line. |
| `PORT` | Local port. Defaults to `18081`. |
| `LOG` | Log file. Defaults to standard error. The `auth` tag identifies matching authorization headers within a single run. |
| `DUMP_DIR` | Optional directory for outgoing POST bodies. Files can contain conversation text and tool output. Disabled by default. |

Run `python3 -m unittest -v` to test against a local mock gateway.

## License

[GNU Affero General Public License v3.0 only](./LICENSE)
