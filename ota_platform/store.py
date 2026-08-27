from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from .catalog import catalog_to_index
from .models import (
    AddStepRequest,
    CommandDefinition,
    CommandStep,
    ConnectionType,
    DeviceCreate,
    DeviceRecord,
    DeviceType,
    ExecutionRecord,
    ExecutionStatus,
    FlowCreate,
    StepResult,
    SummaryResponse,
    TestFlow,
    model_to_dict,
    utc_now,
)


class PlatformStore:
    def __init__(self, commands: list[CommandDefinition] | None = None) -> None:
        self.commands: dict[str, CommandDefinition] = catalog_to_index(commands or [])
        self.devices: dict[str, DeviceRecord] = {}
        self.flows: dict[str, TestFlow] = {}
        self.executions: dict[str, ExecutionRecord] = {}
        self.recent_events: list[dict[str, Any]] = []
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        if not self.commands:
            return

        samples = [
            DeviceRecord(
                id="rru-mock-1",
                name="RRU Mock 1",
                device_type=DeviceType.RRU,
                connection_type=ConnectionType.MOCK,
                host="127.0.0.1",
                timeout=10,
            ),
            DeviceRecord(
                id="aau-mock-1",
                name="AAU Mock 1",
                device_type=DeviceType.AAU,
                connection_type=ConnectionType.MOCK,
                host="127.0.0.1",
                timeout=10,
            ),
            DeviceRecord(
                id="scope-mock-1",
                name="Spectrum Analyzer Mock",
                device_type=DeviceType.SPECTRUM,
                connection_type=ConnectionType.MOCK,
                host="127.0.0.1",
                timeout=10,
            ),
        ]
        for device in samples:
            self.devices[device.id] = device

        if len(self.commands) >= 3:
            ordered = list(self.commands.values())
            status_command = self.commands.get("ota_status") or ordered[0]
            frequency_command = self.commands.get("ota_set_frequency") or ordered[min(1, len(ordered) - 1)]
            trace_command = self.commands.get("ota_collect_trace") or ordered[min(2, len(ordered) - 1)]
            flow = TestFlow(
                id="smoke-flow",
                name="OTA Smoke Flow",
                description="Default smoke test for the interview demo",
                steps=[
                    CommandStep(
                        id="step-status",
                        device_id="aau-mock-1",
                        command_id=status_command.id,
                        params={k: v.default for k, v in status_command.params.items()},
                        description="Check basic device status",
                    ),
                    CommandStep(
                        id="step-set-freq",
                        device_id="aau-mock-1",
                        command_id=frequency_command.id,
                        params={k: v.default for k, v in frequency_command.params.items()},
                        description="Tune the carrier frequency",
                    ),
                    CommandStep(
                        id="step-trace",
                        device_id="scope-mock-1",
                        command_id=trace_command.id,
                        params={k: v.default for k, v in trace_command.params.items()},
                        description="Capture a verification trace",
                    ),
                ],
            )
            self.flows[flow.id] = flow

    def record_event(self, event: dict[str, Any]) -> None:
        self.recent_events.append(event)
        self.recent_events = self.recent_events[-200:]

    def summary(self, recent_events: list[dict[str, Any]] | None = None) -> SummaryResponse:
        connected = sum(1 for device in self.devices.values() if device.status == "connected")
        return SummaryResponse(
            command_count=len(self.commands),
            device_count=len(self.devices),
            flow_count=len(self.flows),
            execution_count=len(self.executions),
            connected_devices=connected,
            recent_events=list(reversed((recent_events or self.recent_events)[-10:])),
        )

    def list_commands(self) -> list[dict[str, Any]]:
        return [model_to_dict(command) for command in self.commands.values()]

    def search_commands(self, query: str | None = None, device_type: str | None = None) -> list[dict[str, Any]]:
        from .catalog import search_catalog

        return search_catalog(list(self.commands.values()), query=query, device_type=device_type)

    def get_command(self, command_id: str) -> CommandDefinition:
        if command_id not in self.commands:
            raise KeyError(f"Unknown command: {command_id}")
        return self.commands[command_id]

    def upsert_command(self, command: CommandDefinition) -> CommandDefinition:
        self.commands[command.id] = command
        return command

    def delete_command(self, command_id: str) -> None:
        self.commands.pop(command_id, None)

    def create_device(self, payload: DeviceCreate) -> DeviceRecord:
        device_id = self._slugify(payload.name) or f"device-{uuid4().hex[:8]}"
        record = DeviceRecord(id=device_id, **model_to_dict(payload))
        self.devices[record.id] = record
        return record

    def update_device_status(self, device_id: str, status: str, error: str | None = None) -> DeviceRecord:
        device = self.devices[device_id]
        device.status = status
        device.last_error = error
        device.updated_at = utc_now()
        if status == "connected":
            device.connected_at = utc_now()
        return device

    def list_devices(self) -> list[DeviceRecord]:
        return sorted(self.devices.values(), key=lambda item: item.name)

    def list_device_payloads(self) -> list[dict[str, Any]]:
        return [self.device_payload(device) for device in self.list_devices()]

    @staticmethod
    def device_payload(device: DeviceRecord) -> dict[str, Any]:
        payload = model_to_dict(device)
        payload.pop("password", None)
        return payload

    def get_device(self, device_id: str) -> DeviceRecord:
        if device_id not in self.devices:
            raise KeyError(f"Unknown device: {device_id}")
        return self.devices[device_id]

    def create_flow(self, payload: FlowCreate) -> TestFlow:
        flow = TestFlow(
            id=self._slugify(payload.name) or f"flow-{uuid4().hex[:8]}",
            name=payload.name,
            description=payload.description,
            continue_on_error=payload.continue_on_error,
        )
        self.flows[flow.id] = flow
        return flow

    def list_flows(self) -> list[TestFlow]:
        return sorted(self.flows.values(), key=lambda item: item.updated_at, reverse=True)

    def get_flow(self, flow_id: str) -> TestFlow:
        if flow_id not in self.flows:
            raise KeyError(f"Unknown flow: {flow_id}")
        return self.flows[flow_id]

    def add_step(self, flow_id: str, payload: AddStepRequest) -> CommandStep:
        flow = self.get_flow(flow_id)
        step = CommandStep(
            id=f"step-{uuid4().hex[:8]}",
            device_id=payload.device_id,
            command_id=payload.command_id,
            command_text=payload.command_text,
            params=payload.params,
            timeout=payload.timeout,
            expected_response=payload.expected_response,
            description=payload.description,
            continue_on_error=payload.continue_on_error,
        )
        flow.steps.append(step)
        flow.updated_at = utc_now()
        return step

    def reorder_steps(self, flow_id: str, step_ids: list[str]) -> TestFlow:
        flow = self.get_flow(flow_id)
        lookup = {step.id: step for step in flow.steps}
        if len(step_ids) != len(set(step_ids)) or set(step_ids) != set(lookup):
            raise ValueError("step_ids must be an exact permutation of the current steps")
        flow.steps = [lookup[step_id] for step_id in step_ids]
        flow.updated_at = utc_now()
        return flow

    def create_execution(self, flow: TestFlow) -> ExecutionRecord:
        execution = ExecutionRecord(
            id=f"exec-{uuid4().hex[:8]}",
            flow_id=flow.id,
            flow_name=flow.name,
        )
        self.executions[execution.id] = execution
        return execution

    def finalize_execution(self, execution_id: str, status: ExecutionStatus, summary: str) -> ExecutionRecord:
        execution = self.executions[execution_id]
        execution.status = status
        execution.finished_at = utc_now()
        if execution.started_at and execution.finished_at:
            execution.duration_ms = int((execution.finished_at - execution.started_at).total_seconds() * 1000)
        execution.summary = summary
        return execution

    def append_step_result(self, execution_id: str, result: StepResult) -> StepResult:
        execution = self.executions[execution_id]
        execution.step_results.append(result)
        return result

    def execution_history(self) -> list[dict[str, Any]]:
        return [
            model_to_dict(execution)
            for execution in sorted(
                self.executions.values(),
                key=lambda item: item.started_at or datetime.min.replace(tzinfo=UTC),
                reverse=True,
            )
        ]

    @staticmethod
    def _slugify(value: str) -> str:
        import re

        slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
        return slug
