# 架构

```text
Agent / Studio
        |
        v
Multimodal Inference API :8090
        |
        +-- Image worker --> ComfyUI :8190
        +-- Video worker --> ComfyUI :8189
        +-- Audio worker --> Music3 ComfyUI
        |                    local default 127.0.0.1:8191
        |                    104 target Andy 192.168.10.35:8191
        +-- SQLite data/inference.db
        +-- files under data/outputs and data/inputs
```

本进程不加载模型。ComfyUI 只执行工作流。业务状态、重试边界和文件所有权都在本服务。

## 模块

| 路径 | 职责 |
|---|---|
| `app.py` | ASGI 入口 |
| `inference/config.py` | 环境变量和密钥优先级 |
| `inference/api/` | 图片、音乐、视频、健康检查和文件路由 |
| `inference/auth/middleware.py` | CIDR 与 Bearer |
| `inference/db/` | SQLite、原子领取、重启恢复 |
| `inference/jobs/` | 按模态分开的 Worker |
| `inference/providers/comfyui/` | 提交、轮询、下载；视频另有参考图上传 |
| `inference/providers/base.py` | `health/submit/poll/fetch_assets` |
| `inference/assets/` | 路径约束、SHA-256 和 HMAC |
| `workflows/` | 已验证 API workflow，含 `music/t2m_api.json` |

Music3 Provider 身份是 `comfyui_minimax_music3`。它和图片、视频共用同一个 ComfyUI HTTP 客户端，只是基地址来自 `MUSIC_COMFYUI_BASE_URL`。调用方看不到 ComfyUI。

## 提交边界

1. 请求只做协议校验并写入 `queued`。
2. Worker 用 `BEGIN IMMEDIATE` 把一条 `queued` 任务改为 `submitting`。
3. 参考图上传失败发生在 `/prompt` 之前，任务记为 `failed`，因为生成请求还没发出。
4. `/prompt` 超时、连接中断，或 200 响应里没有可确认的 `prompt_id`，记为 `needs_review`。
5. 收到 `prompt_id` 后先写 `data/recovery/{task_id}.txt`，再写入数据库并进入 `running`。
6. 之后只查询原来的 `prompt_id`。查询超时和下载超时会在任务总超时前重试，不会重新提交。
7. 重启时，有 `prompt_id` 或恢复文件的任务继续查询；两者都没有的 `submitting` 任务进入 `needs_review`。

图片、视频和音频使用不同的 Worker 池，因此三种模态可以同时处于 `running`。同一模态默认串行。Music3 默认 1 个 Worker，因为模型在一块 GPU 上。

音频任务的 `media_type` 是 `audio`，`mode` 是 `t2m`。`prompt` 列保存 caption。`params_json` 保存 `caption`、`lyrics`、`max_duration`、`seed`，以及 `duration_mode`、`target_duration_seconds`。成功落盘后把 MP3 帧头读到的秒数写入 `actual_duration_seconds`；读不到则写入 null。这些键都在原有 JSON 列里，没有新表，schema 版本仍是 1。旧行缺少这些键时查询返回 null，不会报错。普通日志不写完整 lyrics，也不写 API Key 或签名 URL。

提交前只改工作流里的五个字段：`37:13.inputs.caption`、`37:13.inputs.lyrics`、`37:13.inputs.max_duration`、`37:38.inputs.seed`、`35.inputs.filename_prefix`。前缀是 `audio/inference_{task_id}`。`max_duration` 写入为 0.04 到 360.0 的浮点数。`seed` 是 0 到 18446744073709551615 的整数。采样、CFG、模型、分块解码和 MP3 V0 保持已验证基线。输出从 history 的节点 `35`、键 `audio` 读取，使用返回的 `filename`、`subfolder` 和 `type` 调用 `/view`。`subfolder` 只接受相对路径，拒绝 `..`、绝对路径、盘符、UNC 和 NUL。音乐文件超过大小上限时错误码是 `OUTPUT_TOO_LARGE`，任务直接失败。

`/v1/health` 的 `providers.music` 单独报告 `ok`、`degraded` 或 `unreachable`。顶层 `status` 仍只汇总图片和视频，避免 Andy 的 Music3 暂时不可达时把原有总状态打成异常。`/healthz` 只表示本进程存活。音乐上游不可达不会阻止进程启动。

音乐任务超时默认 14400 秒，环境变量仍是 `MUSIC_TASK_TIMEOUT_SECONDS`。图片默认 1800 秒，视频默认 3600 秒，各自独立。超时从进入 `submitting` 开始计算，结果是 `failed` / `PROVIDER_TIMEOUT`，不会重新提交。`/prompt` 的结果无法确认时仍是 `needs_review`，也不会自动再提交。14400 秒只是音乐任务上限，不是 180–300 秒歌曲一定能在时限内完成的承诺。历史日志里出现过约 366 秒和 24 分 45 秒，只说明耗时会波动，不是时限。

## 数据表

`inference_tasks`：`id`、`media_type`、`model`、`mode`、`prompt`、`params_json`、`status`、`provider`、`provider_task_id`、`created_at`、`started_at`、`finished_at`、`error_code`、`error_message`。另有运维字段 `worker_id`，用于避免两个 Worker 同时处理同一条运行中的任务。

`inference_assets`：`id`、`task_id`、`media_type`、`mime_type`、`filename`、`storage_key`、`size_bytes`、`sha256`、`created_at`。

数据库使用 WAL。领取语句要求 `status='queued'` 仍成立，`rowcount` 必须为 1。
