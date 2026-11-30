# MiniMax Music3 Integration Kit

这是给 `Garden12138/multimodal-inference-api` 使用的 Cursor 开发准备包。

## 本次工作边界

本次只在本地升级 `multimodal-inference-api`，完成 Music3 Provider、API、Worker、音频素材处理、测试和文档。

**本次不做：**
- 不修改 `multimodal-creative-studio`
- 不推送 GitHub
- 不部署或推送到 104
- 不连接 Andy 的 ComfyUI 做真实生成
- 不修改 104 / Andy 的 `.env`
- 不停止或修改 8089、8189、8190、8191 上的服务
- 不迁移、下载或重新配置模型

后续的代码验收、Git 推送、104 部署和真实 GPU 验收另开阶段进行。

## 文件说明

```text
music3-integration-kit/
├── README.md
├── spec/
│   └── MUSIC3-INTEGRATION-SPEC.md
├── reference/
│   ├── minimax_music3_t2m_api.json
│   ├── WORKFLOW-BASELINE.md
│   └── WORKFLOW-SHA256.txt
└── prompts/
    └── CURSOR-IMPLEMENT-MUSIC3.md
```

`reference/minimax_music3_t2m_api.json` 是之前实际上传并验证的 ComfyUI API Format 工作流原文件，按原始字节放入本包，没有重建或改写。

## 使用方法

1. 下载并解压本 ZIP。
2. 将解压后得到的 `music3-integration-kit/` 文件夹放到 `multimodal-inference-api` 仓库根目录。
3. 用 Cursor 打开 `multimodal-inference-api` 仓库。
4. 在 Cursor Agent 对话中引用并执行：

   `@music3-integration-kit/prompts/CURSOR-IMPLEMENT-MUSIC3.md`

5. 让 Cursor 先检查仓库当前状态，再按 SPEC 完成本地开发。

## 工作流完整性检查

在仓库根目录执行：

```bash
shasum -a 256 music3-integration-kit/reference/minimax_music3_t2m_api.json
```

预期 SHA-256：

```text
898a1375bd11481ecb5f8a587946a43819646ccb11a9aa1a5f4ba64159b55980
```

Cursor 将该文件按字节复制到仓库目标路径 `workflows/music/t2m_api.json`，复制后再次校验 SHA-256。

## 重要说明

- 当前工作流中 `max_duration` 的已验证示例值是 `60`。这不等于已经确认所有支持时长枚举；SPEC 要求 Cursor 不得自行编造 `15/30/60` 等白名单。
- 工作流没有记录在先前资料中的 SHA 值；本包对实际上传的原文件重新计算，得到上面的 SHA-256。
- ComfyUI 的真实网络连通性已由用户在 104 上通过 `/system_stats` 和 `/queue` 验证；这不代表本次 Cursor 本地开发已经完成真实 GPU 验收。
- 生成耗时会随输入和机器状态变化。历史日志出现过 `365.68 seconds` 和 `00:24:45`，只作为运行耗时波动的参考，不作为 SLA。
