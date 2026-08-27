from __future__ import annotations

import asyncio
import sys

import pytest
from pydantic import ValidationError

from ota_platform.catalog import load_command_catalog
from ota_platform.events import EventBus
from ota_platform.execution import ExecutionEngine, ShellDeviceAdapter, build_adapter
from ota_platform.models import (
    AddStepRequest,
    CommandDefinition,
    CommandParamSpec,
    ConnectionType,
    DeviceRecord,
    DeviceType,
)
from ota_platform.store import PlatformStore


def test_raw_command_text_is_rejected() -> None:
    with pytest.raises(ValidationError):
        AddStepRequest(device_id="aau-mock-1", command_text="rm -rf /tmp/demo")


def test_command_parameters_are_strictly_validated() -> None:
    command = CommandDefinition(
        id="mode",
        name="Set mode",
        command="set mode {mode}",
        params={
            "mode": CommandParamSpec(
                type="string",
                required=True,
                choices=["safe", "test"],
            )
        },
    )

    with pytest.raises(ValueError, match="required"):
        command.render({})
    with pytest.raises(ValueError, match="choice"):
        command.render({"mode": "unsafe"})
    with pytest.raises(ValueError, match="Unknown parameter"):
        command.render({"mode": "safe", "extra": "value"})


def test_expected_response_mismatch_fails_step() -> None:
    store = PlatformStore(load_command_catalog())
    store.flows["smoke-flow"].steps[0].expected_response = "THIS WILL NOT MATCH"
    engine = ExecutionEngine(store, EventBus())

    result = asyncio.run(engine.execute_flow("smoke-flow"))

    assert result["status"] == "failed"
    assert result["step_results"][0]["status"] == "failed"
    assert "expected response" in result["step_results"][0]["stderr"].lower()


def test_missing_ssh_dependency_never_falls_back_to_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    device = DeviceRecord(
        id="ssh-1",
        name="SSH device",
        device_type=DeviceType.AAU,
        connection_type=ConnectionType.SSH,
        host="192.0.2.1",
    )
    adapter = ShellDeviceAdapter(device)
    monkeypatch.setitem(sys.modules, "asyncssh", None)

    with pytest.raises(RuntimeError, match="asyncssh"):
        asyncio.run(adapter.connect())

    with pytest.raises(RuntimeError, match="not connected"):
        asyncio.run(adapter.execute("show status"))

    with pytest.raises(RuntimeError, match="Mock Lab"):
        build_adapter(device)


def test_device_public_payload_never_contains_password() -> None:
    store = PlatformStore(load_command_catalog())

    payload = store.list_device_payloads()

    assert payload
    assert all("password" not in device for device in payload)


def test_reorder_requires_exact_step_permutation() -> None:
    store = PlatformStore(load_command_catalog())
    flow = store.get_flow("smoke-flow")

    with pytest.raises(ValueError, match="permutation"):
        store.reorder_steps(flow.id, [flow.steps[0].id])
