from __future__ import annotations

from ota_platform.agent import AgentWorkflow
from ota_platform.ai import AIService
from ota_platform.catalog import load_command_catalog
from ota_platform.evals import evaluate_agent_cases
from ota_platform.events import EventBus
from ota_platform.execution import ExecutionEngine
from ota_platform.persistence import SQLiteAgentRepository
from ota_platform.store import PlatformStore


def test_eval_harness_scores_grounding_and_expected_tools() -> None:
    catalog = load_command_catalog()
    store = PlatformStore(catalog)
    workflow = AgentWorkflow(
        store,
        ExecutionEngine(store, EventBus()),
        AIService(catalog, provider="rules"),
        SQLiteAgentRepository(":memory:"),
    )
    cases = [
        {
            "id": "status",
            "goal": "检查 OTA 状态",
            "device_id": "aau-mock-1",
            "expected_commands": ["ota_status"],
        },
        {
            "id": "frequency-trace",
            "goal": "在 3.5GHz 设置载频并采集日志",
            "device_id": "aau-mock-1",
            "expected_commands": ["ota_status", "ota_set_frequency", "ota_collect_trace"],
        },
    ]

    report = evaluate_agent_cases(workflow, cases)

    assert report["case_count"] == 2
    assert report["grounded_plan_rate"] == 1.0
    assert report["expected_tool_recall"] == 1.0
    assert all(case["passed"] for case in report["cases"])

