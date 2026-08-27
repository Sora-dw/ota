from __future__ import annotations

import argparse
import json
from pathlib import Path

from ota_platform.agent import AgentWorkflow
from ota_platform.ai import AIService
from ota_platform.catalog import load_command_catalog
from ota_platform.evals import evaluate_agent_cases
from ota_platform.events import EventBus
from ota_platform.execution import ExecutionEngine
from ota_platform.persistence import SQLiteAgentRepository
from ota_platform.store import PlatformStore


def load_cases(path: Path) -> list[dict]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Run offline OTA Agent evaluations")
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path("evals/agent_cases.jsonl"),
    )
    args = parser.parse_args()

    catalog = load_command_catalog()
    store = PlatformStore(catalog)
    workflow = AgentWorkflow(
        store,
        ExecutionEngine(store, EventBus()),
        AIService(catalog, provider="rules"),
        SQLiteAgentRepository(":memory:"),
    )
    report = evaluate_agent_cases(workflow, load_cases(args.cases))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed_count"] == report["case_count"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
