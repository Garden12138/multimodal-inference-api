# curl 示例

先在当前 shell 设置密钥，不要把密钥写进命令历史之外的仓库文件。

```bash
export INFERENCE_API_KEY='替换为 .env 中的密钥'
export BASE='http://127.0.0.1:8090'
```

部署环境把 `BASE` 换成该环境配置的服务地址。不要把 `BASE` 指到已下线的 8089。本服务使用 8090。

## 健康检查

```bash
curl -sS "$BASE/healthz"
curl -sS "$BASE/v1/health" -H "Authorization: Bearer $INFERENCE_API_KEY"
curl -sS "$BASE/v2/health" -H "Authorization: Bearer $INFERENCE_API_KEY"
```

## 图片 1024

```bash
curl -sS -D - -o /tmp/image-task.json -X POST "$BASE/v1/images/generations" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary '{"model":"MiniMax-H3-Image","prompt":"A cinematic mountain lake at sunrise","size":"1024x1024"}'
```

## 图片 2048

把上一则请求里的 `size` 换成 `2048x2048`。

## 查询图片并下载

```bash
TASK_ID="$(python3 -c 'import json; print(json.load(open("/tmp/image-task.json"))["task_id"])')"
curl -sS "$BASE/v1/images/generations/$TASK_ID" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" | tee /tmp/image-status.json
URL="$(python3 -c 'import json; print(json.load(open("/tmp/image-status.json"))["assets"][0]["url"])')"
curl -sS -L "$BASE$URL" -o /tmp/image.png
```

`url` 已带签名，下载可以不带 Bearer。它是相对路径，所以要拼上 `BASE`。

## 视频文生

需要 `VIDEO_ALLOW_RESOLUTION_FALLBACK=1`。响应里的实际分辨率仍是 `608x352`。

```bash
curl -sS -D - -o /tmp/video-task.json -X POST "$BASE/v2/video_generation" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary '{"model":"MiniMax-H3","content":[{"type":"text","text":"A cinematic scene"}],"resolution":"768P","duration":5,"ratio":"16:9"}'
```

## 视频查询和下载

```bash
TASK_ID="$(python3 -c 'import json; print(json.load(open("/tmp/video-task.json"))["task_id"])')"
curl -sS "$BASE/v2/query/video_generation/$TASK_ID" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" | tee /tmp/video-status.json
python3 - <<'PY'
import json, urllib.request
task = json.load(open("/tmp/video-status.json"))["task"]
print(task["status"], task.get("resolution"))
if task["status"] == "succeeded":
    urllib.request.urlretrieve(task["content"]["url"], "/tmp/video.mp4")
    print("saved /tmp/video.mp4")
PY
```

视频 `content.url` 是绝对地址，并且只在 `succeeded` 时出现。

## 音乐

创建只表示入队。旧客户端可以继续只传 `max_duration`，范围 0.04 到 360.0。新客户端用 `duration_mode` 和 `target_duration_seconds` 指定 clip（15、30、60）或完整歌曲（180 到 300 的整数秒）。模型可以提前结束。实际长度看查询结果里的 `actual_duration_seconds`，不要用目标时长代替。字段规则见 [Music3 时长 API 契约](../reports/music3-duration-api-contract-v1.md)。真实 GPU 生成不在这些示例的执行范围内。

```bash
curl -sS -D - -o /tmp/music-task.json -X POST "$BASE/v1/music/generations" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary '{"model":"MiniMax-Music3","caption":"A cinematic orchestral soundtrack with emotional piano and strings","lyrics":"","max_duration":60.0,"seed":123456}'
```

轮询到 `succeeded` 后再下载。`assets[0].url` 是相对路径，响应应为 `audio/mpeg`。

```bash
TASK_ID="$(python3 -c 'import json; print(json.load(open("/tmp/music-task.json"))["task_id"])')"
curl -sS "$BASE/v1/music/generations/$TASK_ID" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" | tee /tmp/music-status.json
URL="$(python3 -c 'import json; print(json.load(open("/tmp/music-status.json"))["assets"][0]["url"])')"
curl -sS -L "$BASE$URL" -o /tmp/music.mp3
```

完整歌曲示例。不要同时传一个不一致的 `max_duration`。

```bash
curl -sS -D - -o /tmp/music-task.json -X POST "$BASE/v1/music/generations" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary '{"model":"MiniMax-Music3","caption":"A cinematic orchestral soundtrack with emotional piano and strings","lyrics":"","duration_mode":"full_song","target_duration_seconds":240,"seed":123456}'
```

`needs_review` 时不要用同一输入自动再创建一次。任务默认最多等待 `MUSIC_TASK_TIMEOUT_SECONDS`，未设置时是 14400 秒。单次查询请求不要堵这么久；循环查询，直到状态变成 `succeeded`、`failed` 或 `needs_review`。

图生和首末帧的请求体见 [Agent 接入](agent-integration.md)。不要使用远程图片 URL。
