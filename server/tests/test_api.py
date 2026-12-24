from fastapi.testclient import TestClient

from server.main import app


client = TestClient(app)


def test_health_endpoint_returns_ok() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_root_endpoint_exposes_service_metadata() -> None:
    response = client.get("/")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "party-kit-api"
    assert body["health"] == "/health"


def test_websocket_heartbeat_acknowledges_sequence() -> None:
    with client.websocket_connect("/ws") as websocket:
        websocket.send_json(
            {
                "type": "heartbeat",
                "seq": 7,
                "payload": {},
                "ts": 1766563200000,
            }
        )
        response = websocket.receive_json()

    assert response["type"] == "heartbeat.ack"
    assert response["seq"] == 7
    assert response["payload"] == {"ok": True}
    assert isinstance(response["ts"], int)


def test_websocket_rejects_unknown_message_type() -> None:
    with client.websocket_connect("/ws") as websocket:
        websocket.send_json({"type": "unknown.type", "seq": 8, "payload": {}})
        response = websocket.receive_json()

    assert response["type"] == "error"
    assert response["seq"] == 8
    assert response["payload"]["code"] == "UNSUPPORTED_MESSAGE"
