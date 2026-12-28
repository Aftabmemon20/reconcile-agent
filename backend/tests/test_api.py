"""Tests for FastAPI endpoints and SQLite review actions (Phase 7)."""

from decimal import Decimal

from fastapi.testclient import TestClient

from main import create_app, init_db


def test_api_health_queue_invoice_decision_and_eval(tmp_path):
    db_path = tmp_path / "test_reviews.db"
    init_db(db_path)
    app = create_app(db_path=db_path)
    client = TestClient(app)

    # /health
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"
    assert r_health.json()["llm_calls_enabled"] is False

    # /queue sorted by money_at_risk descending
    r_queue = client.get("/queue")
    assert r_queue.status_code == 200
    items = r_queue.json()["items"]
    assert len(items) >= 18
    risks = [Decimal(x["money_at_risk"]) for x in items]
    assert risks == sorted(risks, reverse=True)

    # /invoice/{id}
    r_inv = client.get("/invoice/INV-DEV-001")
    assert r_inv.status_code == 200
    body = r_inv.json()
    assert body["invoice"]["id"] == "INV-DEV-001"
    assert body["decision"]["decision"] == "WAIT_SECOND_GRN"
    assert len(body["grns"]) == 1

    # /decision -> writes to SQLite and shows up in history & queue
    r_post = client.post(
        "/decision",
        json={
            "invoice_id": "INV-DEV-001",
            "action": "wait_for_grn",
            "reviewer_note": "Confirmed 12 units on second truck",
        },
    )
    assert r_post.status_code == 200
    assert r_post.json()["action"] == "wait_for_grn"

    r_inv_after = client.get("/invoice/INV-DEV-001")
    assert len(r_inv_after.json()["review_history"]) == 1
    assert r_inv_after.json()["review_history"][0]["reviewer_note"] == "Confirmed 12 units on second truck"

    # /eval
    r_eval = client.get("/eval")
    assert r_eval.status_code == 200
    assert r_eval.json()["synthetic_data"] is True
    assert "v2" in r_eval.json()

    # 404 on unknown invoice
    assert client.get("/invoice/NO-SUCH-INV").status_code == 404
