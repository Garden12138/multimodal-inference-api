# Music3 时长 API 契约 V1

这份契约描述 `multimodal-inference-api` 里已经实现的行为。Studio 后续开发以本文为准。

目标时长是生成预算，不是成片保证。`succeeded` 只表示 MP3 已保存并通过现有校验，不表示歌曲质量通过。

## 1. 端点

没有新增路由。

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/v1/music/generations` | 创建任务，HTTP 202，立即返回 |
| GET | `/v1/music/generations/{task_id}` | 查询任务 |
| GET | `/v1/files/{asset_id}` | 下载 MP3，签名或 Bearer |

`task_id` 是 32 位小写十六进制。不符合这个格式的查询返回 404。图片任务 id 不能从音乐接口查到，音乐任务 id 也不能从图片接口查到。

除 `GET /healthz` 外，创建和查询需要：

```http
Authorization: Bearer <INFERENCE_API_KEY>
Content-Type: application/json
```

调用方 IP 仍必须落在 `INFERENCE_ALLOWED_CIDRS`。签名算法、CIDR 和文件访问没有放宽。不要把签名 URL 写入日志。

## 2. 请求字段

`POST /v1/music/generations` 只接受这些字段：

| 字段 | 类型 | 是否必填 | 规则 |
|---|---|---|---|
| `model` | string | 是 | 只能是 `MiniMax-Music3` |
| `caption` | string | 是 | 去掉首尾空白后不能为空 |
| `lyrics` | string | 否 | 缺省为 `""`。传入时必须是字符串 |
| `seed` | int | 否 | JSON 整数，0 到 18446744073709551615。缺省时服务生成小于 2^63 的整数，并在响应里返回 |
| `max_duration` | number | 条件必填 | 见下一节。有限数值，0.04 到 360.0。JSON 整数或小数都可以。字符串、布尔值、NaN、Infinity 都拒绝 |
| `duration_mode` | string | 条件必填 | `clip` 或 `full_song`，区分大小写 |
| `target_duration_seconds` | int | 条件必填 | JSON 整数。不能是 `240.0`、`"240"`、`true` 或 `null` |

未知字段返回 422，错误码 `INPUT_INVALID`，消息是 `请求包含不支持的字段。`。不能传 `cfg_scale`、`top_k`、采样器、步数、解码参数或输出格式。

### 2.1 快速片段 `clip`

`target_duration_seconds` 只能是 `15`、`30`、`60`。

```json
{
  "model": "MiniMax-Music3",
  "caption": "warm Rhodes piano and dusty drums",
  "lyrics": "",
  "duration_mode": "clip",
  "target_duration_seconds": 30
}
```

### 2.2 完整歌曲 `full_song`

`target_duration_seconds` 是 180 到 300 的整数，含 180 和 300。210、255 这类中间值可以。179 和 301 拒绝。

```json
{
  "model": "MiniMax-Music3",
  "caption": "a full song with piano and strings",
  "lyrics": "",
  "duration_mode": "full_song",
  "target_duration_seconds": 240
}
```

## 3. 时长字段如何共存

三条合法路径：

1. 只传 `max_duration`。这是旧客户端路径，范围仍是 0.04 到 360.0。
2. 只传 `duration_mode` 和 `target_duration_seconds`。服务自己算出 `max_duration`。
3. 三个字段都传，且 `max_duration` 归一化后与目标秒数相差不超过 `1e-9`。例如 `target_duration_seconds=30` 且 `max_duration=30` 或 `30.0` 可以通过。

非法路径都返回 422，不会创建任务，也不会向 ComfyUI 提交：

| 请求 | 结果 |
|---|---|
| 两个新字段都没有，也没有 `max_duration` | 422，消息为 `max_duration 必须是 0.04 到 360 之间的有限数值。` |
| 只传 `duration_mode` 或只传 `target_duration_seconds` | 422，消息为 `duration_mode 和 target_duration_seconds 必须同时提供。` |
| `duration_mode` 不是 `clip` 或 `full_song` | 422，消息为 `duration_mode 只能是 clip 或 full_song` |
| `target_duration_seconds` 不是 JSON 整数 | 422，消息为 `target_duration_seconds 必须是整数秒` |
| `clip` 的目标不是 15、30、60 | 422，消息为 `clip 的 target_duration_seconds 只能是 15、30 或 60` |
| `full_song` 的目标不在 180 到 300 | 422，消息为 `full_song 的 target_duration_seconds 必须是 180 到 300 之间的整数秒` |
| 新字段算出的时长和 `max_duration` 不一致 | 422，消息为 `max_duration 与 duration_mode、target_duration_seconds 冲突。` |
| `max_duration` 本身越界或类型错误 | 422，消息为 `max_duration 必须是 0.04 到 360 之间的有限数值` |

错误体与图片接口相同：

```json
{
  "error": {
    "code": "INPUT_INVALID",
    "message": "max_duration 与 duration_mode、target_duration_seconds 冲突。",
    "type": "unprocessable_entity_error"
  }
}
```

`duration_mode=clip` 再带 `max_duration=60`、但不带 `target_duration_seconds`，也是 422。服务不会把它悄悄当成旧请求。

## 4. 映射到 ComfyUI `max_duration`

工作流文件没有改。提交时仍只替换五个字段：caption、lyrics、`37:13.inputs.max_duration`、seed、filename prefix。`max_duration` 写入浮点数。

| 用户输入 | 节点 `max_duration` |
|---|---|
| clip 15 | 15.0 |
| clip 30 | 30.0 |
| clip 60 | 60.0 |
| full_song 180 | 180.0 |
| full_song 210 | 210.0 |
| full_song 240 | 240.0 |
| full_song 255 | 255.0 |
| full_song 300 | 300.0 |
| 只传 `max_duration=90` | 90.0 |
| 只传 `max_duration=15.04` | 15.04 |
| 只传 `max_duration=360` | 360.0 |

完整歌曲不会被固定写成 300。旧的自由时长也不会被改成最近的 clip 或完整歌曲档位。节点仍用 `round(max_duration * 25)` 计算音频帧，上限 9000 帧。服务不把帧数当作请求字段。

## 5. 旧请求的附加标记

只传 `max_duration` 时，生成值不变。响应里会多两个可空字段，方便 Studio 显示：

| `max_duration` | `duration_mode` | `target_duration_seconds` |
|---|---|---|
| 正好 15、30 或 60 | `clip` | 对应整数 |
| 正好是 180 到 300 的整数秒，例如 240.0 | `full_song` | 对应整数 |
| 其他合法值，例如 0.04、15.04、90、120、360 | `null` | `null` |

这只影响响应和任务 metadata，不改变送进工作流的数值。数据库里已有的旧任务如果没有这两个键，查询时也是 `null`，不会 500。

## 6. 创建响应

HTTP 202。创建函数只写数据库，不等待 ComfyUI。响应里的 `status` 是入库时的 `queued`。后台 Worker 可能在响应发出前后开始提交，调用方仍要轮询，不能把 202 当成 MP3 已经生成。

```json
{
  "task_id": "0123456789abcdef0123456789abcdef",
  "model": "MiniMax-Music3",
  "status": "queued",
  "max_duration": 240.0,
  "seed": 123456,
  "duration_mode": "full_song",
  "target_duration_seconds": 240
}
```

`max_duration` 是浮点数。`target_duration_seconds` 在有目标时是整数，否则是 `null`。创建响应不包含 `actual_duration_seconds`。

## 7. 查询响应

`GET /v1/music/generations/{task_id}` 始终包含下面三个时长字段。排队中的 `actual_duration_seconds` 是 `null`。

成功：

```json
{
  "task_id": "0123456789abcdef0123456789abcdef",
  "model": "MiniMax-Music3",
  "status": "succeeded",
  "max_duration": 240.0,
  "seed": 123456,
  "duration_mode": "full_song",
  "target_duration_seconds": 240,
  "actual_duration_seconds": 231.48,
  "assets": [
    {
      "asset_id": "abcdef0123456789abcdef0123456789",
      "filename": "0123456789abcdef0123456789abcdef.mp3",
      "mime_type": "audio/mpeg",
      "url": "/v1/files/abcdef0123456789abcdef0123456789?expires=1700000000&signature=<hex>",
      "sha256": "<hex>",
      "size_bytes": 1234567
    }
  ]
}
```

`231.48` 只说明字段形态。实现不会把 240 抄进实际时长。

失败和 `needs_review`：

```json
{
  "task_id": "0123456789abcdef0123456789abcdef",
  "model": "MiniMax-Music3",
  "status": "failed",
  "max_duration": 240.0,
  "seed": 123456,
  "duration_mode": "full_song",
  "target_duration_seconds": 240,
  "actual_duration_seconds": null,
  "assets": [],
  "error": {
    "code": "PROVIDER_TIMEOUT",
    "message": "任务等待超时，未自动重新提交。"
  }
}
```

`needs_review` 另外带 `"attention_required": true`。

状态机没有变：

| 状态 | 含义 |
|---|---|
| `queued` | 已入库，Worker 尚未领取 |
| `submitting` | Worker 已领取，正在向 ComfyUI 提交 |
| `running` | 已拿到上游任务号，正在轮询 |
| `succeeded` | MP3 已保存 |
| `failed` | 明确失败，包括超时、上游拒绝、结果无效、文件过大 |
| `needs_review` | 不能确认上游是否接受了任务。不要自动用同一输入再创建 |

## 8. 实际时长

`actual_duration_seconds` 的来源：

1. Worker 下载到 MP3 字节后，在同一事务里保存文件、写入时长、把任务标成 `succeeded`。
2. 读取使用标准库解析 MPEG 帧，不调用 ffprobe，也不新增音频库。仓库里原来没有可复用的时长读取函数。
3. 先跳过落在文件内部的 ID3v2。然后逐帧读取 MPEG 头。
4. 第一帧如果是 Layer III，并且在标准 side-info 偏移处有 `Xing` 或 `Info` 总帧数，只有声明帧数等于实际扫描到的完整 MPEG 帧数时，才用声明帧数 × 每帧样本数 / 采样率。两者不一致时字段为 `null`，不采用声明帧数。
5. 没有 `Xing` 或 `Info` 时，秒数 = 已完整读到的帧样本数之和 / 采样率。文件末尾的 128 字节 `TAG` 会停下来，不当成音频帧。
6. 多个 MP3 时只测量第一段音频。当前工作流只产出一个 MP3。
7. 读不到完整帧、Xing/Info 声明帧数和完整帧数不一致，或读取抛错：字段为 `null`，记一条 warning，消息包含 `duration unreadable` 和 task id。日志不写 lyrics，也不写签名 URL。
8. 读取失败不改变任务成功状态，不删除文件，不把成功改成失败。
9. 不补静音、不循环、不截断、不改 MP3 元数据。

因此目标 240 秒的任务可以成功返回 200 多秒，也可以在读取失败时返回 `null`。Studio 必须把这两个字段分开显示。

## 9. 异步与超时

创建请求只写数据库并返回 202。浏览器不能同步等待生成。

轮询建议：

1. 保存 `task_id`。
2. 每 5 秒调用一次查询。单次 HTTP 超时用短超时，例如 30 秒。
3. 直到状态是 `succeeded`、`failed` 或 `needs_review`。
4. 成功后再用 `assets[0].url` 下载。相对路径拼到 API 根地址上。`Content-Type` 是 `audio/mpeg`，`Content-Disposition` 是 `inline`。
5. 下载仍可用 Bearer，或使用响应里的签名 query。来源 IP 仍受 CIDR 限制。

服务端超时：

| 设置 | 默认 | 本次是否改变 |
|---|---|---|
| `MUSIC_TASK_TIMEOUT_SECONDS` | 14400 | 默认从 5400 改为 14400。变量名不变 |
| `MUSIC_POLL_INTERVAL_SECONDS` | 5 | 否 |
| `MUSIC_REQUEST_TIMEOUT_SECONDS` | 120 | 否。这是单次 ComfyUI HTTP 超时，不是整首歌的上限 |
| `IMAGE_TASK_TIMEOUT_SECONDS` | 1800 | 否 |
| `VIDEO_TASK_TIMEOUT_SECONDS` | 3600 | 否 |

音乐超时从任务进入 `submitting` 的 `started_at` 起算。超过后状态为 `failed`，`error.code` 为 `PROVIDER_TIMEOUT`，消息为 `任务等待超时，未自动重新提交。`。服务不会自动再提交。ComfyUI 里的原任务可能还在跑，需要人工确认后再决定是否新建。

14400 秒不是耗时承诺。2026-12-01 的 15 秒样本轮询观察约 360 秒，不能据此线性推算 180、240、300 秒歌曲的完成时间。选择 14400 是因为原来的 5400 秒默认值可能在长歌曲上过早失败，同时不改图片和视频的超时。

## 10. Studio 怎么接

提交：

- 快速片段按钮发 `duration_mode=clip` 和 `15`、`30` 或 `60`。不要再额外发一个不同的 `max_duration`。
- 完整歌曲用整数输入或滑杆，限制在 180 到 300，发 `duration_mode=full_song`。
- 新界面可以不传 `max_duration`。
- 如果某个旧组件仍会带上 `max_duration`，它必须等于目标秒数，否则接口会 422。

展示：

- 目标时长读 `target_duration_seconds`。它为 `null` 时，再显示 `max_duration`，并标明这是旧的自由时长预算。
- 实际时长只读 `actual_duration_seconds`。
- 排队、运行中看到 `null` 是正常的。
- 成功后仍是 `null`：文件可以下载，界面写“实际时长未能读取”，不要填目标值。
- 成功后的数字小于目标：按提前自然结束展示，不要当成接口错误。
- 不要用目标时长画一条“已经生成到第 N 秒”的进度。服务没有这种进度。

错误：

- 422：把 `error.message` 展示给用户，不要重试同一份非法请求。
- `PROVIDER_TIMEOUT` 和 `needs_review`：不要自动再创建。提示需要人工查看。
- 下载 403：检查 CIDR 和签名是否过期，不要改签名算法。

## 11. 数据库

不需要迁移。`inference_tasks.params_json` 增加这些键：

- `duration_mode`：`clip`、`full_song` 或 JSON `null`
- `target_duration_seconds`：整数或 JSON `null`
- `actual_duration_seconds`：成功后才写入，数字或 JSON `null`

`schema_migrations` 仍是版本 1。旧库可以直接打开。旧行缺键时，查询代码用缺省 `null`。

## 12. 兼容性

- 路由仍是 `/v1/music/generations`。
- `max_duration` 没有删除，也没有改范围。
- 旧客户端忽略新增的响应字段即可继续工作。
- 会拒绝未知响应字段的客户端需要改成允许 `duration_mode`、`target_duration_seconds`、`actual_duration_seconds`。
- 图片和视频的请求、响应、超时和 Worker 池没有接这组字段。

## 13. 还不在本契约里

- 不接入 LLM。
- 不做续写、局部重绘、换伴奏或剪辑。
- 不保证实际秒数等于目标秒数。
- 不把 API `succeeded` 当成试听通过。
- 180、240、300 秒的真实 GPU 生成、耗时、编码参数和人工试听都还没有做。
