from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from ota_platform.app import create_app


def test_agent_api_runs_approval_and_execution(tmp_path) -> None:
    app = create_app(agent_database=str(tmp_path / "api-agent.db"))
    client = TestClient(app)

    created = client.post(
        "/api/agent/runs",
        json={"goal": "检查 OTA 状态", "device_id": "aau-mock-1"},
    )
    assert created.status_code == 201
    run = created.json()
    assert run["status"] == "pending_approval"

    approved = client.post(
        f"/api/agent/runs/{run['id']}/approve",
        json={
            "plan_digest": run["plan"]["digest"],
            "approved_by": "interviewer",
        },
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    completed = client.post(
        f"/api/agent/runs/{run['id']}/execute",
        json={"plan_digest": run["plan"]["digest"]},
    )
    assert completed.status_code == 200
    assert completed.json()["status"] == "succeeded"

    fetched = client.get(f"/api/agent/runs/{run['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["execution_id"]


def test_devices_api_redacts_password(tmp_path) -> None:
    app = create_app(agent_database=str(tmp_path / "api-agent.db"))
    client = TestClient(app)

    response = client.get("/api/devices")

    assert response.status_code == 200
    assert response.json()
    assert all("password" not in device for device in response.json())


def test_agent_api_rejects_stale_approval(tmp_path) -> None:
    app = create_app(agent_database=str(tmp_path / "api-agent.db"))
    client = TestClient(app)
    run = client.post(
        "/api/agent/runs",
        json={"goal": "检查 OTA 状态", "device_id": "aau-mock-1"},
    ).json()

    response = client.post(
        f"/api/agent/runs/{run['id']}/approve",
        json={"plan_digest": "stale", "approved_by": "interviewer"},
    )

    assert response.status_code == 409


def test_default_api_rejects_non_mock_devices(tmp_path) -> None:
    app = create_app(agent_database=str(tmp_path / "api-agent.db"))
    client = TestClient(app)

    response = client.post(
        "/api/devices",
        json={
            "name": "Production AAU",
            "device_type": "AAU",
            "connection_type": "ssh",
            "host": "192.0.2.1",
            "port": 22,
        },
    )

    assert response.status_code == 403
    assert "Mock Lab" in response.json()["detail"]


def test_default_api_disables_runtime_catalog_import(tmp_path) -> None:
    app = create_app(agent_database=str(tmp_path / "api-agent.db"))
    client = TestClient(app)

    response = client.post(
        "/api/commands/import/yaml",
        json={"yaml_text": "id: unsafe\nname: Unsafe\ncommand: reboot"},
    )

    assert response.status_code == 403


def test_agent_api_can_reject_current_plan(tmp_path) -> None:
    app = create_app(agent_database=str(tmp_path / "api-agent.db"))
    with TestClient(app) as client:
        run = client.post(
            "/api/agent/runs",
            json={"goal": "检查 OTA 状态", "device_id": "aau-mock-1"},
        ).json()
        response = client.post(
            f"/api/agent/runs/{run['id']}/reject",
            json={
                "plan_digest": run["plan"]["digest"],
                "approved_by": "interviewer",
            },
        )

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"


def test_reorder_api_maps_invalid_permutation_to_validation_error(tmp_path) -> None:
    app = create_app(agent_database=str(tmp_path / "api-agent.db"))
    with TestClient(app) as client:
        response = client.post(
            "/api/flows/smoke-flow/reorder",
            json={"step_ids": ["step-status"]},
        )

    assert response.status_code == 422


def test_app_lifespan_closes_agent_repository(tmp_path) -> None:
    app = create_app(agent_database=str(tmp_path / "api-agent.db"))
    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200

    with pytest.raises(Exception, match="closed database"):
        app.state.agent_repository.list()
