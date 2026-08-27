from __future__ import annotations

import json
import os
import re
from typing import Any

import requests

from .catalog import search_catalog
from .models import (
    AgentRunRequest,
    AgentRunResponse,
    CommandDefinition,
    DiagnoseRequest,
    DiagnoseResponse,
    GeneratedFlowStep,
    GenerateFlowRequest,
    GenerateFlowResponse,
    NLToCommandRequest,
    NLToCommandResponse,
    RecommendItem,
    RecommendRequest,
    RecommendResponse,
    model_to_dict,
)


class AIService:
    def __init__(self, catalog: list[CommandDefinition], provider: str | None = None) -> None:
        self.catalog = catalog
        self.provider = provider or ("openai" if os.getenv("OPENAI_API_KEY") else "rules")
        self.api_key = os.getenv("OPENAI_API_KEY", "")
        self.model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")

    def diagnose(self, request: DiagnoseRequest) -> DiagnoseResponse:
        tool_trace = [{"tool": "inspect_error", "input": model_to_dict(request)}]
        if self._can_use_remote():
            return self._remote_diagnose(request)

        text = " ".join(filter(None, [request.error, request.response, request.command])).lower()
        likely_cause = "Unknown failure"
        severity = "medium"
        fixes = ["Collect the full command output", "Retry with the same parameters on a mock device"]

        if any(term in text for term in ("permission denied", "auth", "authentication")):
            likely_cause = "Authentication or privilege issue"
            severity = "high"
            fixes = ["Verify username/password", "Check SSH key or privilege escalation", "Confirm the account can reach the target shell"]
        elif any(term in text for term in ("timeout", "timed out", "no route", "unreachable", "refused")):
            likely_cause = "Connectivity or timing issue"
            severity = "high"
            fixes = ["Verify host and port", "Check firewall and routing", "Increase timeout and retry"]
        elif any(term in text for term in ("not found", "unknown command", "invalid command")):
            likely_cause = "Command syntax or capability mismatch"
            severity = "medium"
            fixes = ["Compare against the command catalog", "Check device type and command template", "Use AI to map intent to the nearest supported command"]
        elif any(term in text for term in ("mismatch", "unexpected", "assert")):
            likely_cause = "Response validation mismatch"
            severity = "medium"
            fixes = ["Inspect the expected_response rule", "Broaden the matcher for whitespace and formatting differences", "Capture the raw output for comparison"]

        confidence = 0.62 if severity == "medium" else 0.82
        return DiagnoseResponse(
            provider=self.provider,
            mode="rules",
            severity=severity,
            likely_cause=likely_cause,
            suggested_fixes=fixes,
            confidence=confidence,
            tool_trace=tool_trace,
        )

    def generate_flow(self, request: GenerateFlowRequest, default_device_id: str | None = None) -> GenerateFlowResponse:
        tool_trace = [{"tool": "plan_flow", "input": model_to_dict(request)}]
        if self._can_use_remote():
            return self._remote_generate_flow(request)

        target_device = request.device_id or default_device_id or "aau-mock-1"
        goal = request.goal.lower()
        steps: list[GeneratedFlowStep] = []
        rationale: list[str] = []

        status_cmd = self._best_match("status")
        if status_cmd:
            steps.append(
                GeneratedFlowStep(
                    device_id=target_device,
                    command_id=status_cmd.id,
                    command_text=status_cmd.render(),
                    description="Check device health",
                )
            )
            rationale.append("start with a health check")

        if any(token in goal for token in ("频率", "载频", "frequency", "tune", "carrier", "发射")):
            freq_cmd = self._best_match("frequency") or self._best_match("载频") or self._best_match("set")
            if freq_cmd:
                params = self._guess_frequency_params(request.goal)
                steps.append(
                    GeneratedFlowStep(
                        device_id=target_device,
                        command_id=freq_cmd.id,
                        command_text=freq_cmd.render(params),
                        params=params,
                        description="Tune the carrier frequency",
                    )
                )
                rationale.append("tune the carrier based on the goal")

        if any(token in goal for token in ("trace", "log", "日志", "采集", "capture", "sweep", "measure", "power", "功率")):
            trace_cmd = self._best_match("trace") or self._best_match("日志") or self._best_match("sweep") or self._best_match("collect")
            if trace_cmd:
                params = self._guess_trace_params(request.goal)
                steps.append(
                    GeneratedFlowStep(
                        device_id=request.device_id or target_device,
                        command_id=trace_cmd.id,
                        command_text=trace_cmd.render(params),
                        params=params,
                        description="Capture validation evidence",
                    )
                )
                rationale.append("collect a verification trace")

        if not steps and self.catalog:
            fallback = self.catalog[0]
            steps.append(
                GeneratedFlowStep(
                    device_id=target_device,
                    command_id=fallback.id,
                    command_text=fallback.render(),
                    description=f"Run {fallback.name}",
                )
            )
            rationale.append("fallback to the first available command")

        return GenerateFlowResponse(
            provider=self.provider,
            mode="rules",
            flow_name=self._flow_name_from_goal(request.goal),
            rationale="; ".join(rationale) or "Use the command catalog to draft a minimal smoke flow",
            estimated_duration=max(30, len(steps) * 20),
            steps=steps,
            tool_trace=tool_trace,
        )

    def nl_to_command(self, request: NLToCommandRequest) -> NLToCommandResponse:
        tool_trace = [{"tool": "match_intent", "input": model_to_dict(request)}]
        if self._can_use_remote():
            return self._remote_nl_to_command(request)

        scored = search_catalog(self.catalog, request.query, request.device_type.value if request.device_type else None)
        best = scored[0]["command"] if scored else None
        fallback = self.catalog[0] if self.catalog else CommandDefinition(id="echo", name="Echo", command="echo {text}")
        intent = self._infer_intent(request.query)
        if best:
            command = CommandDefinition(**best)
        elif intent == "set_frequency":
            command = self._best_match("frequency") or self._best_match("载频") or fallback
        elif intent == "check_status":
            command = self._best_match("status") or self._best_match("状态") or fallback
        elif intent == "capture_trace":
            command = self._best_match("trace") or self._best_match("日志") or fallback
        else:
            command = fallback

        params = self._guess_params(request.query, command)
        confidence = 0.84 if scored else 0.46
        return NLToCommandResponse(
            provider=self.provider,
            mode="rules",
            intent=intent,
            confidence=confidence,
            command_id=command.id,
            command_text=command.render(params),
            params=params,
            tool_trace=tool_trace,
        )

    def recommend(self, request: RecommendRequest) -> RecommendResponse:
        tool_trace = [{"tool": "recommend_next", "input": model_to_dict(request)}]
        if self._can_use_remote():
            return self._remote_recommend(request)

        recommendations: list[RecommendItem] = []
        state_text = json.dumps(request.current_state, ensure_ascii=False).lower()
        if any(token in state_text for token in ("disconnect", "down", "error", "failed")):
            cmd = self._best_match("status")
            if cmd:
                recommendations.append(
                    RecommendItem(
                        command_id=cmd.id,
                        command_text=cmd.render(),
                        reason="A status check is the safest next step after a failure signal",
                        confidence=0.79,
                    )
                )
        else:
            for item in self.catalog[:3]:
                recommendations.append(
                    RecommendItem(
                        command_id=item.id,
                        command_text=item.render(),
                        reason=f"General follow-up: {item.name}",
                        confidence=0.55,
                    )
                )

        return RecommendResponse(provider=self.provider, mode="rules", recommendations=recommendations, tool_trace=tool_trace)

    def run_agent(self, request: AgentRunRequest) -> AgentRunResponse:
        prompt = request.prompt.lower()
        tool_trace = [{"tool": "intent_router", "input": model_to_dict(request)}]
        if any(token in prompt for token in ("故障", "error", "diagnose", "原因", "为什么")):
            diagnosis = self.diagnose(
                DiagnoseRequest(
                    device_id=request.device_id,
                    device_type=request.device_type,
                    command=request.context.get("command"),
                    error=request.prompt,
                    response=request.context.get("response"),
                    context=request.context,
                )
            )
            tool_trace.append({"tool": "diagnose", "output": model_to_dict(diagnosis)})
            return AgentRunResponse(
                provider=self.provider,
                mode="rules",
                intent="diagnose",
                final_answer=f"Likely cause: {diagnosis.likely_cause}. Suggested fixes: {', '.join(diagnosis.suggested_fixes)}",
                tool_trace=tool_trace,
                confidence=diagnosis.confidence,
            )

        if any(token in prompt for token in ("流程", "flow", "generate", "计划", "测试")):
            flow = self.generate_flow(
                GenerateFlowRequest(
                    goal=request.prompt,
                    device_type=request.device_type,
                    device_id=request.device_id,
                    context=request.context,
                ),
                default_device_id=request.device_id,
            )
            tool_trace.append({"tool": "generate_flow", "output": model_to_dict(flow)})
            return AgentRunResponse(
                provider=self.provider,
                mode="rules",
                intent="generate_flow",
                final_answer=f"Generated {len(flow.steps)} step(s) for {flow.flow_name}.",
                tool_trace=tool_trace,
                confidence=0.76,
            )

        command = self.nl_to_command(
            NLToCommandRequest(
                query=request.prompt,
                device_type=request.device_type,
                device_id=request.device_id,
                context=request.context,
            )
        )
        tool_trace.append({"tool": "nl_to_command", "output": model_to_dict(command)})
        return AgentRunResponse(
            provider=self.provider,
            mode="rules",
            intent="nl_to_command",
            final_answer=f"Mapped to `{command.command_text}` with intent `{command.intent}`.",
            tool_trace=tool_trace,
            confidence=command.confidence,
        )

    def _best_match(self, keyword: str) -> CommandDefinition | None:
        lowered = keyword.lower()
        for item in self.catalog:
            haystack = " ".join([item.id, item.name, item.command, item.description, item.doc, item.category]).lower()
            if lowered in haystack:
                return item
        return None

    def _guess_params(self, query: str, command: CommandDefinition) -> dict[str, Any]:
        params = {key: spec.default for key, spec in command.params.items()}
        text = query.lower()
        if "text" in params:
            params["text"] = query
        if "seconds" in params:
            match = re.search(r"(\d+)\s*(?:s|sec|second|秒)", text)
            if match:
                params["seconds"] = int(match.group(1))
        if "frequency" in params:
            match = re.search(r"(\d+(?:\.\d+)?)\s*(ghz|mhz)?", text)
            if match:
                value = float(match.group(1))
                if match.group(2) == "ghz":
                    value = value * 1000
                params["frequency"] = int(value)
        if "start" in params and "stop" in params:
            params["start"] = params.get("start") or 0
            params["stop"] = params.get("stop") or 10
        return params

    def _guess_frequency_params(self, goal: str) -> dict[str, Any]:
        match = re.search(r"(\d+(?:\.\d+)?)\s*(ghz|mhz)?", goal.lower())
        if not match:
            return {"frequency": 3500}
        value = float(match.group(1))
        if match.group(2) == "ghz":
            value *= 1000
        return {"frequency": int(value)}

    def _guess_trace_params(self, goal: str) -> dict[str, Any]:
        match = re.search(r"(\d+)\s*(s|sec|second|秒)", goal.lower())
        return {"seconds": int(match.group(1)) if match else 5}

    def _flow_name_from_goal(self, goal: str) -> str:
        short = re.sub(r"\s+", " ", goal.strip())[:24]
        return f"AI Flow - {short}" if short else "AI Generated Flow"

    def _infer_intent(self, query: str) -> str:
        text = query.lower()
        if any(token in text for token in ("频率", "载频", "frequency", "tune", "set")):
            return "set_frequency"
        if any(token in text for token in ("状态", "status", "health")):
            return "check_status"
        if any(token in text for token in ("trace", "日志", "采集", "log", "capture")):
            return "capture_trace"
        return "general_command"

    def _can_use_remote(self) -> bool:
        return self.provider == "openai" and bool(self.api_key)

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}

    def _remote_diagnose(self, request: DiagnoseRequest) -> DiagnoseResponse:
        payload = self._remote_prompt(
            "You are an OTA test platform assistant. Return JSON with severity, likely_cause, suggested_fixes, confidence.",
            model_to_dict(request),
        )
        return DiagnoseResponse(
            provider=self.provider,
            mode="openai",
            severity=str(payload.get("severity", "medium")),
            likely_cause=str(payload.get("likely_cause", "Unknown")),
            suggested_fixes=list(payload.get("suggested_fixes", [])),
            confidence=float(payload.get("confidence", 0.7)),
            tool_trace=[{"tool": "openai.responses", "status": "ok"}],
        )

    def _remote_generate_flow(self, request: GenerateFlowRequest) -> GenerateFlowResponse:
        grounded_input = {
            "request": model_to_dict(request),
            "available_commands": [
                {
                    "command_id": command.id,
                    "description": command.description or command.doc[:300],
                    "params": {
                        name: model_to_dict(spec)
                        for name, spec in command.params.items()
                    },
                    "risk": command.metadata.get("risk", "low"),
                }
                for command in self.catalog
            ],
            "constraints": {
                "max_steps": 8,
                "allowed_fields": ["device_id", "command_id", "params", "description"],
                "raw_command_text_forbidden": True,
            },
        }
        payload = self._remote_prompt(
            "Generate a grounded OTA test plan. Use only command_id values from available_commands. "
            "Return JSON with flow_name, rationale, estimated_duration and steps. "
            "Each step must contain device_id, command_id, params, description and command_text set to an empty string.",
            grounded_input,
        )
        steps = [GeneratedFlowStep(**step) for step in payload.get("steps", [])]
        return GenerateFlowResponse(
            provider=self.provider,
            mode="openai",
            flow_name=str(payload.get("flow_name", self._flow_name_from_goal(request.goal))),
            rationale=str(payload.get("rationale", "Generated by OpenAI")),
            estimated_duration=int(payload.get("estimated_duration", 60)),
            steps=steps,
            tool_trace=[{"tool": "openai.responses", "status": "ok"}],
        )

    def _remote_nl_to_command(self, request: NLToCommandRequest) -> NLToCommandResponse:
        payload = self._remote_prompt(
            "Map the user query to one OTA command. Return JSON with intent, confidence, command_id, command_text, params.",
            model_to_dict(request),
        )
        return NLToCommandResponse(
            provider=self.provider,
            mode="openai",
            intent=str(payload.get("intent", "general_command")),
            confidence=float(payload.get("confidence", 0.7)),
            command_id=payload.get("command_id"),
            command_text=str(payload.get("command_text", request.query)),
            params=dict(payload.get("params", {})),
            tool_trace=[{"tool": "openai.responses", "status": "ok"}],
        )

    def _remote_recommend(self, request: RecommendRequest) -> RecommendResponse:
        payload = self._remote_prompt(
            "Recommend the next best OTA command. Return JSON with recommendations.",
            model_to_dict(request),
        )
        recommendations = [RecommendItem(**item) for item in payload.get("recommendations", [])]
        return RecommendResponse(provider=self.provider, mode="openai", recommendations=recommendations, tool_trace=[{"tool": "openai.responses", "status": "ok"}])

    def _remote_prompt(self, instruction: str, payload: dict[str, Any]) -> dict[str, Any]:
        response = requests.post(
            f"{self.base_url}/responses",
            headers=self._headers(),
            json={
                "model": self.model,
                "input": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
                "response_format": {"type": "json_object"},
            },
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        text = ""
        if isinstance(data, dict):
            for item in data.get("output", []):
                for content in item.get("content", []):
                    if content.get("type") == "output_text":
                        text += content.get("text", "")
        if not text and isinstance(data, dict):
            text = json.dumps(data)
        try:
            return json.loads(text)
        except Exception:
            return {"raw": text}
