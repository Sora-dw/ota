from __future__ import annotations

import json
import os
import queue
import threading
from typing import Any

import requests
import streamlit as st
import websocket


DEFAULT_API = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")


def init_state() -> None:
    defaults = {
        "api_base": DEFAULT_API,
        "log_queue": queue.Queue(),
        "log_messages": [],
        "log_connected": False,
        "log_thread": None,
        "log_control": None,
        "ai_generated_flow": None,
        "agent_run": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def api_url(path: str) -> str:
    return f"{st.session_state.api_base.rstrip('/')}{path}"


def request_json(method: str, path: str, **kwargs: Any) -> Any:
    response = requests.request(method, api_url(path), timeout=30, **kwargs)
    response.raise_for_status()
    return response.json()


def rerun() -> None:
    if hasattr(st, "rerun"):
        st.rerun()
    else:
        st.experimental_rerun()


def ws_listener(url: str, out_queue: queue.Queue, control: dict[str, Any]) -> None:
    ws = websocket.WebSocket()
    control["ws"] = ws
    try:
        ws.connect(url)
        out_queue.put({"type": "system", "message": "log stream connected"})
        while control.get("running"):
            raw = ws.recv()
            if raw:
                out_queue.put(json.loads(raw))
    except Exception as exc:
        out_queue.put({"type": "system", "message": f"log stream closed: {exc}"})
    finally:
        control["running"] = False
        try:
            ws.close()
        except Exception:
            pass


def connect_logs() -> None:
    if st.session_state.log_connected:
        return
    control = {"running": True, "ws": None}
    ws_url = st.session_state.api_base.replace("http://", "ws://").replace("https://", "wss://").rstrip("/") + "/ws/logs"
    thread = threading.Thread(target=ws_listener, args=(ws_url, st.session_state.log_queue, control), daemon=True)
    thread.start()
    st.session_state.log_control = control
    st.session_state.log_thread = thread
    st.session_state.log_connected = True


def disconnect_logs() -> None:
    control = st.session_state.get("log_control")
    if control:
        control["running"] = False
        ws = control.get("ws")
        if ws:
            try:
                ws.close()
            except Exception:
                pass
    st.session_state.log_connected = False


def flush_logs() -> None:
    while not st.session_state.log_queue.empty():
        st.session_state.log_messages.append(st.session_state.log_queue.get())
    st.session_state.log_messages = st.session_state.log_messages[-300:]


def render_dashboard() -> None:
    st.subheader("平台总览")
    overview = request_json("GET", "/api/overview")
    cols = st.columns(5)
    cols[0].metric("命令", overview["command_count"])
    cols[1].metric("设备", overview["device_count"])
    cols[2].metric("在线设备", overview["connected_devices"])
    cols[3].metric("流程", overview["flow_count"])
    cols[4].metric("执行记录", overview["execution_count"])

    recent = overview.get("recent_events", [])
    st.subheader("最近事件")
    if recent:
        st.dataframe(recent, use_container_width=True)
    else:
        st.info("暂无事件")


def render_devices() -> None:
    st.subheader("设备管理")
    devices = request_json("GET", "/api/devices")
    if devices:
        st.dataframe(
            [
                {
                    "id": d["id"],
                    "name": d["name"],
                    "type": d["device_type"],
                    "connection": d["connection_type"],
                    "status": d["status"],
                    "host": d.get("host"),
                    "port": d.get("port"),
                }
                for d in devices
            ],
            use_container_width=True,
        )

    with st.form("create_device"):
        c1, c2, c3 = st.columns(3)
        name = c1.text_input("设备名称", value="AAU Mock 2")
        device_type = c2.selectbox("设备类型", ["AAU", "BBU", "RRU", "SPECTRUM", "GENERATOR", "NETWORK_ANALYZER", "MOCK"])
        connection_type = c3.selectbox("连接方式", ["mock", "ssh", "visa"])
        c4, c5, c6 = st.columns(3)
        host = c4.text_input("Host", value="127.0.0.1")
        port = c5.number_input("端口", min_value=1, max_value=65535, value=22)
        timeout = c6.number_input("超时秒数", min_value=1, max_value=300, value=30)
        c7, c8, c9 = st.columns(3)
        username = c7.text_input("用户名", value="demo")
        password = c8.text_input("密码", value="", type="password")
        visa_address = c9.text_input("VISA 地址", value="")
        submitted = st.form_submit_button("创建设备")
        if submitted:
            request_json(
                "POST",
                "/api/devices",
                json={
                    "name": name,
                    "device_type": device_type,
                    "connection_type": connection_type,
                    "host": host or None,
                    "port": int(port),
                    "username": username or None,
                    "password": password or None,
                    "visa_address": visa_address or None,
                    "timeout": int(timeout),
                },
            )
            rerun()

    st.subheader("连接控制")
    for device in devices:
        c1, c2, c3, c4 = st.columns([3, 2, 2, 2])
        c1.write(f"{device['name']} (`{device['id']}`)")
        c2.write(device["status"])
        if c3.button("连接", key=f"connect_{device['id']}"):
            request_json("POST", f"/api/devices/{device['id']}/connect")
            rerun()
        if c4.button("断开", key=f"disconnect_{device['id']}"):
            request_json("POST", f"/api/devices/{device['id']}/disconnect")
            rerun()


def render_commands() -> None:
    st.subheader("命令库")
    query = st.text_input("搜索命令", value="")
    path = "/api/commands" if not query else f"/api/commands?q={query}"
    commands = request_json("GET", path)
    normalized = [item.get("command", item) for item in commands]
    st.dataframe(
        [
            {
                "id": cmd["id"],
                "name": cmd["name"],
                "category": cmd.get("category"),
                "template": cmd["command"],
            }
            for cmd in normalized
        ],
        use_container_width=True,
    )

    for cmd in normalized:
        with st.expander(f"{cmd['name']} - {cmd['id']}"):
            st.code(cmd["command"], language="bash")
            st.json(cmd.get("params", {}))
            if cmd.get("doc"):
                st.markdown(cmd["doc"])

    with st.expander("导入 Markdown 命令"):
        markdown = st.text_area("Markdown", height=220)
        if st.button("导入命令") and markdown.strip():
            request_json("POST", "/api/commands/import/markdown", json={"markdown": markdown})
            rerun()


def render_flows() -> None:
    st.subheader("测试流程")
    flows = request_json("GET", "/api/flows")
    devices = request_json("GET", "/api/devices")
    commands = request_json("GET", "/api/commands")

    with st.form("create_flow"):
        c1, c2 = st.columns([2, 1])
        name = c1.text_input("流程名称", value="AI Agent 面试演示流程")
        continue_on_error = c2.checkbox("失败后继续", value=False)
        description = st.text_area("说明", value="")
        if st.form_submit_button("创建流程"):
            request_json("POST", "/api/flows", json={"name": name, "description": description, "continue_on_error": continue_on_error})
            rerun()

    if not flows:
        st.info("暂无流程")
        return

    flow_options = {f"{flow['name']} ({flow['id']})": flow for flow in flows}
    selected_label = st.selectbox("选择流程", list(flow_options.keys()))
    selected = flow_options[selected_label]

    if selected["steps"]:
        st.dataframe(
            [
                {
                    "order": idx + 1,
                    "step_id": step["id"],
                    "device": step["device_id"],
                    "command": step.get("command_id") or step.get("command_text"),
                    "params": json.dumps(step.get("params", {}), ensure_ascii=False),
                }
                for idx, step in enumerate(selected["steps"])
            ],
            use_container_width=True,
        )
    else:
        st.info("当前流程还没有步骤")

    command_map = {f"{cmd['name']} ({cmd['id']})": cmd for cmd in commands}
    device_map = {f"{dev['name']} ({dev['id']})": dev for dev in devices}

    with st.form("add_step"):
        c1, c2 = st.columns(2)
        device_label = c1.selectbox("目标设备", list(device_map.keys()))
        command_label = c2.selectbox("命令", list(command_map.keys()))
        selected_command = command_map[command_label]
        params: dict[str, Any] = {}
        for key, spec in selected_command.get("params", {}).items():
            default = spec.get("default")
            if spec.get("type") in ("int", "integer"):
                params[key] = st.number_input(key, value=int(default or 0), step=1, key=f"param_{selected['id']}_{key}")
            elif spec.get("type") in ("float", "number"):
                params[key] = st.number_input(key, value=float(default or 0.0), key=f"param_{selected['id']}_{key}")
            else:
                params[key] = st.text_input(key, value=str(default or ""), key=f"param_{selected['id']}_{key}")
        description = st.text_input("步骤说明", value=selected_command.get("name", ""))
        timeout = st.number_input("步骤超时", min_value=1, max_value=300, value=30)
        if st.form_submit_button("添加步骤"):
            request_json(
                "POST",
                f"/api/flows/{selected['id']}/steps",
                json={
                    "device_id": device_map[device_label]["id"],
                    "command_id": selected_command["id"],
                    "params": params,
                    "timeout": int(timeout),
                    "description": description,
                },
            )
            rerun()

    if st.button("执行当前流程", type="primary"):
        result = request_json("POST", f"/api/flows/{selected['id']}/execute")
        st.success(result["summary"])
        st.json(result)


def render_executions() -> None:
    st.subheader("执行历史")
    executions = request_json("GET", "/api/executions")
    if not executions:
        st.info("暂无执行记录")
        return
    st.dataframe(
        [
            {
                "id": item["id"],
                "flow": item["flow_name"],
                "status": item["status"],
                "summary": item["summary"],
                "duration_ms": item["duration_ms"],
            }
            for item in executions
        ],
        use_container_width=True,
    )
    selected = st.selectbox("查看执行详情", [item["id"] for item in executions])
    detail = next(item for item in executions if item["id"] == selected)
    st.json(detail)


def render_ai() -> None:
    st.subheader("AI Copilot")
    devices = request_json("GET", "/api/devices")
    device_options = [""] + [device["id"] for device in devices]

    task = st.radio("AI 任务", ["Agent", "自然语言转命令", "生成测试流程", "故障诊断", "命令推荐"], horizontal=True)

    if task == "Agent":
        st.caption("受控闭环：计划 → 校验 → 人工审批 → 执行 → 观察 → 总结")
        prompt = st.text_area("测试目标", value="测试 AAU 在 3.5GHz 下的发射功率并采集日志")
        mock_devices = [device["id"] for device in devices if device["connection_type"] == "mock"]
        device_id = st.selectbox("Mock Lab 设备", mock_devices, key="agent_device")
        if st.button("生成受控计划", type="primary"):
            st.session_state.agent_run = request_json(
                "POST",
                "/api/agent/runs",
                json={"goal": prompt, "device_id": device_id},
            )

        run = st.session_state.get("agent_run")
        if run:
            st.write(f"运行：`{run['id']}` · 状态：`{run['status']}`")
            plan = run.get("plan") or {}
            steps = plan.get("steps", [])
            if steps:
                st.dataframe(
                    [
                        {
                            "step": index,
                            "device": step["device_id"],
                            "command": step["command_id"],
                            "params": json.dumps(step.get("params", {}), ensure_ascii=False),
                            "risk": step.get("risk", "low"),
                            "expected": step.get("expected_response"),
                        }
                        for index, step in enumerate(steps, start=1)
                    ],
                    use_container_width=True,
                )
            st.code(plan.get("digest", ""), language=None)

            if run["status"] == "pending_approval":
                reviewer = st.text_input("审批人", value="interviewer")
                approve_col, reject_col = st.columns(2)
                if approve_col.button("批准当前计划"):
                    st.session_state.agent_run = request_json(
                        "POST",
                        f"/api/agent/runs/{run['id']}/approve",
                        json={"plan_digest": plan["digest"], "approved_by": reviewer},
                    )
                    rerun()
                if reject_col.button("拒绝当前计划"):
                    st.session_state.agent_run = request_json(
                        "POST",
                        f"/api/agent/runs/{run['id']}/reject",
                        json={"plan_digest": plan["digest"], "approved_by": reviewer},
                    )
                    rerun()
            elif run["status"] == "approved":
                if st.button("执行已批准计划", type="primary"):
                    st.session_state.agent_run = request_json(
                        "POST",
                        f"/api/agent/runs/{run['id']}/execute",
                        json={"plan_digest": plan["digest"]},
                    )
                    rerun()

            if run.get("final_answer"):
                st.info(run["final_answer"])
            trace = run.get("trace", [])
            if trace:
                st.subheader("Agent Trace")
                st.dataframe(trace, use_container_width=True)

    elif task == "自然语言转命令":
        query = st.text_input("自然语言", value="把载频调到 3.5GHz")
        if st.button("解析命令"):
            result = request_json("POST", "/api/ai/nl-to-command", json={"query": query})
            st.code(result["command_text"], language="bash")
            st.json(result)

    elif task == "生成测试流程":
        goal = st.text_area("测试目标", value="测试 AAU 在 3.5GHz 下的发射功率并采集日志")
        device_id = st.selectbox("设备", device_options, key="flow_device")
        if st.button("生成流程"):
            st.session_state.ai_generated_flow = request_json(
                "POST",
                "/api/ai/generate-flow",
                json={"goal": goal, "device_id": device_id or None},
            )
        generated = st.session_state.get("ai_generated_flow")
        if generated:
            st.json(generated)
            if st.button("保存为可执行流程"):
                created = request_json(
                    "POST",
                    "/api/flows",
                    json={"name": generated["flow_name"], "description": generated["rationale"], "continue_on_error": False},
                )
                for step in generated["steps"]:
                    request_json(
                        "POST",
                        f"/api/flows/{created['id']}/steps",
                        json={
                            "device_id": step["device_id"],
                            "command_id": step.get("command_id"),
                            "params": step.get("params", {}),
                            "description": step.get("description", ""),
                        },
                    )
                st.success(f"已创建流程 {created['id']}")
                rerun()

    elif task == "故障诊断":
        command = st.text_input("失败命令", value="set frequency 3500 MHz")
        error = st.text_area("错误信息", value="timeout while waiting for prompt")
        response = st.text_area("设备响应", value="")
        if st.button("诊断"):
            result = request_json("POST", "/api/ai/diagnose", json={"command": command, "error": error, "response": response})
            st.json(result)

    elif task == "命令推荐":
        device_id = st.selectbox("设备", device_options, key="recommend_device")
        state_text = st.text_area("当前状态 JSON", value='{"status": "connected"}')
        if st.button("推荐下一步"):
            result = request_json(
                "POST",
                "/api/ai/recommend",
                json={"device_id": device_id or "aau-mock-1", "current_state": json.loads(state_text), "history": []},
            )
            st.json(result)


def render_logs() -> None:
    st.subheader("实时日志")
    flush_logs()
    c1, c2, c3 = st.columns(3)
    if c1.button("连接日志流"):
        connect_logs()
        rerun()
    if c2.button("断开日志流"):
        disconnect_logs()
        rerun()
    if c3.button("加载历史日志"):
        st.session_state.log_messages = request_json("GET", "/api/logs")

    st.write("状态：", "connected" if st.session_state.log_connected else "disconnected")
    if st.session_state.log_messages:
        st.code("\n".join(json.dumps(item, ensure_ascii=False) for item in st.session_state.log_messages[-120:]))
    else:
        st.info("暂无日志")


def main() -> None:
    st.set_page_config(page_title="OTA Test Platform", layout="wide")
    init_state()
    st.title("OTA 测试平台")
    st.sidebar.text_input("Backend URL", key="api_base")

    try:
        tabs = st.tabs(["总览", "设备", "命令", "流程", "执行", "AI", "日志"])
        with tabs[0]:
            render_dashboard()
        with tabs[1]:
            render_devices()
        with tabs[2]:
            render_commands()
        with tabs[3]:
            render_flows()
        with tabs[4]:
            render_executions()
        with tabs[5]:
            render_ai()
        with tabs[6]:
            render_logs()
    except requests.RequestException as exc:
        st.error(f"无法连接后端：{exc}")
        st.code("python main.py")
    except json.JSONDecodeError as exc:
        st.error(f"JSON 格式错误：{exc}")


if __name__ == "__main__":
    main()
