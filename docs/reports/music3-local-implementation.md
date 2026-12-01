# Music3 本地实现报告

参数范围已按节点源码校准，见 [参数校准报告](music3-api-parameter-fix-report.md)。下面保留第一次本地接入时的记录。

日期：2026-11-30。范围只限本仓库的本地代码、Mock 测试和文档。

这篇是 2026-11-30 的本地开发记录。真实环境技术验收已在 2026-12-01 完成，见 [104 Music3 验收](104-music3-acceptance-2026-12-01.md)。下文里的 PENDING 只描述当时的本地阶段。

## 行为

外部 Agent 调用 `POST /v1/music/generations` 创建异步任务，再 `GET /v1/music/generations/{task_id}` 查询。成功后用现有 `GET /v1/files/{asset_id}` 下载 MP3。调用方不需要知道后端是 ComfyUI。

- Provider：`comfyui_minimax_music3`
- 媒体 / 模式 / 模型：`audio` / `t2m` / `MiniMax-Music3`
- 音频 Worker 与图片、视频分开，默认 1 个
- 可替换字段只有 caption、lyrics、max_duration、seed、filename_prefix
- 输出从 history 节点 `35` 的 `audio` 读取，再用返回的 filename、subfolder、type 下载
- 提交结果无法确认时进入 `needs_review`，不自动重交
- 音乐上游不可达不会阻止 API 启动，也不会改图片和视频的健康结果

## 工作流哈希

源文件和 `workflows/music/t2m_api.json` 字节相同。

```text
898a1375bd11481ecb5f8a587946a43819646ccb11a9aa1a5f4ba64159b55980
6062 bytes
```

当时接口只接受正整数。节点源码确认后的范围见参数校准报告。

## 测试

命令：`.venv/bin/python -m pytest`，Python 3.10.9。

```text
48 passed, 1 skipped, 1 warning in 2.50s
```

跳过的是原有的 `test_optional_external_workflow_bytes`，因为没有设置 `INFERENCE_REFERENCE_WORKFLOW_DIR`。警告是 Starlette 对当前 httpx 的既有弃用提示。

另外执行了 `python -m compileall -q inference app.py`，以及 CI 里的工作流 SHA-256 检查。六份工作流都与 manifest 一致，Music3 副本与 integration kit 原文件字节相同。图片和视频工作流文件没有改。

Music3 测试覆盖了鉴权和 CIDR、字段校验、工作流哈希和五字段差异、提交成功与拒绝、history 状态、节点 35 的音频发现、MP3 登记和签名下载、过期签名、篡改和丢失、超时与连接失败、`needs_review` 不重交、轮询重试、重启恢复，以及音频 Worker 不挡住图片和视频。这些都是 Mock，不是真实 GPU 验收。

## 和 SPEC 的差异

- 数据库没有限制 `media_type`，所以没有新增迁移。测试确认旧的图片和视频行仍可读取。
- `/v1/health` 顶层 `status` 仍只汇总图片和视频。`providers.music` 单独报告状态，`reserved_providers` 已去掉。音乐健康检查自身抛错时，接口仍返回图片和视频状态。
- 创建和查询响应多返回 `seed`。省略 seed 时服务用 `secrets.randbits(63)` 生成。第一版没有 seed 上限；校准后的上限是 18446744073709551615。
- 音频结果沿用现有输出大小保护，默认上限 100 MiB，不是环境变量。
- 版本号仍是 `1.0.0`。历史 V1 验收报告里的 “music not_implemented” 没有改写，那些记录描述的是当时的验收。

## 已知限制

- MP3 校验只看非空、ID3 头或 MPEG 帧同步，没有引入新的解码库。
- 时长的实际上限要等 ComfyUI 节点拒绝，本次不能从工作流示例推断。
- 没有流式生成、取消、配额或 OpenAI Audio 兼容。
- 节点 `35` 若返回多个合法 MP3，会全部登记。常见情况是一个 `{task_id}.mp3`。

## 后续

1. 审核这次本地改动。
2. 需要时再提交并推送 GitHub。
3. 部署 104 时再把 `MUSIC_COMFYUI_BASE_URL` 设为 `http://192.168.10.35:8191`。不要停止 8089、8189、8190、8191。
4. 当时的真实 GPU 验收尚未进行。后续结果见 2026-12-01 验收报告。
