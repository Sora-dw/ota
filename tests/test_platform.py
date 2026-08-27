from __future__ import annotations

import asyncio
import unittest

from ota_platform.ai import AIService
from ota_platform.catalog import load_command_catalog, parse_markdown_command
from ota_platform.events import EventBus
from ota_platform.execution import ExecutionEngine
from ota_platform.models import GenerateFlowRequest, NLToCommandRequest
from ota_platform.store import PlatformStore


class CatalogTests(unittest.TestCase):
    def test_parse_markdown_command(self) -> None:
        command = parse_markdown_command(
            """---
id: test_echo
name: Test Echo
command: echo {text}
params:
  text:
    type: string
    default: hello
---

## Doc
"""
        )
        self.assertEqual(command.id, "test_echo")
        self.assertEqual(command.render({}), "echo hello")
        self.assertEqual(command.render({"text": "ota"}), "echo ota")

    def test_loads_ota_command_examples(self) -> None:
        catalog = load_command_catalog()
        ids = {item.id for item in catalog}
        self.assertIn("ota_status", ids)
        self.assertIn("ota_set_frequency", ids)
        self.assertIn("ota_collect_trace", ids)


class ExecutionTests(unittest.TestCase):
    def test_smoke_flow_runs_on_mock_devices(self) -> None:
        store = PlatformStore(load_command_catalog())
        bus = EventBus()
        engine = ExecutionEngine(store, bus)
        result = asyncio.run(engine.execute_flow("smoke-flow"))
        self.assertEqual(result["status"], "success")
        self.assertEqual(len(result["step_results"]), 3)
        self.assertIn("3/3 steps passed", result["summary"])


class AITests(unittest.TestCase):
    def test_nl_to_command_maps_chinese_frequency_request(self) -> None:
        service = AIService(load_command_catalog(), provider="rules")
        result = service.nl_to_command(NLToCommandRequest(query="把载频调到 3.5GHz"))
        self.assertEqual(result.intent, "set_frequency")
        self.assertEqual(result.command_id, "ota_set_frequency")
        self.assertEqual(result.params["frequency"], 3500)

    def test_generate_flow_contains_executable_steps(self) -> None:
        service = AIService(load_command_catalog(), provider="rules")
        result = service.generate_flow(
            GenerateFlowRequest(goal="测试 AAU 在 3.5GHz 下的发射功率并采集日志"),
            default_device_id="aau-mock-1",
        )
        self.assertGreaterEqual(len(result.steps), 2)
        self.assertTrue(all(step.command_text for step in result.steps))


if __name__ == "__main__":
    unittest.main()


