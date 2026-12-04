# 104 部署说明

本文描述部署机上的 API 进程，不是 ComfyUI，也不是开发机进程。本仓库的脚本不停止、不替换 ComfyUI 或 8088 上的现有服务。

正式端口是 **8090**。旧 API 8089 已下线，不要恢复。`load_settings()`、`scripts/install.sh` 和 `scripts/start.sh` 仍然拒绝 `INFERENCE_PORT=8089`。

| 角色 | 当前部署 |
|---|---|
| 本 API | `0.0.0.0:8090`，再用 `INFERENCE_ALLOWED_CIDRS` 限制来源 |
| 旧 API 8089 | 已下线 |
| 图片 ComfyUI | 部署机本机 `127.0.0.1:8190` |
| 视频 ComfyUI | 部署机本机 `127.0.0.1:8189` |
| Music3 ComfyUI | `MUSIC_COMFYUI_BASE_URL`，2026-12-01 验收时指向 Music3 主机的 8191 |

已有部署使用 Conda 环境 `multimodal-inference-api`、Python 3.11.18，项目目录是 `~/ai-services/multimodal-inference-api`。`scripts/install.sh` 和 `scripts/start.sh` 默认使用检出目录里的 `.venv`，适合首次安装。systemd 模板也指向 `.venv`。这次不改启动脚本，也不把已有 Conda 部署改成 `.venv`。

2026-12-01 的图片 1024、视频文生和 Music3 15 秒技术验收结论为 PASS，见 [104 Music3 验收](../reports/104-music3-acceptance-2026-12-01.md)。图片 2048、I2V 和 FLF 的记录仍是 2026-11-13 的历史验收，本轮没有重跑。

五种真实生成已在 2026-11-13 通过，见 [104 远程真实验收](../reports/104-remote-acceptance-2026-11-13.md)。同日的重启与历史文件恢复见 [104 运维验收](../reports/104-operations-acceptance-2026-11-13.md)。检查步骤仍保留在 [104 重启验收方案](../reports/104-restart-acceptance-plan.md)。下面的安装步骤是操作手册。文档更新没有重新执行安装，也没有 SSH。

## 首次安装

1. 把本仓库放到 104 的独立目录，不要放进 Studio 或 ComfyUI 目录。
2. 运行 `bash scripts/install.sh`。不要设置 `INFERENCE_PORT=8089`。
3. 编辑新目录的 `.env`，至少设置：

```dotenv
INFERENCE_API_KEY=<新密钥，不要复用到日志>
INFERENCE_ALLOWED_CIDRS=127.0.0.1/32,::1/128,<approved-cidr>
INFERENCE_PUBLIC_BASE_URL=http://<inference-host>:8090
INFERENCE_HOST=0.0.0.0
INFERENCE_PORT=8090
VIDEO_ALLOW_RESOLUTION_FALLBACK=1
IMAGE_COMFYUI_BASE_URL=http://127.0.0.1:8190
VIDEO_COMFYUI_BASE_URL=http://127.0.0.1:8189
MUSIC_COMFYUI_BASE_URL=http://127.0.0.1:8191
IMAGE_WORKERS=1
VIDEO_WORKERS=1
MUSIC_WORKERS=1
MUSIC_POLL_INTERVAL_SECONDS=5
MUSIC_TASK_TIMEOUT_SECONDS=14400
MUSIC_REQUEST_TIMEOUT_SECONDS=120
```

首次安装的 Music3 地址写成 loopback。已有部署把 `MUSIC_COMFYUI_BASE_URL` 指到实际的 Music3 ComfyUI，不要把该地址写进 Git。

`H3_MINIMAX_API_KEY` 可以不设置。如果两个密钥变量都有值，运行中的只有 `INFERENCE_API_KEY`。

4. `chmod 600 .env` 后执行 `bash scripts/start.sh`。
5. 用 `bash scripts/status.sh` 和 `journalctl` 或 `data/logs/inference.log` 查看日志。
6. 先调用 `/healthz`、`/v1/health`、`/v2/health`。确认 `studio_dependency` 为 `false`。
7. 在维护窗口核对图片像素和视频实际分辨率。2026-11-13 的五种生成记录见 [104 远程真实验收](../reports/104-remote-acceptance-2026-11-13.md)。2026-12-01 重跑的是 1024、T2V 和 Music3 15 秒。
8. 不要恢复 8089。本仓库脚本也不停止 8088 和 ComfyUI。

## 密钥、CIDR、启动和日志

`scripts/install.sh` 只在 `.env` 不存在时生成密钥，并且不把密钥打印出来。已有 `.env` 保持不变。密钥文件保持 `chmod 600`。更换密钥时编辑本目录的 `.env`，然后只重启本 API。不要把新密钥写进 Git 或日志。

内网访问使用：

```dotenv
INFERENCE_HOST=0.0.0.0
INFERENCE_PORT=8090
INFERENCE_ALLOWED_CIDRS=127.0.0.1/32,::1/128,<approved-cidr>
```

空的 CIDR 会拒绝所有来源。不要用旧变量 `H3_ALLOWED_CIDRS`。

启动、状态、日志和停止都在这个检出目录里：

```bash
bash scripts/start.sh
bash scripts/status.sh
tail -n 80 data/logs/inference.log
bash scripts/stop.sh
```

`scripts/start.sh` 只适用于 `.venv` 首次安装。104 上已有的 Conda 部署按下面的方式启动。启动前先确认没有旧 API 进程，并且 8090 没有被别的进程占用。不要停止 8088 和三个 ComfyUI。

```bash
conda activate multimodal-inference-api
cd ~/ai-services/multimodal-inference-api
mkdir -p data/logs
nohup "$CONDA_PREFIX/bin/python" -m inference.runtime \
  >> data/logs/inference.log 2>&1 &
echo $! > data/inference.pid
```

重启就是先停掉本 API，再按同一种解释器启动。`.venv` 安装使用 `scripts/stop.sh` 后 `scripts/start.sh`。Conda 安装只向本目录 pid 文件里的本服务发送 `SIGTERM`，不发送 `SIGKILL`，也不清理 8088、8189、8190 或 8191。

## Music3

Music3 已经接入，并由 `MUSIC_COMFYUI_BASE_URL` 指向独立的 ComfyUI。2026-12-01 验收了 `max_duration=15` 的真实 MP3。仓库里的音乐任务超时默认值现为 14400 秒；104 还没有按这次变更重新部署。15 秒样本的轮询观察约 360 秒。不要把 14400 秒写成完整歌曲一定能在时限内完成的保证，也不要把目标时长写成实际成片时长。

已有部署的 Music3 地址留在该目录的 `.env`，不要提交。不要为了 Music3 停止 ComfyUI。

## 备份和恢复

停止本 API 后复制本目录数据，再启动：

```bash
bash scripts/stop.sh
STAMP="$(date +%Y%m%d%H%M%S)"
mkdir -p "data/backups/$STAMP"
cp -a data/inference.db "data/backups/$STAMP/inference.db"
cp -a data/outputs data/inputs data/recovery "data/backups/$STAMP/"
bash scripts/start.sh
```

如果必须在运行中复制数据库，并且系统里有 `sqlite3`，可以用 `sqlite3 data/inference.db ".backup 'data/backups/$STAMP/inference.db'"`。输出目录仍应在没有任务写入时复制。

恢复只把同一次备份拷回这个 `data/`。先停止本 API，覆盖 `inference.db`、`outputs`、`inputs` 和 `recovery`，再启动。不要把这份数据恢复到旧的 8089 服务或其他目录。

有正在执行的 `queued`、`submitting` 或 `running` 任务时，不要为了备份或升级停止进程，除非这次停止已经单独批准。

## 升级和回退

在同一个检出目录：

1. 确认没有未完成任务。
2. 按上一节备份。
3. `bash scripts/stop.sh`。
4. 检出要发布或要退回的提交。`v1.1.0` 包含 Music3。`v1.0.0` 不包含 Music3。104 上已验收运行的代码是 `14f8637`，正式标签还需要单独同步后才会在服务器上运行。
5. `.venv` 首次安装执行 `bash scripts/install.sh`。它不覆盖 `.env`，不安装模型，不重启 ComfyUI。已有 Conda 部署只更新代码和依赖需要的包，不要改用 `.venv` 启动。
6. 确认 `INFERENCE_PORT` 仍是 8090，然后用原来的解释器启动。`.venv` 安装用 `bash scripts/start.sh`。
7. 检查 `/healthz`、带密钥的 `/v1/health` 和 `/v2/health`。

回退使用同一步骤，把第 4 步换成上一个已批准的提交，并在需要时恢复对应备份。不要用回退命令停止其他服务。

异常任务和 `needs_review` 见 [排障](../operations/troubleshooting.md)。

## systemd

模板是 `deploy/inference-api.user.service`。在 Linux 上可以：

```bash
INSTALL_SYSTEMD=1 bash scripts/install.sh
systemctl --user daemon-reload
```

安装脚本到这里为止，不会启动单元。确认端口是 8090 之后，才由操作者执行：

```bash
systemctl --user enable --now multimodal-inference-api.service
systemctl --user status multimodal-inference-api.service
journalctl --user -u multimodal-inference-api.service -n 80 --no-pager
```

不要对 `h3-minimax-v2.service`、ComfyUI 或 Studio 执行 `stop`、`restart` 或 `disable`。V1 不包含这次切换。

## 只停止本服务

```bash
bash scripts/stop.sh
```

或 `systemctl --user stop multimodal-inference-api.service`。这只停止使用该单元的本服务。8089 已下线。版本回退用上面的“升级和回退”，不是只停进程。Conda 部署如果没有启用这个单元，就按 pid 文件停止，不要改成 systemd。
