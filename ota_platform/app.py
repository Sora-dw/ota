from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .agent import AgentWorkflow
from .ai import AIService
from .catalog import load_command_catalog
from .events import EventBus
from .execution import ExecutionEngine, MockDeviceAdapter, build_adapter
from .models import (
    AddStepRequest,
    AgentApprovalRequest,
    AgentCreateRequest,
    AgentExecuteRequest,
    AgentRunRequest,
    DeviceCreate,
    DiagnoseRequest,
    DiagnoseResponse,
    FlowCreate,
    GenerateFlowRequest,
    GenerateFlowResponse,
    ImportMarkdownRequest,
    ImportYamlRequest,
    NLToCommandRequest,
    RecommendRequest,
    ReorderStepsRequest,
    SummaryResponse,
    model_to_dict,
)
from .persistence import SQLiteAgentRepository
from .store import PlatformStore


def create_app(agent_database: str | None = None) -> FastAPI:
    catalog = load_command_catalog()
    store = PlatformStore(catalog)
    bus = EventBus()
    engine = ExecutionEngine(store, bus)
    ai = AIService(list(store.commands.values()))
    database_path = str(agent_database or os.getenv("OTA_AGENT_DB") or "data/ota_agent.db")
    agent_repository = SQLiteAgentRepository(database_path)
    agent = AgentWorkflow(store, engine, ai, agent_repository)
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        agent_repository.close()

    app = FastAPI(title="OTA Test Platform", version="1.0.0", lifespan=lifespan)
    allowed_origins = [
        origin.strip()
        for origin in os.getenv(
            "OTA_ALLOWED_ORIGINS",
            "http://127.0.0.1:8501,http://localhost:8501",
        ).split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.store = store
    app.state.bus = bus
    app.state.engine = engine
    app.state.ai = ai
    app.state.agent = agent
    app.state.agent_repository = agent_repository

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "service": "ota-platform"}

    @app.get("/api/overview", response_model=SummaryResponse)
    def overview() -> SummaryResponse:
        return store.summary(bus.history())

    @app.get("/api/commands")
    def list_commands(q: str | None = None, device_type: str | None = None) -> list[dict[str, Any]]:
        if q or device_type:
            return store.search_commands(q, device_type)
        return store.list_commands()

    @app.post("/api/commands/import/markdown")
    def import_markdown(request: ImportMarkdownRequest) -> dict[str, Any]:
        raise HTTPException(
            status_code=403,
            detail="Runtime catalog import is not available in Mock Lab v1",
        )

    @app.post("/api/commands/import/yaml")
    def import_yaml(request: ImportYamlRequest) -> dict[str, Any]:
        raise HTTPException(
            status_code=403,
            detail="Runtime catalog import is not available in Mock Lab v1",
        )

    @app.get("/api/devices")
    def list_devices() -> list[dict[str, Any]]:
        return store.list_device_payloads()

    @app.post("/api/devices")
    def create_device(request: DeviceCreate) -> dict[str, Any]:
        if request.connection_type.value != "mock":
            raise HTTPException(
                status_code=403,
                detail="Mock Lab v1 does not permit SSH or VISA devices",
            )
        device = store.create_device(request)
        return store.device_payload(device)

    @app.post("/api/agent/runs", status_code=201)
    def create_agent_run(request: AgentCreateRequest) -> dict[str, Any]:
        try:
            run = agent.create_run(request.goal, request.device_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return model_to_dict(run)

    @app.get("/api/agent/runs")
    def list_agent_runs() -> list[dict[str, Any]]:
        return [model_to_dict(run) for run in agent.list_runs()]

    @app.get("/api/agent/runs/{run_id}")
    def get_agent_run(run_id: str) -> dict[str, Any]:
        try:
            return model_to_dict(agent.get_run(run_id))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/agent/runs/{run_id}/approve")
    def approve_agent_run(run_id: str, request: AgentApprovalRequest) -> dict[str, Any]:
        try:
            return model_to_dict(
                agent.approve(
                    run_id,
                    request.plan_digest,
                    approved_by=request.approved_by,
                )
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/agent/runs/{run_id}/execute")
    async def execute_agent_run(run_id: str, request: AgentExecuteRequest) -> dict[str, Any]:
        try:
            return model_to_dict(await agent.execute(run_id, request.plan_digest))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/agent/runs/{run_id}/reject")
    def reject_agent_run(run_id: str, request: AgentApprovalRequest) -> dict[str, Any]:
        try:
            return model_to_dict(
                agent.reject(
                    run_id,
                    request.plan_digest,
                    rejected_by=request.approved_by,
                )
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/devices/{device_id}/connect")
    async def connect_device(device_id: str) -> dict[str, Any]:
        try:
            device = store.get_device(device_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        if device.connection_type.value != "mock":
            raise HTTPException(status_code=403, detail="Mock Lab mode is enabled")
        adapter = build_adapter(device)
        try:
            await adapter.connect()
        except Exception as exc:
            store.update_device_status(device_id, "disconnected", str(exc))
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        store.update_device_status(device_id, "connected")
        bus.publish({"type": "device_connected", "device_id": device_id, "name": device.name})
        return {"device_id": device_id, "status": "connected"}

    @app.post("/api/devices/{device_id}/disconnect")
    async def disconnect_device(device_id: str) -> dict[str, Any]:
        try:
            device = store.get_device(device_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        store.update_device_status(device_id, "disconnected")
        bus.publish({"type": "device_disconnected", "device_id": device_id, "name": device.name})
        return {"device_id": device_id, "status": "disconnected"}

    @app.get("/api/flows")
    def list_flows() -> list[dict[str, Any]]:
        return [model_to_dict(flow) for flow in store.list_flows()]

    @app.post("/api/flows")
    def create_flow(request: FlowCreate) -> dict[str, Any]:
        flow = store.create_flow(request)
        return model_to_dict(flow)

    @app.get("/api/flows/{flow_id}")
    def get_flow(flow_id: str) -> dict[str, Any]:
        try:
            flow = store.get_flow(flow_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return model_to_dict(flow)

    @app.post("/api/flows/{flow_id}/steps")
    def add_flow_step(flow_id: str, request: AddStepRequest) -> dict[str, Any]:
        try:
            step = store.add_step(flow_id, request)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return model_to_dict(step)

    @app.post("/api/flows/{flow_id}/reorder")
    def reorder_flow_steps(flow_id: str, request: ReorderStepsRequest) -> dict[str, Any]:
        try:
            flow = store.reorder_steps(flow_id, request.step_ids)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return model_to_dict(flow)

    @app.post("/api/flows/{flow_id}/execute")
    async def execute_flow(flow_id: str) -> dict[str, Any]:
        try:
            flow = store.get_flow(flow_id)
            for step in flow.steps:
                if store.get_device(step.device_id).connection_type.value != "mock":
                    raise HTTPException(status_code=403, detail="Mock Lab mode is enabled")
            result = await engine.execute_flow(flow_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return result

    @app.get("/api/executions")
    def list_executions() -> list[dict[str, Any]]:
        return store.execution_history()

    @app.get("/api/executions/{execution_id}")
    def get_execution(execution_id: str) -> dict[str, Any]:
        if execution_id not in store.executions:
            raise HTTPException(status_code=404, detail="Execution not found")
        execution = store.executions[execution_id]
        return model_to_dict(execution)

    @app.get("/api/logs")
    def logs() -> list[dict[str, Any]]:
        return bus.history()

    @app.websocket("/ws/logs")
    async def ws_logs(ws: WebSocket) -> None:
        await ws.accept()
        queue = await bus.subscribe()
        try:
            await ws.send_json({"type": "connected", "channel": "logs"})
            while True:
                message = await queue.get()
                await ws.send_json(message)
        except WebSocketDisconnect:
            pass
        finally:
            bus.unsubscribe(queue)

    @app.get("/commands")
    def legacy_commands() -> list[dict[str, Any]]:
        return [
            {
                "id": command.id,
                "name": command.name,
                "command": command.command,
                "params": {
                    key: {"default": spec.default, "type": spec.type, "desc": spec.desc}
                    for key, spec in command.params.items()
                },
                "doc": command.doc,
            }
            for command in store.commands.values()
        ]

    @app.websocket("/ws/run")
    async def legacy_run(ws: WebSocket) -> None:
        await ws.accept()
        await ws.send_json({"type": "connected"})
        mock_device = next(iter(store.devices.values()))
        adapter = MockDeviceAdapter(mock_device)
        await adapter.connect()
        try:
            while True:
                raw = await ws.receive_text()
                payload = json.loads(raw)
                if payload.get("type") == "ping":
                    await ws.send_json({"type": "pong"})
                    continue
                commands = payload.get("commands", [])
                for item in commands:
                    command_id = item.get("id")
                    if command_id not in store.commands:
                        await ws.send_json({"type": "error", "msg": f"Unknown command {command_id}"})
                        continue
                    command = store.get_command(command_id)
                    command_text = command.render(item.get("params", {}))
                    await ws.send_json({"type": "command_start", "id": command_id, "command": command_text})
                    result = await adapter.execute(command_text, timeout=10)
                    if result.stdout:
                        await ws.send_json({"type": "stdout", "id": command_id, "data": result.stdout})
                    if result.stderr:
                        await ws.send_json({"type": "stderr", "id": command_id, "data": result.stderr})
                    await ws.send_json({"type": "command_done", "id": command_id, "exit": result.exit_code, "success": result.exit_code == 0})
                await ws.send_json({"type": "batch_done"})
        except WebSocketDisconnect:
            pass
        finally:
            await adapter.disconnect()

    @app.post("/api/ai/diagnose", response_model=DiagnoseResponse)
    def diagnose(request: DiagnoseRequest) -> DiagnoseResponse:
        return ai.diagnose(request)

    @app.post("/api/ai/generate-flow", response_model=GenerateFlowResponse)
    def generate_flow(request: GenerateFlowRequest) -> GenerateFlowResponse:
        return ai.generate_flow(request, default_device_id=next(iter(store.devices), None))

    @app.post("/api/ai/nl-to-command")
    def nl_to_command(request: NLToCommandRequest):
        return ai.nl_to_command(request)

    @app.post("/api/ai/recommend")
    def recommend(request: RecommendRequest):
        return ai.recommend(request)

    @app.post("/api/ai/agent/run")
    def agent_run(request: AgentRunRequest):
        return ai.run_agent(request)

    return app


app = create_app()
