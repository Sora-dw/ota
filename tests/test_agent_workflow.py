from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from ota_platform.agent import AgentWorkflow
from ota_platform.ai import AIService
from ota_platform.catalog import load_command_catalog
from ota_platform.events import EventBus
from ota_platform.execution import ExecutionEngine
from ota_platform.models import AgentRunStatus
from ota_platform.persistence import SQLiteAgentRepository
from ota_platform.store import PlatformStore


def build_workflow(database: str = ":memory:") -> AgentWorkflow:
    catalog = load_command_catalog()
    store = PlatformStore(catalog)
    engine = ExecutionEngine(store, EventBus())
    repository = SQLiteAgentRepository(database)
    return AgentWorkflow(store, engine, AIService(catalog, provider="rules"), repository)


def test_agent_creates_grounded_plan_that_requires_approval() -> None:
    workflow = build_workflow()

    run = workflow.create_run(
        goal="测试 AAU 在 3.5GHz 下的发射功率并采集日志",
        device_id="aau-mock-1",
    )

    assert run.status == AgentRunStatus.PENDING_APPROVAL
    assert run.plan is not None
    assert run.plan.digest
    assert run.plan.version == 1
    assert all(step.command_id in workflow.store.commands for step in run.plan.steps)
    assert all(step.command_text is None for step in run.plan.steps)
    assert [event.action for event in run.trace][:3] == [
        "inspect_catalog",
        "create_plan",
        "validate_plan",
    ]


def test_agent_rejects_execution_without_approval() -> None:
    workflow = build_workflow()
    run = workflow.create_run("检查 OTA 状态", "aau-mock-1")

    with pytest.raises(PermissionError, match="approval"):
        asyncio.run(workflow.execute(run.id, run.plan.digest))


def test_agent_rejects_stale_plan_digest() -> None:
    workflow = build_workflow()
    run = workflow.create_run("检查 OTA 状态", "aau-mock-1")

    with pytest.raises(ValueError, match="digest"):
        workflow.approve(run.id, "stale-digest", approved_by="interviewer")


def test_agent_rejection_is_persisted_and_listed() -> None:
    workflow = build_workflow()
    run = workflow.create_run("检查 OTA 状态", "aau-mock-1")

    rejected = workflow.reject(
        run.id,
        run.plan.digest,
        rejected_by="interviewer",
    )

    assert rejected.status == AgentRunStatus.REJECTED
    assert rejected.final_answer == "Plan rejected by human reviewer."
    listed = workflow.list_runs()
    assert [item.id for item in listed] == [run.id]
    assert listed[0].trace[-1].action == "reject_plan"


def test_approved_agent_executes_and_persists_trace(tmp_path: Path) -> None:
    database = str(tmp_path / "agent.db")
    workflow = build_workflow(database)
    run = workflow.create_run("检查 OTA 状态", "aau-mock-1")
    workflow.approve(run.id, run.plan.digest, approved_by="interviewer")

    completed = asyncio.run(workflow.execute(run.id, run.plan.digest))

    assert completed.status == AgentRunStatus.SUCCEEDED
    assert completed.execution_id
    assert "passed" in completed.final_answer
    assert any(event.action == "execute_plan" for event in completed.trace)
    assert any(event.action == "observe_result" for event in completed.trace)

    reopened = SQLiteAgentRepository(database).get(run.id)
    assert reopened is not None
    assert reopened.status == AgentRunStatus.SUCCEEDED
    assert reopened.plan.digest == run.plan.digest
    assert len(reopened.trace) == len(completed.trace)


def test_failed_execution_replans_once_and_requires_fresh_approval() -> None:
    workflow = build_workflow()
    run = workflow.create_run("检查 OTA 状态", "aau-mock-1")
    old_digest = run.plan.digest
    workflow.approve(run.id, old_digest, approved_by="interviewer")

    async def fail_execution(flow_id: str, actor: str = "api") -> dict:
        return {
            "id": "exec-failed",
            "status": "failed",
            "summary": "0/1 steps passed, 1 failed",
        }

    workflow.engine.execute_flow = fail_execution
    replanned = asyncio.run(workflow.execute(run.id, old_digest))

    assert replanned.status == AgentRunStatus.PENDING_APPROVAL
    assert replanned.replan_count == 1
    assert replanned.plan.version == 2
    assert replanned.plan.digest != old_digest
    assert replanned.approval is None
    with pytest.raises(ValueError, match="digest"):
        workflow.approve(run.id, old_digest, approved_by="interviewer")


def test_successful_recovery_does_not_claim_original_goal_succeeded() -> None:
    workflow = build_workflow()
    run = workflow.create_run("检查 OTA 状态", "aau-mock-1")
    workflow.approve(run.id, run.plan.digest, approved_by="interviewer")

    calls = 0

    async def fail_then_recover(flow_id: str, actor: str = "api") -> dict:
        nonlocal calls
        calls += 1
        if calls == 1:
            return {"id": "exec-failed", "status": "failed", "summary": "original plan failed"}
        return {"id": "exec-recovery", "status": "success", "summary": "1/1 steps passed, 0 failed"}

    workflow.engine.execute_flow = fail_then_recover
    replanned = asyncio.run(workflow.execute(run.id, run.plan.digest))
    workflow.approve(replanned.id, replanned.plan.digest, approved_by="interviewer")
    recovered = asyncio.run(workflow.execute(replanned.id, replanned.plan.digest))

    assert recovered.status == AgentRunStatus.RECOVERY_COMPLETE
    assert "original objective failed" in recovered.final_answer.lower()
    assert "recovery" in recovered.final_answer.lower()


def test_catalog_change_invalidates_approved_plan() -> None:
    workflow = build_workflow()
    run = workflow.create_run("检查 OTA 状态", "aau-mock-1")
    workflow.approve(run.id, run.plan.digest, approved_by="interviewer")
    workflow.store.commands["ota_status"].command = "changed command"

    with pytest.raises(ValueError, match="changed since approval"):
        asyncio.run(workflow.execute(run.id, run.plan.digest))
