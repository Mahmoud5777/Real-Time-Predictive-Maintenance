"""Une panne = une alerte (et non une alerte par echantillon anormal)."""
import asyncio
import uuid

from fog_nodes.common.alert_episodes import AlertEpisodeTracker
from fog_nodes.common.processor import TaskProcessor
from fog_nodes.common.queue_manager import QueueManager
from fog_nodes.fog_a.config import config
from shared.models import TaskPriority, TaskRequest


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def count_alerts(tracker, samples, machine="M01"):
    """samples: liste de (anomaly, severity) ; retourne le nombre d'alertes emises."""
    return sum(tracker.should_alert(machine, a, s) for a, s in samples)


def test_long_fault_produces_a_single_alert():
    tracker = AlertEpisodeTracker(renotify_seconds=0)
    # 50 minutes d'anomalie a 1 Hz : l'ancien comportement donnait 3000 alertes
    assert count_alerts(tracker, [(True, "CRITICAL")] * 3000) == 1


def test_severity_escalation_raises_one_more_alert():
    tracker = AlertEpisodeTracker(renotify_seconds=0)
    samples = [(True, "WARNING")] * 100 + [(True, "CRITICAL")] * 100 + [(True, "WARNING")] * 50
    assert count_alerts(tracker, samples) == 2          # WARNING puis CRITICAL, pas de retour en arriere


def test_short_normal_gaps_do_not_split_the_episode():
    tracker = AlertEpisodeTracker(clear_samples=30, renotify_seconds=0)
    samples = ([(True, "CRITICAL")] * 40 + [(False, "NORMAL")] * 29) * 3 + [(True, "CRITICAL")]
    assert count_alerts(tracker, samples) == 1


def test_episode_closes_after_enough_normal_samples_then_new_fault_alerts_again():
    tracker = AlertEpisodeTracker(clear_samples=30, renotify_seconds=0)
    first = count_alerts(tracker, [(True, "WARNING")] * 10)
    assert tracker.open_episodes() == {"M01"}
    assert count_alerts(tracker, [(False, "NORMAL")] * 30) == 0
    assert tracker.open_episodes() == set()
    second = count_alerts(tracker, [(True, "WARNING")] * 10)
    assert (first, second) == (1, 1)


def test_machines_are_independent():
    tracker = AlertEpisodeTracker(renotify_seconds=0)
    assert tracker.should_alert("M01", True, "CRITICAL") is True
    assert tracker.should_alert("M02", True, "CRITICAL") is True
    assert tracker.should_alert("M01", True, "CRITICAL") is False
    assert tracker.should_alert("M02", True, "CRITICAL") is False


def test_optional_periodic_reminder():
    clock = FakeClock()
    tracker = AlertEpisodeTracker(renotify_seconds=900, clock=clock)
    assert tracker.should_alert("M01", True, "CRITICAL") is True
    clock.now += 899
    assert tracker.should_alert("M01", True, "CRITICAL") is False
    clock.now += 2
    assert tracker.should_alert("M01", True, "CRITICAL") is True      # rappel apres 900 s
    assert tracker.should_alert("M01", True, "CRITICAL") is False


def test_disabled_restores_previous_behaviour():
    tracker = AlertEpisodeTracker(enabled=False)
    assert count_alerts(tracker, [(True, "CRITICAL")] * 25 + [(False, "NORMAL")] * 5) == 25


def test_from_env(monkeypatch):
    monkeypatch.setenv("FOG_ALERT_DEDUP_ENABLED", "false")
    monkeypatch.setenv("FOG_ALERT_CLEAR_SAMPLES", "7")
    monkeypatch.setenv("FOG_ALERT_RENOTIFY_SECONDS", "not-a-number")
    tracker = AlertEpisodeTracker.from_env()
    assert (tracker.enabled, tracker.clear_samples, tracker.renotify_seconds) == (False, 7, 900.0)


class FakeMqtt:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload, qos=0, retain=False):
        self.published.append((topic, payload))

    def topics(self, suffix):
        return [p for t, p in self.published if t.endswith(suffix)]


class FakePredictor:
    """Panne continue : chaque echantillon est anormal et critique."""

    def predict(self, payload):
        return {
            "machine_id": payload["machine_id"], "risk_score": 0.95, "anomaly": True,
            "predicted_fault": "OVERHEATING", "severity": "CRITICAL",
            "model_version": "fake-model",
        }


def run_fault(n_samples, tracker):
    mqtt = FakeMqtt()

    async def scenario():
        queue = QueueManager(config)
        processor = TaskProcessor(queue, config, mqtt_client=mqtt,
                                  predictor=FakePredictor(), alert_tracker=tracker)
        for _ in range(n_samples):
            payload = {"machine_id": "M01", "timestamp": "2026-12-01T10:00:00Z",
                       "temperature": 95.0, "vibration": 6.0, "speed": 1480.0, "current": 12.0}
            queue.add_task(TaskRequest(task_id=str(uuid.uuid4()), task_type="FAILURE_PREDICTION",
                                       priority=TaskPriority.HIGH, payload=payload))
            await processor.process_next()

    asyncio.run(scenario())
    return mqtt


def test_processor_publishes_every_prediction_but_a_single_alert():
    mqtt = run_fault(120, AlertEpisodeTracker(renotify_seconds=0))
    assert len(mqtt.topics("/predictions")) == 120        # les predictions ne sont jamais filtrees
    alerts = mqtt.topics("/alerts")
    assert len(alerts) == 1
    assert alerts[0]["machine_id"] == "M01" and alerts[0]["severity"] == "CRITICAL"


def test_processor_with_dedup_disabled_keeps_one_alert_per_sample():
    mqtt = run_fault(20, AlertEpisodeTracker(enabled=False))
    assert len(mqtt.topics("/alerts")) == 20
