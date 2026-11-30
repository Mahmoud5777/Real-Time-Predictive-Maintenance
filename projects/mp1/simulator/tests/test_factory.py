import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src.contract import MACHINE_IDS
from src.factory_app import Factory, MachineControls, app, make_reading


@pytest.mark.parametrize("machine_id", MACHINE_IDS)
def test_factory_uses_mp1_profiles_and_contract(machine_id):
    normal = make_reading(machine_id, MachineControls())
    loaded = make_reading(machine_id, MachineControls(load=120))
    assert normal.machine_id == machine_id
    assert loaded.temperature > normal.temperature
    assert loaded.current > normal.current
    assert normal.message_id != loaded.message_id


class Broker:
    connected = True
    confirmed = True

    def __init__(self):
        self.sent = []

    def is_connected(self):
        return self.connected

    def publish(self, topic, payload, qos):
        self.sent.append((topic, json.loads(payload), qos))
        return SimpleNamespace(
            rc=0,
            wait_for_publish=lambda timeout: None,
            is_published=lambda: self.confirmed,
        )


@pytest.fixture
def workshop(monkeypatch):
    broker = Broker()
    factory = Factory(broker)
    monkeypatch.setattr(app.state, "factory", factory, raising=False)
    return TestClient(app, base_url="http://127.0.0.1"), broker


def test_publish_is_confirmed_and_scoped_to_the_selected_machine(workshop):
    client, broker = workshop
    response = client.put("/api/factory/machines/M10", json={
        "load": 103,
        "state": "FAULT",
        "temperature": 91.4,
        "pressure": 7.31,
    })
    assert response.status_code == 200
    reading = response.json()["reading"]
    topic, payload, qos = broker.sent[0]
    assert (topic, qos) == ("fog/C/sensor/M10", 1)
    assert reading["message_id"] == payload["message_id"]
    assert (payload["state"], payload["temperature"], payload["pressure"]) == ("FAULT", 91.4, 7.31)
    machines = client.get("/api/factory").json()["machines"]
    assert len(machines) == 12
    assert all(machine["reading"] is None for machine in machines if machine["id"] != "M10")


def test_invalid_and_unacknowledged_updates_leave_controls_unchanged(workshop):
    client, broker = workshop
    assert client.put("/api/factory/machines/M99", json={"temperature": 91.4}).status_code == 404
    assert client.put("/api/factory/machines/M01", json={"temperature": 501}).status_code == 422
    assert client.put("/api/factory/machines/M01", json={"zone": "B"}).status_code == 422
    assert broker.sent == []
    broker.confirmed = False
    assert client.put("/api/factory/machines/M01", json={"load": 120}).status_code == 503
    before = client.get("/api/factory").json()["machines"][0]
    assert before["controls"]["load"] == 75
    assert before["reading"] is None
    broker.connected = False
    assert client.put("/api/factory/stream", json={"enabled": True}).status_code == 503
    assert client.put("/api/factory/stream", json={"enabled": False}).json() == {"streaming": False}


def test_live_cycle_changes_unset_sensors_and_keeps_overrides():
    controls = MachineControls(load=75, temperature=91.4)
    start = make_reading("M01", controls, elapsed=0)
    later = make_reading("M01", controls, elapsed=6)
    assert start.temperature == later.temperature == 91.4
    assert start.current < later.current
    assert start.speed > later.speed
    assert start.message_id != later.message_id


def test_load_cycle_does_not_turn_a_stopped_machine():
    stopped = make_reading("M03", MachineControls(state="STOPPED"), elapsed=12)
    assert (stopped.speed, stopped.current, stopped.pressure) == (0, 0, 0)
