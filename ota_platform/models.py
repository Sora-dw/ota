from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, model_validator


def utc_now() -> datetime:
    return datetime.now(UTC)


class ConnectionType(str, Enum):
    SSH = "ssh"
    VISA = "visa"
    MOCK = "mock"


class DeviceType(str, Enum):
    RRU = "RRU"
    AAU = "AAU"
    BBU = "BBU"
    SPECTRUM = "SPECTRUM"
    GENERATOR = "GENERATOR"
    NETWORK_ANALYZER = "NETWORK_ANALYZER"
    MOCK = "MOCK"


class ExecutionStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


class CommandParamSpec(BaseModel):
    type: str = "string"
    default: Any = None
    desc: str = ""
    required: bool = False
    choices: list[Any] = Field(default_factory=list)


class CommandDefinition(BaseModel):
    id: str
    name: str
    command: str
    params: dict[str, CommandParamSpec] = Field(default_factory=dict)
    description: str = ""
    category: str = "general"
    doc: str = ""
    source_path: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    def fingerprint(self) -> str:
        snapshot = self.model_dump(
            mode="json",
            exclude={"doc", "source_path"},
        )
        canonical = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def render(self, params: Mapping[str, Any] | None = None) -> str:
        supplied = dict(params or {})
        unknown = sorted(set(supplied) - set(self.params))
        if unknown:
            raise ValueError(f"Unknown parameter(s): {', '.join(unknown)}")

        values: dict[str, Any] = {}
        for key, spec in self.params.items():
            if key in supplied:
                value = supplied[key]
            else:
                value = spec.default
            if spec.required and value is None:
                raise ValueError(f"Parameter {key} is required")
            if value is not None:
                value = _coerce_command_param(key, value, spec.type)
            if spec.choices and value not in spec.choices:
                raise ValueError(f"Parameter {key} must be one of the allowed choices")
            values[key] = value
        try:
            return self.command.format(**values)
        except (KeyError, ValueError) as exc:
            raise ValueError(f"Unable to render command {self.id}: {exc}") from exc


def _coerce_command_param(name: str, value: Any, type_name: str) -> Any:
    normalized = type_name.lower()
    try:
        if normalized in {"int", "integer"}:
            if isinstance(value, bool):
                raise ValueError
            return int(value)
        if normalized in {"float", "number"}:
            if isinstance(value, bool):
                raise ValueError
            return float(value)
        if normalized in {"bool", "boolean"}:
            if isinstance(value, bool):
                return value
            if str(value).lower() in {"true", "1", "yes"}:
                return True
            if str(value).lower() in {"false", "0", "no"}:
                return False
            raise ValueError
        if normalized in {"str", "string"}:
            return str(value)
        return value
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Parameter {name} must be {type_name}") from exc


class DeviceBase(BaseModel):
    name: str
    device_type: DeviceType
    connection_type: ConnectionType
    host: str | None = None
    port: int = 22
    username: str | None = None
    password: str | None = None
    visa_address: str | None = None
    timeout: int = 30
    metadata: dict[str, Any] = Field(default_factory=dict)


class DeviceCreate(DeviceBase):
    pass


class DeviceRecord(DeviceBase):
    id: str
    status: str = "disconnected"
    last_error: str | None = None
    connected_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class CommandStep(BaseModel):
    id: str
    device_id: str
    command_id: str | None = None
    command_fingerprint: str | None = None
    command_text: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    timeout: int | None = None
    expected_response: str | None = None
    description: str = ""
    continue_on_error: bool = False


class FlowCreate(BaseModel):
    name: str
    description: str = ""
    continue_on_error: bool = False


class TestFlow(BaseModel):
    id: str
    name: str
    description: str = ""
    continue_on_error: bool = False
    steps: list[CommandStep] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class StepResult(BaseModel):
    step_id: str
    device_id: str
    command: str
    status: StepStatus
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0


class ExecutionRecord(BaseModel):
    id: str
    flow_id: str
    flow_name: str
    status: ExecutionStatus = ExecutionStatus.PENDING
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: int = 0
    summary: str = ""
    step_results: list[StepResult] = Field(default_factory=list)


class ImportMarkdownRequest(BaseModel):
    markdown: str
    replace: bool = False


class ImportYamlRequest(BaseModel):
    yaml_text: str
    replace: bool = False


class AddStepRequest(BaseModel):
    device_id: str
    command_id: str
    command_text: None = None
    params: dict[str, Any] = Field(default_factory=dict)
    timeout: int | None = None
    expected_response: str | None = None
    description: str = ""
    continue_on_error: bool = False

    @model_validator(mode="before")
    @classmethod
    def reject_raw_command(cls, data: Any) -> Any:
        if isinstance(data, Mapping) and data.get("command_text") is not None:
            raise ValueError("Raw command_text is not allowed; use a catalog command_id")
        return data


class ReorderStepsRequest(BaseModel):
    step_ids: list[str]


class DiagnoseRequest(BaseModel):
    device_id: str | None = None
    device_type: DeviceType | None = None
    command: str | None = None
    error: str
    response: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


class DiagnoseResponse(BaseModel):
    provider: str
    mode: str
    severity: str
    likely_cause: str
    suggested_fixes: list[str] = Field(default_factory=list)
    confidence: float = 0.0
    tool_trace: list[dict[str, Any]] = Field(default_factory=list)


class GenerateFlowRequest(BaseModel):
    goal: str
    device_type: DeviceType | None = None
    device_id: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


class GeneratedFlowStep(BaseModel):
    device_id: str
    command_id: str | None = None
    command_text: str
    params: dict[str, Any] = Field(default_factory=dict)
    description: str = ""


class GenerateFlowResponse(BaseModel):
    provider: str
    mode: str
    flow_name: str
    rationale: str
    estimated_duration: int = 0
    steps: list[GeneratedFlowStep] = Field(default_factory=list)
    tool_trace: list[dict[str, Any]] = Field(default_factory=list)


class NLToCommandRequest(BaseModel):
    query: str
    device_type: DeviceType | None = None
    device_id: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


class NLToCommandResponse(BaseModel):
    provider: str
    mode: str
    intent: str
    confidence: float = 0.0
    command_id: str | None = None
    command_text: str
    params: dict[str, Any] = Field(default_factory=dict)
    tool_trace: list[dict[str, Any]] = Field(default_factory=list)


class RecommendRequest(BaseModel):
    device_id: str
    current_state: dict[str, Any] = Field(default_factory=dict)
    history: list[dict[str, Any]] = Field(default_factory=list)


class RecommendItem(BaseModel):
    command_id: str | None = None
    command_text: str
    reason: str
    confidence: float = 0.0
    params: dict[str, Any] = Field(default_factory=dict)


class RecommendResponse(BaseModel):
    provider: str
    mode: str
    recommendations: list[RecommendItem] = Field(default_factory=list)
    tool_trace: list[dict[str, Any]] = Field(default_factory=list)


class AgentRunRequest(BaseModel):
    prompt: str
    device_id: str | None = None
    device_type: DeviceType | None = None
    context: dict[str, Any] = Field(default_factory=dict)


class AgentRunResponse(BaseModel):
    provider: str
    mode: str
    intent: str
    final_answer: str
    tool_trace: list[dict[str, Any]] = Field(default_factory=list)
    confidence: float = 0.0


class AgentRunStatus(str, Enum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    RECOVERY_COMPLETE = "recovery_complete"
    FAILED = "failed"
    REJECTED = "rejected"


class AgentPlanStep(BaseModel):
    device_id: str
    command_id: str
    command_fingerprint: str
    command_text: None = None
    params: dict[str, Any] = Field(default_factory=dict)
    expected_response: str | None = None
    timeout: int = Field(default=30, ge=1, le=120)
    description: str = ""
    risk: str = "low"


class AgentPlan(BaseModel):
    version: int = Field(ge=1)
    digest: str
    rationale: str = ""
    steps: list[AgentPlanStep] = Field(min_length=1, max_length=8)


class AgentApproval(BaseModel):
    plan_digest: str
    approved_by: str
    approved_at: datetime = Field(default_factory=utc_now)


class AgentTraceEvent(BaseModel):
    sequence: int
    action: str
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class AgentRunRecord(BaseModel):
    id: str
    goal: str
    device_id: str
    status: AgentRunStatus = AgentRunStatus.PENDING_APPROVAL
    plan: AgentPlan | None = None
    approval: AgentApproval | None = None
    execution_id: str | None = None
    replan_count: int = Field(default=0, ge=0, le=1)
    final_answer: str = ""
    failure_summary: str | None = None
    trace: list[AgentTraceEvent] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class AgentCreateRequest(BaseModel):
    goal: str = Field(min_length=3, max_length=1000)
    device_id: str


class AgentApprovalRequest(BaseModel):
    plan_digest: str
    approved_by: str = Field(min_length=1, max_length=100)


class AgentExecuteRequest(BaseModel):
    plan_digest: str


class SummaryResponse(BaseModel):
    command_count: int
    device_count: int
    flow_count: int
    execution_count: int
    connected_devices: int
    recent_events: list[dict[str, Any]] = Field(default_factory=list)


def model_to_dict(model: BaseModel) -> dict[str, Any]:
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return model.dict()
