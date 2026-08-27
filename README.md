# OTA Test Agent Platform

[![CI](https://github.com/Sora-dw/ota/actions/workflows/ci.yml/badge.svg)](https://github.com/Sora-dw/ota/actions/workflows/ci.yml)

面向通信设备 OTA 测试的安全、可审计 AI Agent。系统把自然语言测试目标转换为命令目录内的结构化计划，经过策略校验和人工审批后在 Mock Lab 执行，并依据真实执行结果生成结论或一次受控恢复计划。

这不是“让模型直接运行 Shell”的 Demo。确定性执行引擎负责权限、参数、设备和终止条件；AI 只参与适合语言模型的意图理解与规划环节。

## 核心能力

- `plan → validate → approve → execute → observe → summarize` 状态机
- SHA-256 `plan_digest` 防止用旧审批执行新计划
- 计划只能引用版本化命令目录，禁止 Agent/raw API 任意命令
- 每个计划版本独立审批；失败最多重规划一次并重新审批
- SQLite 持久化 Agent run、计划版本、审批与真实 trace
- `expected_response` 执行断言与失败证据留存
- FastAPI API、Streamlit 审批控制台和 WebSocket 执行日志
- 离线 Agent eval：计划 grounding、预期工具召回与场景通过率
- Mock Lab 安全模式；v1 不提供 SSH/VISA 执行和运行时命令导入

## 架构

```mermaid
flowchart LR
    U["用户测试目标"] --> P["Catalog-grounded Planner"]
    P --> V["Policy & Schema Validator"]
    V --> H["Human Approval + Plan Digest"]
    H --> E["Deterministic Execution Engine"]
    E --> M["Mock Device Adapters"]
    E --> O["Observation & Assertions"]
    O -->|成功| S["Evidence-backed Summary"]
    O -->|失败且未重规划| R["Bounded Recovery Plan"]
    R --> V
    P --> DB[("SQLite Agent Runs")]
    H --> DB
    E --> DB
    O --> DB
```

详细设计和安全边界见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) 与 [SECURITY.md](SECURITY.md)。

## 快速开始

要求 Python 3.11+。

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
python main.py
```

另开终端启动控制台：

```bash
streamlit run streamlit_app.py
```

- 控制台：<http://127.0.0.1:8501>
- API 文档：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/api/health>

也可以使用 Docker：

```bash
docker compose up --build
```

## 三分钟面试 Demo

1. 进入“AI → Agent”，选择 `aau-mock-1`。
2. 输入“测试 AAU 在 3.5GHz 下的发射功率并采集日志”。
3. 展示 Agent 生成的目录化步骤、风险等级和不可变 `plan_digest`。
4. 以 `interviewer` 身份批准计划，然后执行。
5. 展示 `inspect_catalog → create_plan → validate_plan → approve_plan → execute_plan → observe_result` trace。
6. 修改 Mock/断言构造失败，展示最多一次的恢复计划以及必须重新审批的安全边界。

## Agent API

```text
POST /api/agent/runs
GET  /api/agent/runs/{run_id}
POST /api/agent/runs/{run_id}/approve
POST /api/agent/runs/{run_id}/execute
```

示例：

```bash
curl -X POST http://127.0.0.1:8000/api/agent/runs \
  -H "Content-Type: application/json" \
  -d '{"goal":"检查 OTA 状态","device_id":"aau-mock-1"}'
```

## 测试与评测

```bash
pytest
python -m scripts.run_evals
ruff check ota_platform tests scripts
mypy ota_platform
```

`evals/agent_cases.jsonl` 是可版本控制的 golden dataset。当前离线基线覆盖状态检查、载频设置、功率证据采集和日志采集。

## 安全默认值

- 只开放 Mock Lab；非 Mock 设备创建默认返回 `403`。
- 运行时导入命令在 v1 返回 `403`。
- API 设备响应永不包含密码。
- SSH 依赖缺失时显式失败，绝不静默降级为 Mock 成功。
- Agent 只能执行 `command_id + validated params`，不能提供 `command_text`。

真实 SSH/VISA 支持列在后续路线图中，必须先完成认证、凭据隔离、host-key 校验、结构化远端 RPC 和命令沙箱，不能通过环境变量绕过。

## 路线图

- v1：安全 Mock Lab Agent、审批、持久化、trace、eval（当前）
- v1.1：故障注入面板、报告导出、取消与全局超时
- v2：认证/RBAC、凭据服务、SSH host-key 校验、受控真实设备沙箱
- v3：PostgreSQL/任务队列、多 worker、OpenTelemetry 与在线 eval

## License

[MIT](LICENSE)
