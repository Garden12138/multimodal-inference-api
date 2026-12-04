# Agent 接入

本服务可以直接被没有 Studio 账号的 Agent 调用。示例地址使用本机 `8090`。部署环境把 `BASE` 设成该环境配置的服务地址，不要写死进仓库，也不要指向已下线的 8089。密钥从环境变量读取。

契约和错误码以 [API 契约](../spec/03-api-contract.md) 为准。图片状态使用 `error.code`。视频失败对外仍是 `local_generation_failed`，`needs_review` 对外是 `submission_uncertain` 并带 `attention_required`。内部的 `submitting` 在视频查询里显示为 `running`。

```bash
export INFERENCE_API_KEY='替换为服务端密钥'
export BASE='http://127.0.0.1:8090'
```

视频示例要求服务端 `VIDEO_ALLOW_RESOLUTION_FALLBACK=1`。查询结果中的 `resolution` 应为 `608x352`，不要把它当成 768P 播放画质。

下面的 Python 使用 `requests`。创建任务成功只表示已入队。生成完成以查询状态为准。`needs_review` 时不要自动用同一输入再创建一次。音乐同样是异步任务。15 秒上限的真实样本已在 2026-12-01 通过；360 秒仍只是参数上限。

## API Key

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/v1/health"
curl -sS "$BASE/v1/health" -H "Authorization: Bearer $INFERENCE_API_KEY"
```

```python
import os
import requests

base = os.environ["BASE"]
key = os.environ["INFERENCE_API_KEY"]
headers = {"Authorization": "Bearer " + key}

missing = requests.get(base + "/v1/health", timeout=10)
print(missing.status_code)  # 401

health = requests.get(base + "/v1/health", headers=headers, timeout=10)
health.raise_for_status()
print(health.json()["status"])
```

## 图片 1024

```bash
curl -sS -X POST "$BASE/v1/images/generations" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary '{"model":"MiniMax-H3-Image","prompt":"A cinematic mountain lake at sunrise","size":"1024x1024"}'
```

```python
import os
import requests

base = os.environ["BASE"]
headers = {"Authorization": "Bearer " + os.environ["INFERENCE_API_KEY"]}
response = requests.post(
    base + "/v1/images/generations",
    headers=headers,
    json={
        "model": "MiniMax-H3-Image",
        "prompt": "A cinematic mountain lake at sunrise",
        "size": "1024x1024",
    },
    timeout=30,
)
response.raise_for_status()
print(response.status_code, response.json())
```

## 图片 2048

把 `size` 换成 `2048x2048`。其余字段不变。

```bash
curl -sS -X POST "$BASE/v1/images/generations" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary '{"model":"MiniMax-H3-Image","prompt":"A cinematic mountain lake at sunrise","size":"2048x2048"}'
```

## 视频文生

```bash
curl -sS -D - -X POST "$BASE/v2/video_generation" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary '{"model":"MiniMax-H3","content":[{"type":"text","text":"A cinematic scene"}],"resolution":"768P","duration":5,"ratio":"16:9"}'
```

```python
import os
import requests

base = os.environ["BASE"]
headers = {"Authorization": "Bearer " + os.environ["INFERENCE_API_KEY"]}
response = requests.post(
    base + "/v2/video_generation",
    headers=headers,
    json={
        "model": "MiniMax-H3",
        "content": [{"type": "text", "text": "A cinematic scene"}],
        "resolution": "768P",
        "duration": 5,
        "ratio": "16:9",
    },
    timeout=30,
)
response.raise_for_status()
print(response.headers.get("X-H3-Native-Resolution"), response.json())
```

## 视频图生

```python
import base64
import os
from pathlib import Path

import requests

def image_item(path, role):
    path = Path(path)
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}[path.suffix.lower()]
    uri = "data:" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": uri}, "role": role}

base = os.environ["BASE"]
headers = {"Authorization": "Bearer " + os.environ["INFERENCE_API_KEY"]}
response = requests.post(
    base + "/v2/video_generation",
    headers=headers,
    json={
        "model": "MiniMax-H3",
        "content": [
            {"type": "text", "text": "The subject turns toward the camera"},
            image_item("first.png", "first_frame"),
        ],
        "resolution": "768P",
        "duration": 5,
        "ratio": "adaptive",
    },
    timeout=60,
)
response.raise_for_status()
print(response.json())
```

对应 curl 需要先自己生成 data URL。不要把 `http://` 图片地址放进 `image_url.url`。

```bash
python3 - <<'PY' > /tmp/i2v.json
import base64, json
from pathlib import Path
raw = Path("first.png").read_bytes()
uri = "data:image/png;base64," + base64.b64encode(raw).decode()
json.dump({
    "model": "MiniMax-H3",
    "content": [
        {"type": "text", "text": "The subject turns toward the camera"},
        {"type": "image_url", "image_url": {"url": uri}, "role": "first_frame"},
    ],
    "resolution": "768P",
    "duration": 5,
    "ratio": "adaptive",
}, open("/dev/stdout", "w"))
PY
curl -sS -X POST "$BASE/v2/video_generation" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary @/tmp/i2v.json
```

## 视频首末帧

在图生请求的 `content` 里再加一项 `role` 为 `last_frame` 的图片。两项都要有。`ratio` 可以是 `adaptive` 或 `16:9`。

```python
content = [
    {"type": "text", "text": "The scene moves from the first frame to the last frame"},
    image_item("first.png", "first_frame"),
    image_item("last.png", "last_frame"),
]
```

`image_item` 与上一节相同。curl 同样先写成 JSON 文件再 `--data-binary`。

## 音乐

`model` 必须是 `MiniMax-Music3`。`caption` 不能为空。`lyrics` 可以省略，省略后是空字符串。时长有两条兼容路径：只传 `max_duration`（0.04 到 360.0 的有限数值），或同时传 `duration_mode` 与 `target_duration_seconds`。clip 只能是 15、30、60；完整歌曲是 180 到 300 的 JSON 整数秒。两条路径的数值冲突时返回 422。目标时长会写入 ComfyUI 的 `max_duration`，模型可以提前结束。成片长度看查询结果的 `actual_duration_seconds`，读不到时是 null，不能回填目标值。完整规则见 [Music3 时长 API 契约](../reports/music3-duration-api-contract-v1.md)。`seed` 可以省略；省略时服务生成整数并在响应里返回。传入时必须是 0 到 18446744073709551615 的 JSON 整数，不要用浮点数。JavaScript 超过 `9007199254740991` 会丢精度。不要传 `cfg_scale`、采样器或输出格式，这些由已验证工作流固定。

创建返回 HTTP 202 和 `status=queued`。之后轮询，不要把 202 当成 MP3 已经生成。

```bash
curl -sS -D - -o /tmp/music-task.json -X POST "$BASE/v1/music/generations" \
  -H "Authorization: Bearer $INFERENCE_API_KEY" \
  -H 'Content-Type: application/json' \
  --data-binary '{"model":"MiniMax-Music3","caption":"A cinematic orchestral soundtrack with emotional piano and strings","lyrics":"","max_duration":60.0,"seed":123456}'
```

```python
import os
import requests

base = os.environ["BASE"]
headers = {"Authorization": "Bearer " + os.environ["INFERENCE_API_KEY"]}
response = requests.post(
    base + "/v1/music/generations",
    headers=headers,
    json={
        "model": "MiniMax-Music3",
        "caption": "A cinematic orchestral soundtrack with emotional piano and strings",
        "lyrics": "",
        "max_duration": 60.0,
        "seed": 123456,
    },
    timeout=30,
)
response.raise_for_status()
print(response.status_code, response.json())
```

音乐默认任务超时是 14400 秒，只影响音乐。图片仍是 1800 秒，视频仍是 3600 秒。超时后状态是 `failed`，`error.code` 是 `PROVIDER_TIMEOUT`，服务不会重新提交。`needs_review` 表示不能确认 ComfyUI 是否已经接受任务，同样不要自动再创建一次。历史耗时出现过约 366 秒和 24 分 45 秒，不是承诺的完成时间。14400 秒也不是完整歌曲的完成承诺。

104 上的 Music3 ComfyUI 计划指向 Andy `192.168.10.35:8191`。本次本地开发没有改 104 的环境，也没有做真实 GPU 生成。

## 轮询

图片、视频和音乐都要轮询到终态。视频的 `submitting` 会显示成 `running`。音乐查询保持内部状态原样，包括 `submitting`。

```python
import os
import time

import requests

base = os.environ["BASE"]
headers = {"Authorization": "Bearer " + os.environ["INFERENCE_API_KEY"]}

def wait_image(task_id, timeout=1800):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = requests.get(base + "/v1/images/generations/" + task_id, headers=headers, timeout=30).json()
        if body["status"] in {"succeeded", "failed", "needs_review"}:
            return body
        time.sleep(3)
    raise TimeoutError(task_id)

def wait_video(task_id, timeout=3600):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = requests.get(base + "/v2/query/video_generation/" + task_id, headers=headers, timeout=30).json()["task"]
        if body["status"] in {"succeeded", "failed", "needs_review"}:
            return body
        time.sleep(5)
    raise TimeoutError(task_id)

def wait_music(task_id, timeout=14400):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = requests.get(base + "/v1/music/generations/" + task_id, headers=headers, timeout=30).json()
        if body["status"] in {"succeeded", "failed", "needs_review"}:
            return body
        time.sleep(5)
    raise TimeoutError(task_id)
```

```bash
TASK_ID='替换为 task_id'
curl -sS "$BASE/v1/images/generations/$TASK_ID" -H "Authorization: Bearer $INFERENCE_API_KEY"
curl -sS "$BASE/v2/query/video_generation/$TASK_ID" -H "Authorization: Bearer $INFERENCE_API_KEY"
curl -sS "$BASE/v1/music/generations/$TASK_ID" -H "Authorization: Bearer $INFERENCE_API_KEY"
```

## 下载

图片和 MP3 的 URL 是相对路径，视频 URL 是绝对路径。

```python
import os
from urllib.parse import urljoin

import requests

base = os.environ["BASE"]
headers = {"Authorization": "Bearer " + os.environ["INFERENCE_API_KEY"]}

def download_image(image_body, target):
    asset = image_body["assets"][0]
    response = requests.get(urljoin(base + "/", asset["url"].lstrip("/")), timeout=120)
    response.raise_for_status()
    open(target, "wb").write(response.content)
    return asset["sha256"]

def download_video(video_task, target):
    response = requests.get(video_task["content"]["url"], timeout=180)
    response.raise_for_status()
    open(target, "wb").write(response.content)

def download_music(music_body, target):
    asset = music_body["assets"][0]
    response = requests.get(urljoin(base + "/", asset["url"].lstrip("/")), timeout=180)
    response.raise_for_status()
    open(target, "wb").write(response.content)
    return asset["sha256"]
```

视频签名链接不需要 Bearer，而且是绝对地址。图片和 MP3 的签名链接是相对路径，同样可以不带 Bearer；带 Bearer 也可以下载。MP3 的响应类型是 `audio/mpeg`，`Content-Disposition` 是 `inline`，浏览器可以直接播放。下载前服务会核对 SHA-256。

绝对地址里的 Host 不参与签名。下载请求的来源 IP 必须在 CIDR 白名单内。来源不被允许时返回 403，已成功的任务不用重新生成。在同一台 API 上保留 path、query 和 signature，改用已允许的地址即可。

```bash
curl -sS -L "$BASE/v1/files/<asset_id>?expires=<expires>&signature=<signature>" -o image.png
curl -sS -L "$BASE/v1/files/<asset_id>?expires=<expires>&signature=<signature>" -o music.mp3
curl -sS -L "http://127.0.0.1:8090/v2/files/<task_id>?expires=<expires>&signature=<signature>" -o video.mp4
```

使用查询接口返回的 URL，不要自己拼 ComfyUI 的 `/view` 地址，也不要向调用方返回 ComfyUI 磁盘路径。
