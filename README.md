# Multimodal Inference API

独立的多模态推理 API，提供 MiniMax H3 图片、MiniMax H3 视频和 MiniMax Music3 的异步任务接口，直接调用 ComfyUI，不依赖 Multimodal Creative Studio。

当前版本是 **v1.1.0**。它在已发布的 v1.0.0 图片和视频接口上增加 MiniMax Music3，请求字段保持兼容。

图片 1024、视频文生和 Music3 15 秒已在 2026-12-01 完成真实环境技术验收，结论 PASS。记录见 [104 Music3 验收](docs/reports/104-music3-acceptance-2026-12-01.md)。360 秒只是 Music3 参数上限，这次没有做真实生成。

API 端口是 8090，代码拒绝绑定 8089。本机开发绑定 `127.0.0.1`。部署地址、CIDR 和三个 ComfyUI 地址由该环境的配置决定。本仓库脚本不停止 ComfyUI。

## 本地运行

```bash
bash scripts/install.sh
bash scripts/start.sh
bash scripts/status.sh
bash scripts/stop.sh
```

上面的脚本给本机 `.venv` 使用。104 上已经在跑的服务使用 Conda 环境，不走这套 `.venv` 启动。区别见 [104 部署说明](docs/deployment/server-104.md) 和 [本地开发](docs/deployment/local-development.md)。

开发监听地址是 `127.0.0.1:8090`。本版本拒绝绑定 `8089`。旧的 8089 服务已经下线，不要恢复。本仓库脚本也不停止 ComfyUI。

配置见 `.env.example`。密钥优先级：

1. 进程环境中的非空 `INFERENCE_API_KEY`
2. 仅当前者为空时，使用 `H3_MINIMAX_API_KEY`

两个变量同时有值时，只使用 `INFERENCE_API_KEY`。

视频请求里的 `resolution=768P` 需要显式设置 `VIDEO_ALLOW_RESOLUTION_FALLBACK=1`。实际输出仍是已验证的 `608x352`，接口不会把它报成 768P。

## 测试

```bash
.venv/bin/python -m pytest
```

测试使用 Mock ComfyUI。它验证协议和任务状态，不代替 2026-12-01 的真实样本验收。

## 文档

- [实现盘点](docs/implementation-inventory.md)
- [API 契约](docs/spec/03-api-contract.md)
- [本地开发](docs/deployment/local-development.md)
- [104 部署说明](docs/deployment/server-104.md)
- [安全](docs/operations/security.md)
- [排障](docs/operations/troubleshooting.md)
- [Agent 接入](docs/integration/agent-integration.md)
- [104 远程真实验收](docs/reports/104-remote-acceptance-2026-11-13.md)
- [104 运维验收](docs/reports/104-operations-acceptance-2026-11-13.md)
- [V1 发布验收](docs/reports/v1-release-acceptance.md)
- [104 Music3 验收](docs/reports/104-music3-acceptance-2026-12-01.md)
- [v1.1.0 发布说明](docs/reports/v1.1.0-release-notes.md)

`v1.0.0` 已在 2026-11-13 发布，不包含 Music3。v1.1.0 是当前正式版本。104 上已验收的运行代码仍是 `14f8637`，本次发布提交还没有部署到服务器。
