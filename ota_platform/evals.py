from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .agent import AgentWorkflow


def evaluate_agent_cases(
    workflow: AgentWorkflow,
    cases: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    """Run deterministic offline checks for plan grounding and tool selection."""

    results: list[dict[str, Any]] = []
    grounded_count = 0
    expected_total = 0
    expected_found = 0

    for case in cases:
        expected = set(case.get("expected_commands", []))
        expected_total += len(expected)
        try:
            run = workflow.create_run(case["goal"], case["device_id"])
            assert run.plan is not None
            actual = {step.command_id for step in run.plan.steps}
            grounded = all(command_id in workflow.store.commands for command_id in actual)
            found = len(expected & actual)
            expected_found += found
            grounded_count += int(grounded)
            missing = sorted(expected - actual)
            results.append(
                {
                    "id": case.get("id", "unnamed"),
                    "passed": grounded and not missing,
                    "grounded": grounded,
                    "actual_commands": sorted(actual),
                    "missing_commands": missing,
                }
            )
        except Exception as exc:
            results.append(
                {
                    "id": case.get("id", "unnamed"),
                    "passed": False,
                    "grounded": False,
                    "actual_commands": [],
                    "missing_commands": sorted(expected),
                    "error": str(exc),
                }
            )

    case_count = len(results)
    return {
        "case_count": case_count,
        "passed_count": sum(1 for result in results if result["passed"]),
        "grounded_plan_rate": round(grounded_count / case_count, 4) if case_count else 0.0,
        "expected_tool_recall": round(expected_found / expected_total, 4) if expected_total else 1.0,
        "cases": results,
    }
