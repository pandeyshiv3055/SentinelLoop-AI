def test_ws_ping_pong(client):
    with client.websocket_connect("/ws/notifications") as ws:
        ws.send_text("ping")
        assert ws.receive_json() == {"type": "PONG"}


def test_ws_receives_alert_updated_on_review(client, make_alert):
    a = make_alert()
    with client.websocket_connect("/ws/notifications") as ws:
        r = client.post(f"/api/alerts/{a.id}/review", json={"decision": "DISAPPROVED", "manager_note": "x"})
        assert r.status_code == 200
        msg = ws.receive_json()
        assert msg["type"] == "ALERT_UPDATED"
        assert msg["alert"]["id"] == a.id
        assert msg["alert"]["status"] == "DISAPPROVED"
