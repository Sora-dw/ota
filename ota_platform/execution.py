from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from abc import ABC, abstractmethod
from typing import Any

from .events import EventBus
from .models import (
    ConnectionType,
    DeviceRecord,
    ExecutionStatus,
    StepResult,
    StepStatus,
    model_to_dict,
    utc_now,
)
from .store import PlatformStore

logger = logging.getLogger(__name__)


class AdapterResult:
    def __init__(self, stdout: str = "", stderr: str = "", exit_code: int = 0) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.exit_code = exit_code


class DeviceAdapter(ABC):
    def __init__(self, device: DeviceRecord) -> None:
        self.device = device

    @abstractmethod
    async def connect(self) -> None:
        raise NotImplementedError

    @abstractmethod
    async def disconnect(self) -> None:
        raise NotImplementedError

    @abstractmethod
    async def execute(self, command: str, timeout: int | None = None) -> AdapterResult:
        raise NotImplementedError


class MockDeviceAdapter(DeviceAdapter):
    async def connect(self) -> None:
        await asyncio.sleep(0.02)

    async def disconnect(self) -> None:
        await asyncio.sleep(0.01)

    async def execute(self, command: str, timeout: int | None = None) -> AdapterResult:
        started = time.perf_counter()
        await asyncio.sleep(min(0.2, max(0.01, (timeout or 1) / 100.0)))
        elapsed = int((time.perf_counter() - started) * 1000)
        lower = command.lower().strip()

        if lower.startswith("echo "):
            return AdapterResult(stdout=command[5:].strip() + "\n", exit_code=0)
        if lower.startswith("sleep "):
            seconds = _extract_number(lower) or 1
            await asyncio.sleep(min(seconds, 1.5))
            return AdapterResult(stdout=f"slept for {seconds} seconds\n", exit_code=0)
        if "uname" in lower:
            return AdapterResult(stdout="Linux ota-demo 6.6.0 x86_64 GNU/Linux\n", exit_code=0)
        if "status" in lower:
            return AdapterResult(stdout=f"{self.device.name}: status OK\n", exit_code=0)
        if any(token in lower for token in ("set ", "tune", "sweep", "collect")):
            return AdapterResult(stdout=f"Executed on {self.device.id} in {elapsed} ms\n", exit_code=0)
        if any(token in lower for token in ("fail", "error", "invalid")):
            return AdapterResult(stderr=f"Simulated device error for `{command}`\n", exit_code=1)
        return AdapterResult(stdout=f"Mock response from {self.device.name}: {command}\n", exit_code=0)


class ShellDeviceAdapter(DeviceAdapter):
    def __init__(self, device: DeviceRecord) -> None:
        super().__init__(device)
        self._conn = None
        self._asyncssh = None

    async def connect(self) -> None:
        raise RuntimeError(
            "SSH adapter is disabled in Mock Lab v1; asyncssh is not loaded"
        )

    async def disconnect(self) -> None:
        if self._conn is not None:
            self._conn.close()
            await self._conn.wait_closed()
            self._conn = None

    async def execute(self, command: str, timeout: int | None = None) -> AdapterResult:
        if self._conn is None:
            raise RuntimeError("SSH adapter is disabled and not connected")

        try:
            result = await self._conn.run(command, check=False, timeout=timeout)
            return AdapterResult(stdout=result.stdout, stderr=result.stderr, exit_code=result.exit_status or 0)
        except Exception as exc:
            return AdapterResult(stderr=str(exc), exit_code=1)


class VisaDeviceAdapter(DeviceAdapter):
    async def connect(self) -> None:
        await asyncio.sleep(0.02)

    async def disconnect(self) -> None:
        await asyncio.sleep(0.01)

    async def execute(self, command: str, timeout: int | None = None) -> AdapterResult:
        await asyncio.sleep(min(0.1, max(0.01, (timeout or 1) / 120.0)))
        return AdapterResult(stdout=f"VISA[{self.device.visa_address or self.device.id}] {command}\n", exit_code=0)


def build_adapter(device: DeviceRecord) -> DeviceAdapter:
    if device.connection_type == ConnectionType.MOCK:
        return MockDeviceAdapter(device)
    raise RuntimeError("Mock Lab v1 does not permit SSH or VISA adapters")


class ExecutionEngine:
    def __init__(self, store: PlatformStore, bus: EventBus) -> None:
        self.store = store
        self.bus = bus

    async def execute_flow(self, flow_id: str, actor: str = "api") -> dict[str, Any]:
        flow = self.store.get_flow(flow_id)
        execution = self.store.create_execution(flow)
        execution.started_at = utc_now()
        execution.status = ExecutionStatus.RUNNING

        self.bus.publish(
            {
                "type": "execution_started",
                "execution_id": execution.id,
                "flow_id": flow.id,
                "flow_name": flow.name,
                "actor": actor,
            }
        )

        adapters: dict[str, DeviceAdapter] = {}
        status = ExecutionStatus.SUCCESS

        try:
            for step in flow.steps:
                device = self.store.get_device(step.device_id)
                command = self._resolve_command(step, device)
                adapter = adapters.setdefault(step.device_id, build_adapter(device))
                await self._ensure_connected(step.device_id, adapter)

                start = time.perf_counter()
                self.bus.publish(
                    {
                        "type": "step_started",
                        "execution_id": execution.id,
                        "step_id": step.id,
                        "device_id": device.id,
                        "command": command,
                    }
                )

                result = await adapter.execute(command, timeout=step.timeout or device.timeout)
                if step.expected_response and step.expected_response.lower() not in result.stdout.lower():
                    message = (
                        f"Expected response `{step.expected_response}` was not found in device output"
                    )
                    result.stderr = f"{result.stderr}\n{message}".strip()
                    result.exit_code = 1
                duration_ms = int((time.perf_counter() - start) * 1000)
                step_status = StepStatus.SUCCESS if result.exit_code == 0 else StepStatus.FAILED

                if result.exit_code != 0:
                    status = ExecutionStatus.FAILED

                step_result = StepResult(
                    step_id=step.id,
                    device_id=device.id,
                    command=command,
                    status=step_status,
                    exit_code=result.exit_code,
                    stdout=result.stdout,
                    stderr=result.stderr,
                    duration_ms=duration_ms,
                )
                self.store.append_step_result(execution.id, step_result)
                self.bus.publish(
                    {
                        "type": "step_finished",
                        "execution_id": execution.id,
                        "step_id": step.id,
                        "device_id": device.id,
                        "status": step_status.value,
                        "exit_code": result.exit_code,
                        "command": command,
                        "stdout": result.stdout,
                        "stderr": result.stderr,
                        "duration_ms": duration_ms,
                    }
                )

                if result.stdout:
                    self.bus.publish(
                        {
                            "type": "stdout",
                            "execution_id": execution.id,
                            "step_id": step.id,
                            "device_id": device.id,
                            "data": result.stdout,
                        }
                    )
                if result.stderr:
                    self.bus.publish(
                        {
                            "type": "stderr",
                            "execution_id": execution.id,
                            "step_id": step.id,
                            "device_id": device.id,
                            "data": result.stderr,
                        }
                    )

                if step_status == StepStatus.FAILED and not (step.continue_on_error or flow.continue_on_error):
                    break
        except Exception as exc:
            status = ExecutionStatus.FAILED
            self.bus.publish(
                {
                    "type": "error",
                    "execution_id": execution.id,
                    "message": str(exc),
                }
            )
        finally:
            for adapter in adapters.values():
                try:
                    await adapter.disconnect()
                except Exception:
                    logger.exception("Failed to disconnect device adapter")

        summary = self._summarize_execution(execution.id)
        execution = self.store.finalize_execution(execution.id, status, summary)
        self.bus.publish(
            {
                "type": "execution_finished",
                "execution_id": execution.id,
                "flow_id": flow.id,
                "status": execution.status.value,
                "summary": execution.summary,
                "duration_ms": execution.duration_ms,
            }
        )
        self.store.record_event(
            {
                "type": "execution_finished",
                "execution_id": execution.id,
                "flow_id": flow.id,
                "status": execution.status.value,
                "summary": execution.summary,
            }
        )
        return model_to_dict(execution)

    async def _ensure_connected(self, device_id: str, adapter: DeviceAdapter) -> None:
        device = self.store.get_device(device_id)
        if device.status != "connected":
            await adapter.connect()
            self.store.update_device_status(device.id, "connected")
            self.bus.publish({"type": "device_connected", "device_id": device.id, "name": device.name})

    def _resolve_command(self, step, device: DeviceRecord) -> str:
        if step.command_text:
            return step.command_text.format(**step.params)
        if step.command_id:
            command = self.store.get_command(step.command_id)
            if step.command_fingerprint and command.fingerprint() != step.command_fingerprint:
                raise ValueError(f"Catalog command {step.command_id} changed since approval")
            return command.render(step.params)
        raise ValueError(f"Step {step.id} has no command")

    def _summarize_execution(self, execution_id: str) -> str:
        execution = self.store.executions[execution_id]
        total = len(execution.step_results)
        passed = sum(1 for step in execution.step_results if step.status == StepStatus.SUCCESS)
        failed = total - passed
        return f"{passed}/{total} steps passed, {failed} failed"


def _extract_number(text: str) -> float | None:
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)", text)
    if not match:
        return None
    value = float(match.group(1))
    if math.isnan(value):
        return None
    return value
