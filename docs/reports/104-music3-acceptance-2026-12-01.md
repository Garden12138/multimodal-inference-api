# 104 Music3 技术验收

日期：2026-12-01。结论：**PASS**。

本报告记录用户在真实服务器上执行后提供的证据。撰写文档的本地会话没有 SSH 到服务器，也没有再次调用 GPU 生成。本地 Mock 测试结果写在文末，不计入这次 PASS。

## 部署环境

用户确认的运行环境：

| 项 | 值 |
|---|---|
| 服务器 | `192.168.10.104` |
| 项目目录 | `~/ai-services/multimodal-inference-api` |
| Conda 环境 | `multimodal-inference-api` |
| Python | 3.11.18 |
| API | 8090 |
| 图片 ComfyUI | `http://127.0.0.1:8190` |
| 视频 ComfyUI | `http://127.0.0.1:8189` |
| Music3 ComfyUI | `http://192.168.10.35:8191` |
| 数据库 | `data/inference.db` |
| PID | `data/inference.pid` |
| 日志 | `data/logs/inference.log` |

104 可以直接访问 GitHub。旧 API 8089 已下线，不需要恢复。8088 和三个 ComfyUI 不属于这次修改。

已有部署不用 `.venv`。启动前要确认没有旧 API 进程，并且 8090 没有冲突。实际启动方式是激活 Conda 后，用 `"$CONDA_PREFIX/bin/python" -m inference.runtime` 把输出追加到 `data/logs/inference.log`，再把进程号写入 `data/inference.pid`。`scripts/install.sh` 和 `scripts/start.sh` 仍面向首次 `.venv` 安装，这次没有改它们。

## 已验收 Commit

`14f863761a38df3fd8a79902dea2791d0ef37712`

分支：`feature/api-v1-release`。

这个提交还没有合并到 `main`，也没有 `v1.1.0` 标签。`v1.0.0` 是 2026-11-13 已发布的图片和视频版本，不包含 Music3。

## 服务器上的自动化结果

以下由用户在服务器上执行：

- Python 3.11.18
- `pip check` 无损坏依赖
- pytest：50 passed、1 skipped、0 failed
- `compileall` 通过
- Git 工作区干净
- 三个 Provider 健康检查通过
- Music3 工作流 SHA-256：`898a1375bd11481ecb5f8a587946a43819646ccb11a9aa1a5f4ba64159b55980`

既有的 StarletteDeprecationWarning 不阻塞发布，这次不升级依赖。

## 真实生成

### 图片

| 项 | 值 |
|---|---|
| 模型 | MiniMax-H3-Image |
| Task ID | `ba3146ef897a499fbb6d06b93ddd4105` |
| 请求尺寸 | 1024x1024 |
| 实际尺寸 | 1024x1024 |
| 轮询观察完成耗时 | 40 秒 |
| 状态 | succeeded |
| 文件大小 | 1571779 Bytes |
| SHA-256 | PASS |
| Pillow 完整性 | PASS |

### 视频

| 项 | 值 |
|---|---|
| 模型 | MiniMax-H3 |
| Task ID | `89d1d758a91848c3b2695f92281811fb` |
| 模式 | T2V |
| 请求分辨率 | 768P |
| 实际分辨率 | 608x352 |
| 请求时长 | 5 秒 |
| 容器时长 | 5.166688 秒 |
| 轮询观察完成耗时 | 270 秒 |
| 视频编码 | H.264 |
| 音频编码 | AAC |
| 文件大小 | 660230 Bytes |
| 状态 | succeeded |
| 签名下载 | PASS |
| FFprobe | PASS |

### Music3

| 项 | 值 |
|---|---|
| 模型 | MiniMax-Music3 |
| Task ID | `a1b100ef725d43b7ae64ffa7bd7f2b5b` |
| max_duration | 15.0 |
| seed | 20261201 |
| 实际时长 | 15.020408 秒 |
| 轮询观察完成耗时 | 360 秒 |
| 格式 | MP3 |
| MIME | audio/mpeg |
| 采样率 | 44100 Hz |
| 声道 | 2 |
| 文件大小 | 472394 Bytes |
| 状态 | succeeded |
| 签名下载 | PASS |
| 文件大小 | PASS |
| SHA-256 | PASS |
| FFprobe | PASS |

生成音频 SHA-256：

```text
02c3c58c55dd08464c9c469fc36d7d23714f535e3b1a016ba32064d097f0327f
```

Music3 跑在 RTX 2080 Ti 22GB 上。上面的耗时是这一轮样本的观察值，不是服务等级。360 秒参数上限没有真实生成。

## CIDR 下载

视频第一次用 API 返回的绝对地址下载，得到 HTTP 403，消息是 Network not permitted。对照结果：

- 用公网基址下载：403
- 改用同一实例的 loopback 地址，保留原来的 path、query 和 signature：200，`video/mp4`
- 原任务仍是 succeeded
- 文件下载成功
- 没有重新提交生成

签名不绑定 Host。现有 CIDR 不允许本机通过自己的局域网地址访问。这是预期的来源限制，不是 Music3 缺陷。不扩大白名单，不修改签名算法，不改视频下载协议。

## 备份和回滚

部署前已备份 SQLite、`.env`、`inputs`、`outputs` 和 `recovery`，数据库完整性检查通过。回滚时先停止本 API，再把同一次备份拷回该检出目录的 `data/`，然后只用原来的 Conda 解释器启动。不要恢复到 8089，也不要覆盖 ComfyUI 目录。

## 范围和限制

本轮真实回归只覆盖图片 1024、视频 T2V 和 Music3 15 秒。

2026-11-13 已经通过的图片 2048、I2V 和 FLF 仍保留历史结论，不能写成这次重新执行。

没有做人工观看或试听，不能把主观质量写成通过。

`max_duration` 允许到 360 秒，这一档没有真实样本。15 秒样本的轮询观察约 360 秒。按这个比例外推，最大时长可能超过当前 5400 秒任务超时。外推不是测量结果，也不能当成容量承诺。

## 结论

在上述范围内，`14f863761a38df3fd8a79902dea2791d0ef37712` 的图片、视频和 Music3 技术验收为 **PASS**。

## 本地文档会话

整理本报告时在开发机执行的 Mock 测试另计，不改变上面的服务器结论。
