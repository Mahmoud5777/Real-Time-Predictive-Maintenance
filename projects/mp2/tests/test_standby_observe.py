"""Le processeur memorise les mesures des autres zones sans rien publier ni creer de tache."""
from fog_nodes.common.processor import TaskProcessor
from fog_nodes.common.queue_manager import QueueManager
from fog_nodes.fog_a.config import config

FULL = {"machine_id": "M05", "zone": "B", "timestamp": "2026-12-01T10:00:00Z", "temperature": 65.0,
        "vibration": 2.0, "speed": 1480.0, "current": 12.0, "pressure": 5.0, "power": 8.0,
        "frequency": 50.0, "state": "RUNNING"}


class Recorder:
    def __init__(self):
        self.observed = []

    def observe(self, payload):
        self.observed.append(payload["machine_id"])

    def predict(self, payload):                       # ne doit jamais etre appele
        raise AssertionError("observe_sensor ne doit pas scorer")


class FakeMqtt:
    def __init__(self):
        self.published = []

    def publish(self, *args, **kwargs):
        self.published.append(args)


def make(predictor):
    mqtt = FakeMqtt()
    return TaskProcessor(QueueManager(config), config, mqtt_client=mqtt, predictor=predictor), mqtt


def test_observe_sensor_forwards_full_records_only():
    rec = Recorder()
    processor, mqtt = make(rec)
    processor.observe_sensor(FULL)
    processor.observe_sensor({"machine_id": "M06", "temperature": 70.0})        # incomplet : ignore
    assert rec.observed == ["M05"]
    assert mqtt.published == []                                                 # rien n'est publie


def test_observe_sensor_never_raises():
    class Broken:
        def observe(self, payload):
            raise RuntimeError("boom")

    processor, _ = make(Broken())
    processor.observe_sensor(FULL)                                              # ne leve pas


def test_predictor_without_observe_is_tolerated():
    class NoObserve:
        def predict(self, payload):
            return {}

    processor, _ = make(NoObserve())
    processor.observe_sensor(FULL)
