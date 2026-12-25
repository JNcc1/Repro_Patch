# ReproPatch 功能与使用指南

## 1. 项目功能

ReproPatch 将 GitHub Issue 转换为可审查的 Python 修复候选：

1. **Issue 快照**：读取公开 Issue，并锁定指定 commit。
2. **代码检索**：使用 Python AST、SQLite FTS5、BM25 和导入关系，筛选与 Issue 相关的源码。
3. **问题复现**：Repro Agent 生成独立 pytest 复现用例，通过 A2A 风格任务调用完成执行。
4. **补丁生成**：主 Agent 只允许修改已有 Python 源文件，限制文件数和行数。
5. **隔离验证**：在断网、非 root、只读根文件系统的 Docker 容器中执行测试。
6. **失败诊断**：验证失败后可调用 LoRA 诊断端点；不可用时回退主模型。
7. **前端审查**：查看时间线、复现测试、Diff、测试日志、诊断来源、A2A 轨迹和报告。
8. **低资源运行**：FastAPI 单进程、SQLite、本地文件和单任务 Worker，不要求本地 GPU。

系统不会自动提交 PR、合并代码或修改生产环境。示例任务是模拟回放，不代表模型成功率。

## 2. 启动项目

### Windows

```powershell
cd C:\workflow\Repro_Patch
python -m pip install -r requirements.txt
npm.cmd --prefix web ci
npm.cmd --prefix web run build
python main.py
```

打开 `http://127.0.0.1:8000`，点击“运行示例任务”可以先体验界面。示例不会联网、不会调用模型、不会启动 Docker。

### Docker 沙箱

启动 Docker Desktop 的 Linux 引擎后，在项目根目录执行：

```powershell
docker build -t repropatch-pytest:1 .
```

没有该镜像时，真实任务会失败并提示检查镜像；项目不会回退到宿主机执行不可信代码。

## 3. 配置模型 API

在前端进入“运行设置”：

1. `Base URL` 填写 OpenAI 兼容服务地址，例如 `https://api.openai.com/v1`。
2. `模型名称` 填写服务商控制台列出的模型 ID。
3. `API Key` 粘贴服务商生成的密钥。
4. 先点击“测试连接”，成功后点击“保存配置”。
5. 新建任务时读取最新配置，无需重启服务。

配置保存到本机 `data/model-config.json`，该文件已被 `.gitignore` 排除。页面只显示 API Key 的末四位，不返回完整密钥。密钥仍可能用于向远端服务发送 Issue、源码片段和日志，请只提交你有权处理的仓库。

### 模型 API 获取指南

- **服务商控制台**：注册并登录服务商，创建一个 API Key；按服务商要求完成余额或权限设置。
- **Base URL**：复制服务商的 OpenAI-compatible API 地址，通常包含 `/v1`；不要自行拼接重复路径。
- **模型名称**：复制服务商控制台实际可用的模型 ID。只填模型名，不填完整 URL。
- **连接测试**：ReproPatch 发送一条最小 Chat Completions 请求，检查指定模型能否返回约定的 JSON；测试不会保存配置，但可能产生少量 token 费用。更换 Base URL 后必须重新输入对应的 API Key。
- **安全建议**：不要把 API Key 写入 README、前端源码、截图或 Git 提交；不要在公共电脑配置生产密钥；用完可以在服务商控制台撤销。
- **本地服务**：如果使用本机 Ollama、vLLM 或其他兼容服务，可填 `http://127.0.0.1:端口/v1`。远程 HTTP 地址会被拒绝，远程服务应使用 HTTPS。

## 4. 运行真实任务

1. 提交格式为 `https://github.com/owner/repo/issues/123` 的公开 Issue。
2. 建议填写 Issue 修复前的完整 commit SHA，避免 `HEAD` 变化导致复现不一致。
3. 等待流程：基线测试 → 索引 → A2A 复现 → 生成补丁 → F2P/P2P 验证。
4. 在任务详情中检查：复现测试是否对应 Issue、Diff 是否只修改源码、F2P 是否通过、P2P 是否保持通过。
5. 只有人工审查 Diff 和报告后，才考虑将补丁应用到自己的分支。

## 5. 任务状态

- `NEEDS_INFO`：Issue 信息不足或问题未复现，不应继续相信补丁。
- `FAILED`：模型、Docker、网络或验证流程失败，需要查看错误原因。
- `SUCCEEDED`：复现用例通过且回归用例集合未变化；仍需要人工审查。
- `CANCELLED`：用户取消任务。

## 6. 查看评测与失败分布

前端“评测概览”只统计最近已结束的真实任务（排除示例回放和已取消任务，每次重试分别计数）：

- 首次修复通过率：第一次生成补丁就通过验证的任务比例。
- 最终通过率：最终进入 `SUCCEEDED` 的任务比例。
- 修复漏斗：原有测试通过、问题复现、进入验证、复现转绿、回归通过各阶段的任务数。
- 失败归因：未通过任务停留在最后哪个阶段。
- 导出匿名统计：下载汇总 JSON，仅包含计数、耗时和 Token，不包含仓库地址、Issue、源码或日志。

## 7. 可选 LoRA 诊断

LoRA 仅负责输出失败类型、嫌疑文件和日志证据，不负责生成完整补丁。配置本地或远程 OpenAI-compatible 诊断端点后，验证失败会优先调用该端点；输出非法、超时或置信度不足时回退主模型。训练脚本位于 `training/`，需要独立 CUDA 环境，不建议在低性能电脑上训练。

## 8. 常见问题

- **API 未就绪**：检查 Base URL、模型名和 API Key，点击“测试连接”。
- **Docker 不可用**：启动 Docker Desktop Linux 引擎并重新构建 `repropatch-pytest:1`。
- **无法复现**：指定正确的修复前 SHA，并补充 Issue 中的版本、输入和预期行为。
- **测试过慢**：项目默认只支持小型 Python + pytest 仓库，单次沙箱超时为 90 秒。
- **修改前端没变化**：重新执行 `npm.cmd --prefix web run build`，再刷新页面。
