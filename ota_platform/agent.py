from __future__ import annotations

import hashlib
import json
from uuid import uuid4

from .ai import AIService
from .execution import ExecutionEngine
from .models import (
    AgentApproval,
    AgentPlan,
    AgentPlanStep,
    AgentRunRecord,
    AgentRunStatus,
    AgentTraceEvent,
    CommandStep,
    GenerateFlowRequest,
    TestFlow,
    utc_now,
)
from .persistence import SQLiteAgentRepository
from .store import PlatformStore


class AgentWorkflow:
    """Catalog-grounded, approval-gated OTA test agent for the Mock Lab."""

    def __init__(
        self,
        store: PlatformStore,
        engine: ExecutionEngine,
        ai: AIService,
        repository: SQLiteAgentRepository,
    ) -> None:
        self.store = store
        self.engine = engine
        self.ai = ai
        self.repository = repository

    def create_run(self, goal: str, device_id: str) -> AgentRunRecord:
        device = self.store.get_device(device_id)
        if device.connection_type.value != "mock":
            raise ValueError("Agent v1 only supports Mock Lab devices")

        run = AgentRunRecord(
            id=f"agent-{uuid4().hex[:10]}",
            goal=goal,
            device_id=device_id,
        )
        self._trace(run, "inspect_catalog", {"command_count": len(self.store.commands)})
        generated = self.ai.generate_flow(
            GenerateFlowRequest(goal=goal, device_id=device_id),
            default_device_id=device_id,
        )
        self._trace(run, "create_plan", {"provider": generated.provider})
        try:
            run.plan = self._build_plan(run, generated.steps, generated.rationale, version=1)
        except KeyError as exc:
            raise ValueError("Planner selected a command outside the approved catalog") from exc
        self._validate_plan(run.plan)
        self._trace(
            run,
            "validate_plan",
            {"plan_digest": run.plan.digest, "step_count": len(run.plan.steps)},
        )
        run.updated_at = utc_now()
        return self.repository.save(run)

    def get_run(self, run_id: str) -> AgentRunRecord:
        run = self.repository.get(run_id)
        if run is None:
            raise KeyError(f"Unknown agent run: {run_id}")
        return run

    def list_runs(self) -> list[AgentRunRecord]:
        return self.repository.list()

    def approve(self, run_id: str, plan_digest: str, approved_by: str) -> AgentRunRecord:
        run = self.get_run(run_id)
        self._require_current_digest(run, plan_digest)
        if run.status != AgentRunStatus.PENDING_APPROVAL:
            raise ValueError(f"Agent run cannot be approved from {run.status.value}")
        run.approval = AgentApproval(plan_digest=plan_digest, approved_by=approved_by)
        run.status = AgentRunStatus.APPROVED
        self._trace(run, "approve_plan", {"plan_digest": plan_digest, "approved_by": approved_by})
        run.updated_at = utc_now()
        return self.repository.save(run)

    def reject(self, run_id: str, plan_digest: str, rejected_by: str) -> AgentRunRecord:
        run = self.get_run(run_id)
        self._require_current_digest(run, plan_digest)
        if run.status != AgentRunStatus.PENDING_APPROVAL:
            raise ValueError(f"Agent run cannot be rejected from {run.status.value}")
        run.status = AgentRunStatus.REJECTED
        run.final_answer = "Plan rejected by human reviewer."
        self._trace(run, "reject_plan", {"plan_digest": plan_digest, "rejected_by": rejected_by})
        run.updated_at = utc_now()
        return self.repository.save(run)

    async def execute(self, run_id: str, plan_digest: str) -> AgentRunRecord:
        run = self.get_run(run_id)
        self._require_current_digest(run, plan_digest)
        if run.status != AgentRunStatus.APPROVED or run.approval is None:
            raise PermissionError("Human approval is required before execution")
        if run.approval.plan_digest != plan_digest:
            raise PermissionError("Approval does not match the current plan")

        self._validate_plan(run.plan)
        run.status = AgentRunStatus.RUNNING
        self._trace(run, "execute_plan", {"plan_digest": plan_digest})
        self.repository.save(run)

        flow = self._materialize_flow(run)
        execution = await self.engine.execute_flow(flow.id, actor=f"agent:{run.id}")
        run.execution_id = execution["id"]
        self._trace(
            run,
            "observe_result",
            {"execution_id": run.execution_id, "status": execution["status"]},
        )

        if execution["status"] == "success":
            if run.replan_count:
                run.status = AgentRunStatus.RECOVERY_COMPLETE
                run.final_answer = (
                    "Original objective failed; recovery completed with additional evidence. "
                    f"Original result: {run.failure_summary}. Recovery result: {execution['summary']}"
                )
            else:
                run.status = AgentRunStatus.SUCCEEDED
                run.final_answer = execution["summary"]
        elif run.replan_count == 0:
            run.replan_count = 1
            run.failure_summary = execution["summary"]
            run.plan = self._recovery_plan(run)
            run.approval = None
            run.status = AgentRunStatus.PENDING_APPROVAL
            run.final_answer = "Execution failed. A bounded recovery plan is ready for approval."
            self._trace(
                run,
                "replan_after_failure",
                {"plan_digest": run.plan.digest, "version": run.plan.version},
            )
        else:
            run.status = AgentRunStatus.FAILED
            run.final_answer = execution["summary"]

        run.updated_at = utc_now()
        self._trace(run, "summarize_run", {"status": run.status.value})
        return self.repository.save(run)

    def _build_plan(self, run, generated_steps, rationale: str, version: int) -> AgentPlan:
        steps: list[AgentPlanStep] = []
        for generated in generated_steps:
            if not generated.command_id:
                raise ValueError("Generated plan contains an ungrounded command")
            command = self.store.get_command(generated.command_id)
            params = dict(generated.params)
            command.render(params)
            steps.append(
                AgentPlanStep(
                    device_id=run.device_id,
                    command_id=command.id,
                    command_fingerprint=command.fingerprint(),
                    params=params,
                    expected_response="status OK" if command.id == "ota_status" else None,
                    description=generated.description,
                    risk=self._risk_for(command),
                )
            )
        digest = self._plan_digest(version, steps)
        return AgentPlan(version=version, digest=digest, rationale=rationale, steps=steps)

    def _validate_plan(self, plan: AgentPlan | None) -> None:
        if plan is None:
            raise ValueError("Agent run has no plan")
        for step in plan.steps:
            device = self.store.get_device(step.device_id)
            if device.connection_type.value != "mock":
                raise ValueError("Agent v1 only supports Mock Lab devices")
            command = self.store.get_command(step.command_id)
            if command.fingerprint() != step.command_fingerprint:
                raise ValueError(
                    f"Catalog command {step.command_id} changed since approval"
                )
            command.render(step.params)
            if step.command_text is not None:
                raise ValueError("Raw command execution is forbidden")

    def _materialize_flow(self, run: AgentRunRecord) -> TestFlow:
        assert run.plan is not None
        flow = TestFlow(
            id=f"{run.id}-v{run.plan.version}",
            name=f"Agent Run {run.id} v{run.plan.version}",
            description=run.plan.rationale,
            steps=[
                CommandStep(
                    id=f"agent-step-{index}",
                    device_id=step.device_id,
                    command_id=step.command_id,
                    command_fingerprint=step.command_fingerprint,
                    params=step.params,
                    timeout=step.timeout,
                    expected_response=step.expected_response,
                    description=step.description,
                )
                for index, step in enumerate(run.plan.steps, start=1)
            ],
        )
        self.store.flows[flow.id] = flow
        return flow

    def _recovery_plan(self, run: AgentRunRecord) -> AgentPlan:
        assert run.plan is not None
        command_id = "ota_status" if "ota_status" in self.store.commands else next(iter(self.store.commands))
        step = AgentPlanStep(
            device_id=run.device_id,
            command_id=command_id,
            command_fingerprint=self.store.get_command(command_id).fingerprint(),
            expected_response="status OK" if command_id == "ota_status" else None,
            description="Bounded recovery health check",
            risk="low",
        )
        version = run.plan.version + 1
        plan = AgentPlan(
            version=version,
            digest=self._plan_digest(version, [step]),
            rationale="Run one safe health check after the failed plan.",
            steps=[step],
        )
        self._validate_plan(plan)
        return plan

    @staticmethod
    def _risk_for(command) -> str:
        risk = str(command.metadata.get("risk", "low")).lower()
        if risk not in {"low", "medium", "high"}:
            raise ValueError(f"Catalog command {command.id} has invalid risk metadata")
        return risk

    @staticmethod
    def _plan_digest(version: int, steps: list[AgentPlanStep]) -> str:
        payload = {
            "version": version,
            "steps": [step.model_dump(mode="json") for step in steps],
        }
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _require_current_digest(run: AgentRunRecord, plan_digest: str) -> None:
        if run.plan is None or run.plan.digest != plan_digest:
            raise ValueError("Plan digest does not match the current plan")

    @staticmethod
    def _trace(run: AgentRunRecord, action: str, detail: dict) -> None:
        run.trace.append(
            AgentTraceEvent(
                sequence=len(run.trace) + 1,
                action=action,
                detail=detail,
            )
        )
