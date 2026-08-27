from __future__ import annotations

from typing import Any

import requests


class PlatformClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8000") -> None:
        self.base_url = base_url.rstrip("/")

    def get(self, path: str, **kwargs: Any) -> requests.Response:
        return requests.get(f"{self.base_url}{path}", timeout=15, **kwargs)

    def post(self, path: str, **kwargs: Any) -> requests.Response:
        return requests.post(f"{self.base_url}{path}", timeout=30, **kwargs)

    def overview(self) -> dict[str, Any]:
        return self.get("/api/overview").json()

    def commands(self) -> list[dict[str, Any]]:
        return self.get("/api/commands").json()

    def devices(self) -> list[dict[str, Any]]:
        return self.get("/api/devices").json()

    def flows(self) -> list[dict[str, Any]]:
        return self.get("/api/flows").json()

    def executions(self) -> list[dict[str, Any]]:
        return self.get("/api/executions").json()

    def ai(self, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        response = self.post(f"/api/ai/{endpoint}", json=payload)
        response.raise_for_status()
        return response.json()

    def create_device(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/devices", json=payload).json()

    def create_flow(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self.post("/api/flows", json=payload).json()

    def add_step(self, flow_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return self.post(f"/api/flows/{flow_id}/steps", json=payload).json()

    def execute_flow(self, flow_id: str) -> dict[str, Any]:
        response = self.post(f"/api/flows/{flow_id}/execute")
        response.raise_for_status()
        return response.json()


