# Music3 完整歌曲时长 V1 — Backend 实施报告

日期：2026-12-02。仓库：`multimodal-inference-api`。只做了 Backend 和本地自动化验收。没有提交、推送、部署，也没有开始 Studio。

## 结论

| 项 | 结果 |
|---|---|
| 工作区确认 | PASS。开始时工作区干净 |
| clip 15/30/60 与 full_song 180–300 | PASS。自动化测试覆盖 |
| 旧 `max_duration` 兼容与冲突 422 | PASS |
| 映射到现有 Music3 `max_duration`，不把完整歌曲固定成 300 | PASS |
| 目标时长入库，实际时长从 MP3 读取 | PASS |
| 读取失败仍交付文件 | PASS |
| 音乐超时与图片、视频隔离，默认改为 14400 秒 | PASS |
| 数据库迁移 | 不需要 |
| 图片、视频代码与工作流 | 未改。回归测试通过 |
| 完整测试、compileall、`git diff --check` | PASS。见第 8 节 |
| 真实 180/240/300 秒 GPU 验收 | 未做。BLOCKED，留到后续人工验收 |
| 提交 / 推送 / 部署到 104 或 Andy | 未做 |

开始时：

- 路径：`/Users/cengjiada/Documents/github/multimodal-inference-api`
- 分支：`main`，与 `origin/main` 一致
- HEAD：`6beb816d20260e6892d19983b2401b2f7598bf71`
- `git status`：干净，没有需要保留的未提交修改

## 1. 修改了哪些文件

代码：

- `inference/api/music.py`：接受 `duration_mode`、`target_duration_seconds`，保留 `max_duration`，冲突返回 422，查询返回实际时长
- `inference/workflows/music.py`：clip / full_song 校验，以及旧 `max_duration` 的附加标记
- `inference/assets/mp3_duration.py`：新增，从 MP3 帧头计算秒数
- `inference/jobs/worker.py`：只对音频测量时长；失败只记日志
- `inference/db/repository.py`：成功落盘时可以把实际时长写进原有 `params_json`
- `inference/config.py`：`MUSIC_TASK_TIMEOUT_SECONDS` 的默认值从 5400 改为 14400

测试：

- `tests/test_music_duration.py`：新增
- `tests/test_config_and_security.py`：默认超时断言改为 14400，并锁住图片 1800、视频 3600

契约与实施记录：

- `docs/reports/music3-duration-api-contract-v1.md`
- `docs/reports/music3-duration-backend-v1-implementation.md`

为避免现行说明仍要求 5400 秒或把 `max_duration` 写成唯一必填字段，同步改了这些文档。2026-12-01 验收报告和 v1.1.0 发布说明没有改，它们记录的是当时的事实。

- `docs/spec/01-requirements.md`
- `docs/spec/02-architecture.md`
- `docs/spec/03-api-contract.md`
- `docs/operations/troubleshooting.md`
- `docs/deployment/local-development.md`
- `docs/deployment/server-104.md`
- `docs/integration/curl-examples.md`
- `docs/integration/agent-integration.md`
- `docs/implementation-inventory.md`

没有修改：

- `workflows/music/t2m_api.json` 以及图片、视频工作流
- `inference/providers/comfyui/image.py`
- `inference/providers/comfyui/video.py`
- `inference/workflows/image.py`
- `inference/workflows/video.py`
- `inference/assets/signing.py`
- `inference/db/database.py`
- ComfyUI、Studio、`.env`

## 2. 新增的 API 能力

仍是 `POST /v1/music/generations` 和 `GET /v1/music/generations/{task_id}`。

新请求：

```json
{
  "model": "MiniMax-Music3",
  "caption": "a full song with piano and strings",
  "duration_mode": "full_song",
  "target_duration_seconds": 240
}
```

创建响应增加 `duration_mode` 和 `target_duration_seconds`。查询响应再增加 `actual_duration_seconds`。字段细节、错误文案和 Studio 展示规则写在 `docs/reports/music3-duration-api-contract-v1.md`。

## 3. 旧 API 兼容

PASS。`max_duration` 没有删除或改名，范围仍是 0.04 到 360.0。

- 不传两个新字段时，旧校验保持不变。`tests/test_music.py::test_duration_and_seed_contract` 仍接受 0.04、15.04、60、120、360，并拒绝越界、字符串、布尔值和 NaN。
- 新字段必须成对出现。只传一个返回 422，消息是 `duration_mode 和 target_duration_seconds 必须同时提供。`
- 新字段与 `max_duration` 不一致返回 422，消息是 `max_duration 与 duration_mode、target_duration_seconds 冲突。`
- 一致时可以同时传，例如 clip 30 加 `max_duration=30.0`。
- 只传 `max_duration` 且数值正好是 15、30、60 时，响应标记为 `clip`。正好是 180 到 300 的整数秒时标记为 `full_song`。0.04、15.04、90、360 的 `duration_mode` 和 `target_duration_seconds` 为 null。工作流里的数值仍是请求原值。
- 数据库旧行没有这些键时，查询返回 null，不报错。见 `test_old_task_rows_without_duration_metadata_still_read`。

## 4. 参数映射

| 调用 | 写入 `37:13.inputs.max_duration` |
|---|---|
| clip 15 / 30 / 60 | 15.0 / 30.0 / 60.0 |
| full_song 180 / 210 / 240 / 255 / 300 | 同值的 float，不统一成 300.0 |
| 旧 `max_duration=90` | 90.0 |

证据：`tests/test_music_duration.py::test_clip_and_full_song_map_target_to_max_duration` 和 `test_legacy_max_duration_stays_compatible_and_conflicts_return_422`。断言的是提交给 ComfyUI 的 workflow JSON，不是只断言 HTTP 响应。

## 5. 长任务超时

音乐已经有独立配置 `MUSIC_TASK_TIMEOUT_SECONDS`，没有再增加第二个键。原来的默认值 5400 秒可能盖不住更长的歌曲：15 秒样本的轮询观察约 360 秒，但这不能线性承诺 180–300 秒的耗时。默认值因此改为 14400 秒。

- 未设置环境变量时，`load_settings` 得到音乐 14400、图片 1800、视频 3600。
- 只改 `MUSIC_TASK_TIMEOUT_SECONDS` 不会改图片和视频。只改 `IMAGE_TASK_TIMEOUT_SECONDS` 也不会改音乐。
- Worker 按 `media_type` 取超时。音频任务已经跑了 100 秒、音乐上限 14400、图片上限 1 时，音频保持 `running`，图片变成 `failed` / `PROVIDER_TIMEOUT`。反过来，音乐上限 10 秒且已经跑了 50 秒时，音频超时失败，同一年龄的视频在 14400 秒上限下仍是 `running`。
- 创建接口仍立即返回 202。单次 ComfyUI HTTP 超时仍是 `MUSIC_REQUEST_TIMEOUT_SECONDS=120`。轮询间隔仍是 5 秒。
- 超时从进入 `submitting` 的 `started_at` 计算，不自动重交。

证据：`test_music_settings_defaults_stay_local`、`test_music_timeout_does_not_change_image_or_video`，以及原来的 `test_music_poll_retry_restart_and_timeout`。

14400 秒仍不是完成时间承诺。104 还没有按这个默认值重新部署。

## 6. 实际音频时长

服务下载 MP3 后用 `inference/assets/mp3_duration.py` 读帧头。仓库里没有现成的 ffprobe 封装，也没有音频第三方库，所以没有加新依赖，也没有调用外部进程。这样本地测试和没有安装 ffmpeg 的环境结果一致。

- 有 `Xing` 或 `Info` 总帧数时，先核对该声明和实际扫描到的完整帧数。一致才用声明帧数 × 每帧样本数 / 采样率；不一致则返回 null，不用声明值冒充时长。
- 没有 `Xing` 或 `Info` 时，累加已经完整读到的帧。
- 测试用 MPEG1 Layer III、128 kbps、32000 Hz 的 10 帧，期望 `10 * 1152 / 32000` 秒。请求目标是 240 时，返回的实际时长等于这个短测试音频，不等于 240。
- 现有 `mp3_bytes()` 只有 ID3 和一个不完整帧。任务仍是 `succeeded`，下载字节与输入一致，`actual_duration_seconds` 为 null，并写下 `duration unreadable` 日志。
- 把读取函数打成抛出 `RuntimeError` 时，任务仍成功，文件仍可下载。

不补静音、不循环、不截断、不改文件字节。多个音频时只测量第一段；当前工作流只有一个 MP3。

## 7. 数据库

不需要迁移。`inference/db/database.py` 未改，`schema_migrations` 仍是版本 1。新键放在已有的 `params_json`。旧任务缺键时 `dict.get` 返回 null。

## 8. 自动化测试

解释器：Python 3.12.7（Anaconda）。命令在仓库根目录执行。

```text
python -m pytest
59 passed, 1 skipped in 2.57s
退出码 0
```

跳过的是 `tests/test_workflows.py::test_optional_external_workflow_bytes`。它原来就在 `INFERENCE_REFERENCE_WORKFLOW_DIR` 未设置时跳过，与本次改动无关。

```text
python -m compileall -q inference app.py
退出码 0

git diff --check
退出码 0
```

沙箱里第一次全量测试有 1 个失败：`tests/test_stop_script.py::test_stop_signals_only_this_checkout`。`scripts/stop.sh` 需要 `ps` 和 `lsof` 确认进程属于本仓库，沙箱里这个确认失败。该测试不检查音乐时长。退出沙箱后重跑全量测试，59 passed、1 skipped。上面的通过结果是这次重跑。

项目 CI 不跑 ruff 或 mypy，仓库里也没有对应配置。本地额外看过：

- `ruff check` 针对改动过的 Python 文件退出码 1。报告里大量是原有写法，例如 repository 里嵌套的 `with`。新增的时长读取捕获 `Exception`，这是为了让探测失败不能把成功任务改成失败；同文件里原来也有这种捕获。
- `mypy --ignore-missing-imports` 顺着依赖报了 50 个既有错误。`inference/assets/mp3_duration.py`、`inference/api/music.py`、`inference/jobs/worker.py` 没有新增错误。

本次没有执行 180、240、300 秒的真实 GPU 生成。

## 9. 图片和视频

未改图片 Provider、视频 Provider、图片工作流、视频工作流和签名实现。`git diff` 不包含这些文件。

`test_image_and_video_responses_do_not_gain_music_duration_fields` 创建并跑完一张图片和一条视频：响应和 `params_json` 都没有 `duration_mode`、`target_duration_seconds`、`actual_duration_seconds`。全量测试包含 `tests/test_images.py` 和 `tests/test_video.py`，结果见第 8 节。

## 10. 尚未完成的真实 GPU 验收

以下还没做，不能把本次 PASS 写成歌曲质量通过：

- 在 Andy 的 Music3 上分别生成目标 180、240、300 秒
- 记录 task id、目标时长、接口返回的 `actual_duration_seconds`、墙钟耗时
- 用独立工具核对编码、采样率、声道和文件大小
- 记录是否提前自然结束
- 人工试听连贯性和结尾
- 确认 14400 秒上限在那台 RTX 2080 Ti 上是否够用
- 部署到 104 或 Andy

API `succeeded` 只表示文件已保存。试听不通过时，任务仍可以是成功。
