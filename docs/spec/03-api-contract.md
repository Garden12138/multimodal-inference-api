# API 契约

基础地址在开发环境为 `http://127.0.0.1:8090`。除 `GET /healthz` 外，请求需要：

```http
Authorization: Bearer <INFERENCE_API_KEY>
```

调用方还必须来自 `INFERENCE_ALLOWED_CIDRS`。下载接口在通过签名校验后可以不带 Bearer，但仍受 CIDR 限制。

认证失败使用各自协议的错误体。视频：

```json
{"type":"error","error":{"type":"authorized_error","message":"Invalid or missing API key","http_code":"401"}}
```

图片：

```json
{"error":{"code":"UNAUTHORIZED","message":"Invalid or missing API key","type":"authorized_error"}}
```

## 已实现路由

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/healthz` | 进程存活，不含上游细节 |
| GET | `/v1/health` | 图片、视频和音乐 Provider 状态。顶层 `status` 只汇总图片和视频 |
| POST | `/v1/images/generations` | 创建图片任务，HTTP 202 |
| GET | `/v1/images/generations/{task_id}` | 查询图片任务 |
| POST | `/v1/music/generations` | 创建 Music3 任务，HTTP 202 |
| GET | `/v1/music/generations/{task_id}` | 查询 Music3 任务 |
| GET | `/v1/files/{asset_id}` | 下载已登记图片或 MP3，Bearer 或签名 |
| GET | `/v2/health` | 视频协议健康检查 |
| POST | `/v2/video_generation` | 创建视频任务，HTTP 200 |
| GET | `/v2/query/video_generation/{task_id}` | 查询视频任务 |
| GET | `/v2/files/{task_id}` | 签名下载视频 |

没有任务列表或取消接口。音乐只有单任务创建和查询。

## 图片

```json
{"model":"MiniMax-H3-Image","prompt":"A cinematic mountain lake at sunrise","size":"2048x2048"}
```

`size` 只允许 `1024x1024` 和 `2048x2048`。`prompt` 去掉首尾空白后为 1 到 4000 个字符。未知字段返回 422。

创建响应：

```json
{"task_id":"<32 hex>","model":"MiniMax-H3-Image","status":"queued","size":"2048x2048"}
```

查询响应：

```json
{
  "task_id": "<32 hex>",
  "model": "MiniMax-H3-Image",
  "status": "succeeded",
  "size": "2048x2048",
  "assets": [
    {
      "asset_id": "<32 hex>",
      "mime_type": "image/png",
      "url": "/v1/files/<asset_id>?expires=<unix>&signature=<hex>",
      "sha256": "<hex>",
      "size_bytes": 123
    }
  ]
}
```

`status` 取 `queued`、`submitting`、`running`、`succeeded`、`failed`、`needs_review`。失败和 `needs_review` 带 `error.code` 与 `error.message`。`needs_review` 同时带 `attention_required: true`。

成功图片必须是可解码 PNG，尺寸与 `size` 一致，并保存在本服务目录。不满足时任务为 `failed`，`error.code` 为 `RESULT_INVALID`。

## 音乐

创建是异步的。HTTP 202 只表示任务已入队。Studio 时长字段、冲突规则和实际时长语义以 [Music3 时长 API 契约](../reports/music3-duration-api-contract-v1.md) 为准。

旧客户端可以继续只传 `max_duration`：

```json
{
  "model": "MiniMax-Music3",
  "caption": "A cinematic orchestral soundtrack with emotional piano and strings",
  "lyrics": "",
  "max_duration": 60.0,
  "seed": 123456
}
```

完整歌曲客户端传模式和整数秒，不必再传 `max_duration`：

```json
{
  "model": "MiniMax-Music3",
  "caption": "A cinematic orchestral soundtrack with emotional piano and strings",
  "lyrics": "",
  "duration_mode": "full_song",
  "target_duration_seconds": 240,
  "seed": 123456
}
```

| 字段 | 规则 |
|---|---|
| `model` | 必须是 `MiniMax-Music3` |
| `caption` | 必填，去掉首尾空白后不能为空 |
| `lyrics` | 可选字符串，缺省为空字符串 |
| `max_duration` | 不传新时长字段时必填。有限数值，int 或 float 都可以，范围 0.04 到 360.0。不能是字符串或布尔值 |
| `duration_mode` | 可选，`clip` 或 `full_song`。必须和 `target_duration_seconds` 一起出现 |
| `target_duration_seconds` | 可选 JSON 整数。`clip` 为 15、30、60。`full_song` 为 180 到 300，含边界 |
| `seed` | 可选整数，范围 0 到 18446744073709551615。省略时服务生成一个 63 位随机数，并在响应里返回 |

`max_duration` 是本次生成允许的最大时长。模型可以提前结束。360 秒是节点预算上限，不是保证的成片长度。`duration_mode=clip` 的 15、30、60 分别映射为 `max_duration` 15.0、30.0、60.0。`full_song` 的目标秒数原样映射为同值浮点 `max_duration`，不会一律改成 300。实际长度是查询结果里的 `actual_duration_seconds`，从 MP3 帧头读取；读不到则为 null，任务仍可成功。0.04 是 ComfyUI 界面步进，接口不要求时长必须是 0.04 的整数倍。节点内部仍按 `round(max_duration * 25)` 计算帧数，上限 9000 帧。

新旧时长字段同时出现且归一化后不一致时返回 422，错误信息包含“冲突”。只传其中一个新字段也返回 422。

`seed` 必须用 JSON 整数传递，不能用浮点数。JavaScript 的安全整数只到 `9007199254740991`，更大的 seed 会在这类客户端里丢精度。`target_duration_seconds` 也必须是 JSON 整数，180 到 300 都在安全整数范围内。

未知字段、错误 JSON、非对象 JSON 按图片接口的错误体拒绝。请求体受 `max_body_bytes` 限制，默认 36 MiB。V1 不接受调用方修改 `cfg_scale`、`top_k`、采样器、步数、解码参数或输出格式。

只传 `max_duration=60` 时，服务把它标成 clip。创建响应：

```json
{
  "task_id": "<32 hex>",
  "model": "MiniMax-Music3",
  "status": "queued",
  "max_duration": 60.0,
  "seed": 123456,
  "duration_mode": "clip",
  "target_duration_seconds": 60
}
```

响应里的 `max_duration` 统一为浮点数。`seed` 保持整数，供省略 seed 的调用方复现这次请求。创建响应没有 `actual_duration_seconds`。

查询响应在成功时：

```json
{
  "task_id": "<32 hex>",
  "model": "MiniMax-Music3",
  "status": "succeeded",
  "max_duration": 240.0,
  "seed": 123456,
  "duration_mode": "full_song",
  "target_duration_seconds": 240,
  "actual_duration_seconds": 231.48,
  "assets": [
    {
      "asset_id": "<32 hex>",
      "filename": "<task_id>.mp3",
      "mime_type": "audio/mpeg",
      "url": "/v1/files/<asset_id>?expires=<unix>&signature=<hex>",
      "sha256": "<hex>",
      "size_bytes": 1234567
    }
  ]
}
```

上面的 `231.48` 只说明字段形态。服务不会把目标时长抄进 `actual_duration_seconds`，真实秒数必须来自 MP3。

状态与图片相同：`queued`、`submitting`、`running`、`succeeded`、`failed`、`needs_review`。失败和 `needs_review` 带 `error.code` 与 `error.message`。`needs_review` 同时带 `attention_required: true`。服务不会自动重交一次结果不确定的任务。

下载仍走 `GET /v1/files/{asset_id}`。MP3 的 `Content-Type` 是 `audio/mpeg`，`Content-Disposition` 是 `inline`。图片仍是 `attachment`。Bearer 或未过期签名都可以下载。服务先核对数据库记录和 SHA-256，再返回字节。响应里没有 ComfyUI 路径。超过音频大小上限时任务直接 `failed`，错误码是 `OUTPUT_TOO_LARGE`，不会反复下载。图片和视频原来的 `ASSET_STORAGE_FAILED` 重试不变。

音乐默认任务超时是 `MUSIC_TASK_TIMEOUT_SECONDS=14400`。图片仍是 1800 秒，视频仍是 3600 秒。超时记为 `failed`，错误码 `PROVIDER_TIMEOUT`。这和 `needs_review` 不是同一种结果。2026-12-01 只真实生成了 `max_duration=15` 的样本，轮询观察约 360 秒，成片约 15.02 秒。180、240、300 秒还没有真实 GPU 记录。14400 秒不是完成时间承诺。

图片和 MP3 的 `url` 是相对路径。视频 `content.url` 是绝对地址。两者的签名都不包含 Host。使用绝对地址时，来源仍受 CIDR 限制。

`GET /v1/health` 增加 `providers.music`。音乐 ComfyUI 不可达时，该对象为 `unreachable` 或 `degraded`，图片和视频对象保持各自结果，`/healthz` 仍只表示进程存活。

## 视频

创建请求与原 V2 子集相同。

```json
{
  "model": "MiniMax-H3",
  "content": [{"type": "text", "text": "A cinematic scene"}],
  "resolution": "768P",
  "duration": 5,
  "ratio": "16:9"
}
```

文生视频的 `ratio` 必须是 `16:9`。图生和首末帧可以是 `adaptive`、`16:9` 或省略。图片只接受 `data:image/png`、`data:image/jpeg`、`data:image/webp` 的 base64。边长 256 到 5760，宽高比 0.4 到 2.5，单张不超过 12 MiB。`role` 只允许 `first_frame` 和 `last_frame`，不能只有末帧。

`duration` 只能是整数 `5`。`resolution` 只能是 `768P`，并且 `VIDEO_ALLOW_RESOLUTION_FALLBACK=1`。否则 422。

成功创建：

```json
{"task_id":"<32 hex>"}
```

响应头：

```text
X-H3-Native-Resolution: 608x352
X-H3-Resolution-Adjusted: true
```

查询体：

```json
{
  "task": {
    "id": "<32 hex>",
    "model": "MiniMax-H3",
    "status": "succeeded",
    "created_at": 0,
    "updated_at": 0,
    "content": {"url": "http://127.0.0.1:8090/v2/files/<task_id>?expires=<unix>&signature=<hex>"},
    "resolution": "608x352",
    "requested_resolution": "768P",
    "duration": 5,
    "ratio": "16:9",
    "task_type": "generation",
    "modality": "video",
    "resolution_source": "verified_workflow_baseline"
  }
}
```

内部 `submitting` 在视频查询里显示为 `running`。`needs_review` 保持原样，并带 `attention_required` 和 `error.code=submission_uncertain`。失败时 `error.code` 仍是 `local_generation_failed`，`detail_code` 是内部错误码。

`GET /v2/files/{task_id}` 必须带未过期签名。链接约 1 小时内有效，允许的时间窗口与原实现一致，不超过当前时间加 3700 秒。文件未完成时返回 409。

`GET /v2/health`：

```json
{
  "service": "h3-minimax-v2",
  "implementation": "multimodal-inference-api",
  "status": "ok",
  "backend_connected": true,
  "native_resolution": "608x352",
  "degraded_resolution_compat": false,
  "studio_dependency": false
}
```

`backend_connected` 只表示视频 ComfyUI 的 `GET /system_stats` 返回 200。它不表示真实生成已经成功。

## 错误码

常见图片和音乐错误码：`INPUT_INVALID`、`UNAUTHORIZED`、`NOT_FOUND`、`FILE_MISSING`、`FILE_TAMPERED`、`RESULT_INVALID`、`PROVIDER_REJECTED`、`PROVIDER_TIMEOUT`、`SUBMISSION_UNCERTAIN`、`WORKFLOW_NOT_READY`、`WORKFLOW_INVALID`、`BAD_JSON`、`BODY_TOO_LARGE`、`OUTPUT_TOO_LARGE`。

`OUTPUT_TOO_LARGE` 只用于音乐结果超过大小上限。它是终态失败，不会进入可重试集合。

视频协议错误仍用 `error.type` 与 `error.message`，不用图片错误码作为外部主字段。
