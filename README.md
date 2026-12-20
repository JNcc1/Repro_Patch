# ReproPatch

[![CI](https://github.com/JNcc1/Repro_Patch/actions/workflows/ci.yml/badge.svg)](https://github.com/JNcc1/Repro_Patch/actions/workflows/ci.yml)

**从 GitHub Issue 到可审查的 Python 补丁。** 不仅生成代码，还检查缺陷能否复现、修复前后通过的原有用例集合是否一致。工作台展示每次尝试的日志、Diff 和诊断来源，不自动提交 PR。

```mermaid
flowchart LR
    UI[React + SSE] --> API[FastAPI / SQLite WAL]
    API --> Index[AST + FTS5]
    Index -->|A2A| Repro[复现 Agent]
    Repro -->|复现成立| Patch[生成补丁]
    Patch --> Verify[Docker 独立验证]
    Verify -->|失败一次| Diagnose[可选 LoRA 或主模型诊断]
    Diagnose --> Patch
    Verify -->|通过| Report[Diff + 验证报告]
```

### 如何复核

| 入口 | 需要什么 | 能验证什么 |
| --- | --- | --- |
| 工作台 → 运行示例任务 | 本地应用 | 查看交互与事件流，仅回放 |
| `python -m pytest -q test_sandbox_live.py` | 构建下方 Docker 镜像并设置 `REPRO_LIVE=1` | 真实 pytest 进程执行固定补丁、回归检测、跳过用例拦截，不调用模型 |
| 提交公开 Issue 和修复前 SHA | Docker + 模型 API | 实际复现、模型生成、两轮内验证，结果取决于仓库与模型 |

[CI 运行记录](https://github.com/JNcc1/Repro_Patch/actions) 中的沙箱测试使用仓库内的固定样例，不代表模型修复成功率。在线评测概览仅统计最近任务，不是公开基准成绩。

单用户、单 Worker。FastAPI 托管 React 静态构建，SQLite WAL 持久化任务与日志。仅绑定 127.0.0.1，不要公开转发或启用多个 Uvicorn Worker。

## 文档

- [功能与使用指南](docs/USAGE.md)：功能边界、模型 API 获取、启动、真实任务和故障排查。
- [在线 API 文档](http://127.0.0.1:8000/docs)：服务启动后查看 FastAPI 接口。

## Windows 启动

在项目目录用 PowerShell 运行 `./start.ps1`，浏览器打开 http://127.0.0.1:8000 。第一次需要 Python 3.11+、Node 22.12+ 和 npm，已构建时可直接 `python main.py`。手动安装：

```powershell
python -m pip install -r requirements.txt
npm.cmd --prefix web ci
npm.cmd --prefix web run build
python main.py
```

点击「运行示例任务」只回放内置数据，不联网、不运行测试、不计入评测。运行情况记录在 `data/repro.db`，本地导出在 `data/artifacts/<id>`。不要提交本地数据和密钥。修改前端后需重新构建。接口文档在 `/docs`。

## 真实任务

启动 Docker Desktop 的 Linux 引擎，首次构建或修改 Dockerfile、verify_suite.py 后执行：

```powershell
docker build -t repropatch-pytest:1 .
$env:LLM_BASE_URL='https://api.openai.com/v1'
$env:LLM_MODEL='替换为支持 Chat Completions 的模型名'
$env:LLM_API_KEY=[System.Net.NetworkCredential]::new('', (Read-Host 'API Key' -AsSecureString)).Password
python main.py
```

仅使用有权发送给模型提供方的公开仓库。Issue、候选源码、复现测试、补丁片段和日志会发给配置的服务，正则脱敏不能保证移除所有敏感内容。模型可能收费。默认最多两轮修复，一轮诊断；40000 token 为响应后检查的软上限，服务不提供 usage 时估算。不得将补丁直接用于生产。只接受 `https://github.com/owner/repo/issues/数字`，提交可留空或填写 7–40 位十六进制 SHA。建议使用修复前的完整 SHA。

支持 Python 3.12、pytest、标准库，源码位于根目录或 src；不自动安装仓库依赖。仓库展开后最多 8 MiB、单文件 1 MiB，禁止符号链接。通过 AST + FTS5 排序，最多选取 16 KB 文件内容。只允许修改已有 Python 源文件，最多 5 文件、增删 300 行。每次测试启动全新容器，断网、无宿主目录挂载、非 root、512 MiB、1 CPU、90 秒。测试套件需能在临时目录运行。Docker 失败不回退宿主机。容器隔离和用例指纹不等于对恶意仓库的安全保证，仅用于可信来源的小型项目。

流程：基线全测 → A2A 委派复现 → 模型检查错误匹配 → 生成改动 → 复现通过并比对原有通过用例集合 → 失败时诊断重试。没有复现证据时返回 NEEDS_INFO，补充 Issue 后重试。取消不会强杀在途调用。

## 可选集成

- `REPRO_PORT`：端口，默认 8000。`REPRO_DATA`：本地数据路径。
- `A2A_TOKEN`：开启本地入站 Bearer 鉴权，不设置则拒绝外部 A2A 任务。`/.well-known/agent-card.json` 用于发现。`/a2a/issue2patch` 实现 A2A 0.3 风格的 JSON-RPC 子集：message/send、message/stream、tasks/get、tasks/cancel。消息首个 DataPart 的 data 与 POST /api/jobs 相同。`/a2a/repro` 是内部同步端点，使用随机进程令牌。未做完整标准一致性认证。
- 诊断端点：`DIAG_BASE_URL`、`DIAG_MODEL`、可选 `DIAG_API_KEY`，需另行部署兼容 Chat Completions 的已微调模型。未配置或输出无效时回退主模型。不附带权重或评测结论。
- 服务器测试：`python -m pytest -q --ignore=web`。外部模型、Docker 和 GitHub 链路由测试替身验证。

## 独立 GPU 环境（可选）

在 Linux CUDA 环境准备本地 Qwen2.5-0.5B-Instruct 权重及真实 `cases.jsonl`。每行包含字符串 `repo, issue, log` 与路径数组 `candidates, changed_files, gold_files`。至少两个仓库，按仓库划分，训练目标路径必须来自候选集。异常标签来自日志弱监督，可另给 `failure_type` 和引用日志原文的 `evidence` 数组。

```bash
python -m pip install -r training/requirements.txt
python training/data.py cases.jsonl splits
python training/train.py /local/Qwen2.5-0.5B-Instruct splits/train.jsonl adapter
python training/evaluate.py /local/Qwen2.5-0.5B-Instruct splits/test.jsonl adapter
```
