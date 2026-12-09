from __future__ import annotations

import time

from fastapi.testclient import TestClient

from app.main import app
from tests.helpers import GOAL, OFFER_TEXT


def test_full_run_through_the_api(db):
    with TestClient(app) as client:
        created = client.post("/runs", json={"goal": GOAL})
        assert created.status_code == 200, created.text
        run_id = created.json()["run"]["id"]

        uploaded = client.post(
            f"/runs/{run_id}/files",
            files={"file": ("offer.txt", OFFER_TEXT.encode(), "text/plain")},
        )
        assert uploaded.status_code == 200, uploaded.text

        plan = client.get(f"/runs/{run_id}/plan").json()
        capabilities = [task["capability"] for task in plan["tasks"]]
        assert "message.send" in capabilities

        approved = client.post(f"/runs/{run_id}/plan/approve", json={})
        assert approved.status_code == 200, approved.text

        data: dict = {}
        handled: set[int] = set()
        deadline = time.time() + 40
        while time.time() < deadline:
            data = client.get(f"/runs/{run_id}").json()
            for approval in data["approvals"]:
                if approval["decision"] == "pending" and approval["id"] not in handled:
                    handled.add(approval["id"])
                    decided = client.post(
                        f"/approvals/{approval['id']}", json={"decision": "approved"}
                    )
                    assert decided.status_code == 200, decided.text
            if data["run"]["status"] in ("completed", "blocked", "failed", "cancelled"):
                break
            time.sleep(0.2)

        assert data["run"]["status"] == "completed", data["run"]
        task_statuses = {task["status"] for task in data["tasks"]}
        assert task_statuses == {"passed"}
        assert data["evidence"], "every task should have stored evidence"

        outbox = client.get(f"/runs/{run_id}/outbox").json()
        assert outbox and outbox[0]["to_addr"] == "ananya.sharma@example.edu"

        csv_export = client.get("/audit", params={"run_id": run_id, "format": "csv"})
        assert csv_export.status_code == 200
        assert "task.passed" in csv_export.text

        metrics = client.get("/metrics").json()["summary"]
        assert metrics["runs_completed"] == 1
        assert metrics["permission_compliance"] == 1.0

        agents = client.get("/agents").json()
        assert any(agent["name"] == "verifier" for agent in agents)

        settings = client.get("/settings").json()
        assert "retry_limit" in settings["values"]
