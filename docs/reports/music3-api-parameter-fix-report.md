# Music3 API 参数校准报告

日期：2026-11-30。分支：`feature/api-v1-release`。基线提交：`cbe77c9`。

这篇是 2026-11-30 的参数校准记录。2026-12-01 的真实环境技术验收见 [104 Music3 验收](104-music3-acceptance-2026-12-01.md)。

本轮只改本地代码、测试和文档。没有连接 Andy 的 ComfyUI，没有连接 104，没有改模型、PyTorch 或图片/视频工作流，也没有提交或推送。

## 1. 原始问题

第一版 API 把 `max_duration` 限制成正整数，把 `seed` 只限制成非负整数。Andy 机器上的 `MiniMaxMusic3TextEncode` 实际是浮点时长：最小 0.04，节点默认 120.0，最大 `9000 / 25 = 360.0`。seed 上限是 `18446744073709551615`。

另外，超限 MP3 使用了可重试的 `ASSET_STORAGE_FAILED`，音频 `subfolder` 对绝对路径、盘符、UNC 和 NUL 检查不完整。

## 2. 修改文件

- `inference/workflows/music.py`
- `inference/api/music.py`
- `inference/api/responses.py`
- `inference/providers/comfyui/music.py`
- `inference/providers/comfyui/client.py`
- `inference/jobs/worker.py`
- `tests/test_music.py`
- `tests/test_workflows.py`
- `docs/spec/03-api-contract.md`
- `docs/spec/02-architecture.md`
- `docs/integration/agent-integration.md`
- `docs/integration/curl-examples.md`
- `docs/implementation-inventory.md`
- `docs/reports/music3-local-implementation.md`
- `docs/reports/music3-api-parameter-fix-report.md`

常量写在本仓库，不导入 ComfyUI 包：

| 常量 | 值 |
|---|---|
| `MUSIC_FPS` | 25 |
| `MUSIC_MAX_AUDIO_FRAMES` | 9000 |
| `MUSIC_MIN_DURATION` | 0.04 |
| `MUSIC_DEFAULT_DURATION` | 120.0 |
| `MUSIC_MAX_DURATION` | 360.0 |
| `SEED_MIN` / `SEED_MAX` | 0 / 18446744073709551615 |

`MUSIC_DEFAULT_DURATION` 只记录节点默认值。请求里仍然必须带 `max_duration`。

## 3. 参数契约

| 字段 | 校准前 | 校准后 |
|---|---|---|
| `max_duration` | 正整数 | 必填有限数值，int 或 float。范围 0.04 到 360.0。不要求是 0.04 的整数倍 |
| 时长类型 | API、数据库、工作流都可能是 int | 校验后统一为 float，再写入任务和工作流 |
| `seed` | 非负整数，无上限 | 整数，0 到 18446744073709551615。省略时仍用 `secrets.randbits(63)` |
| 帧数 | 未定义 | 不在 API 里换算后回写。ComfyUI 仍按 `min(9000, max(1, round(duration * 25)))` 处理 |

已验证工作流文件里的整数 `60` 没有改。提交时若请求是 `60` 或 `60.0`，节点收到的都是 `60.0`。

## 4. 新增错误处理

- 非法时长和 seed 在 API 层返回 `INPUT_INVALID` / 422，并且工作流层用同一套函数拒绝。非法请求不会调用 ComfyUI。
- JSON 的 `NaN`、`Infinity`、`-Infinity` 只在音乐请求解析时转成浮点，再被时长校验拒绝。图片和视频解析不变。
- 音乐结果超过 `max_output_audio_bytes` 时使用 `OUTPUT_TOO_LARGE`。它不在 `TRANSIENT` 里，任务直接 `failed`，不会反复下载。
- 图片、视频以及下载中断仍使用 `ASSET_STORAGE_FAILED`，重试行为不变。
- `safe_subfolder()` 允许空字符串和普通相对目录，拒绝 `..`、POSIX 绝对路径、Windows 盘符、UNC、反斜杠穿越和 NUL。

## 5. 新增测试

`tests/test_music.py`：

- 时长：接受 0.04、0.08、15.04、60、60.0、120.0、360.0；拒绝 0、0.039、360.04、-1、true、NaN、Infinity、-Infinity、`"60"`。
- seed：接受 0、1 和 18446744073709551615；拒绝 -1、18446744073709551616、1.5、true。
- 工作流节点收到 15.04 和 60.0；360 可以通过；360.04 和非法 seed 在提交前被拒绝。
- 路径安全场景，以及非法 `subfolder` 不会发出 `/view`。
- 超限 MP3 得到 `OUTPUT_TOO_LARGE`，只下载一次，也不会再次提交。

`tests/test_workflows.py` 补了 15.04、60.0、360.0 和越界时长、越界 seed。原有测试没有删除。

## 6. 自动化测试

`.venv/bin/python -m pytest`，Python 3.10.9：

```text
50 passed, 1 skipped, 1 warning in 2.55s
```

跳过的是原有 `test_optional_external_workflow_bytes`，因为没有 `INFERENCE_REFERENCE_WORKFLOW_DIR`。警告是 Starlette 对当前 httpx 的既有弃用提示。没有失败测试。

`python -m compileall -q inference app.py` 通过。六份工作流 SHA-256 与 manifest 一致。仓库没有配置 mypy、ruff 或独立构建命令。

## 7. 文档

已更新 API 契约、架构说明、Agent 接入、curl 示例和实现盘点。合法示例为：

```json
{
  "model": "MiniMax-Music3",
  "caption": "A cinematic orchestral soundtrack with emotional piano and strings",
  "lyrics": "",
  "max_duration": 60.0,
  "seed": 123456
}
```

文档说明了最大时长、360 秒预算、成片长度以 MP3 为准，以及 JavaScript 大整数 seed 的精度限制。

## 8. 未解决

- 没有用 0.04、120、360 或新的 seed 上限在 Andy 上重新生成。
- 服务不解码 MP3，不回传实际音频秒数。
- 超过 JavaScript 安全整数的 seed 仍可能被浏览器客户端写坏；API 只接受 JSON 整数。
- 104 的 `.env` 和部署没有变化。

## 9. 推送和 104 验收

本地测试已经通过，工作区改动还没有提交。按本轮要求，现在不能推送。

104 部署验收还没开始。下一阶段需要先审核并推送，再单独部署，并用真实 ComfyUI 验收。不能把这次 Mock 结果写成 GPU 通过。
