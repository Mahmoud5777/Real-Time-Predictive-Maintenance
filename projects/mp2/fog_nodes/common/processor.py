from datetime import datetime, timezone
import logging
from typing import Any

from shared.models import TaskRequest, TaskEvent, TaskStatus
from shared.metrics import metrics
from mqtt.mp3_adapter import MP3ContractError, MP3MQTTAdapter

from .queue_manager import QueueManager
from .alert_episodes import AlertEpisodeTracker
from .mp1_inference import MP1Predictor

logger = logging.getLogger(__name__)


class TaskProcessor:
    """Execute tasks on a Fog node and publish their lifecycle events.

    Complete industrial sensor payloads are evaluated by the trained MP1 model.
    A clearly-labelled rule-based fallback is retained for legacy/manual tasks
    that do not contain the full MP1 feature contract.
    """

    ML_REQUIRED_FIELDS = {
        "machine_id", "timestamp", "temperature", "vibration", "speed", "current"
    }

    def __init__(self, queue_manager: QueueManager, config, mqtt_client=None,
                 predictor=None, alert_tracker=None):
        self.queue_manager = queue_manager
        self.config = config
        self.mqtt_client = mqtt_client
        self.mp3_adapter = MP3MQTTAdapter(mqtt_client) if mqtt_client is not None else None
        # Lazy initialization prevents ML dependencies from being required for
        # non-prediction tasks and keeps the three Fog nodes independently stateful.
        self._predictor = predictor
        # Une seule alerte par episode de panne (voir alert_episodes.py).
        self._alert_tracker = alert_tracker or AlertEpisodeTracker.from_env()

    def _get_predictor(self):
        if self._predictor is None:
            self._predictor = MP1Predictor()
            logger.info("Initialized MP1 ML predictor on %s", self.config.fog_id)
        return self._predictor

    def _publish_task_event(self, event: TaskEvent) -> None:
        if self.mqtt_client is None:
            return
        topic = f"fog/{self.config.fog_id}/tasks/events"
        self.mqtt_client.publish(topic, event.model_dump(mode="json"))
        try:
            self.mp3_adapter.publish_task_event(event)
        except MP3ContractError as exc:
            logger.warning("Task event not published to MP3: %s", exc)

    def publish_queued_task(self, task: TaskRequest) -> None:
        if self.mp3_adapter is None:
            return
        event = TaskEvent(
            task_id=task.task_id,
            task_type=task.task_type,
            source_fog=task.source_fog,
            destination_fog=self.config.fog_id,
            priority=task.priority,
            status=TaskStatus.PENDING,
            created_at=task.created_at,
            critical=task.critical,
        )
        try:
            self.mp3_adapter.publish_task_event(event, cloud_status="QUEUED")
        except MP3ContractError as exc:
            logger.warning("Queued task not published to MP3: %s", exc)

    def _detect_anomalies(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Legacy threshold detector, still used for explicit anomaly tasks."""
        if "temperature" not in payload and "vibration" not in payload:
            raise ValueError("Temperature or vibration data is required.")
        anomalies = []
        temperature = payload.get("temperature")
        vibration = payload.get("vibration")
        if temperature is not None:
            if not isinstance(temperature, (int, float)) or isinstance(temperature, bool):
                raise ValueError("Invalid temperature value.")
            if temperature > self.config.temperature_threshold:
                anomalies.append("HIGH_TEMPERATURE")
        if vibration is not None:
            if not isinstance(vibration, (int, float)) or isinstance(vibration, bool):
                raise ValueError("Invalid vibration value.")
            if vibration > self.config.vibration_threshold:
                anomalies.append("HIGH_VIBRATION")
        return {
            "anomaly_detected": bool(anomalies),
            "anomalies": anomalies,
            "temperature": temperature,
            "vibration": vibration,
        }

    @staticmethod
    def _risk_level(risk_score: float) -> str:
        if risk_score >= 0.8:
            return "HIGH"
        if risk_score >= 0.5:
            return "MEDIUM"
        return "LOW"

    def observe_sensor(self, payload: dict[str, Any]) -> None:
        """Garde au chaud l'historique ML d'une zone dont ce Fog n'est pas proprietaire.

        Ne publie rien et ne cree aucune tache : si ce Fog doit reprendre la zone, son modele
        dispose deja de l'historique et n'est pas aveugle pendant le prechauffage.
        """
        if not self.ML_REQUIRED_FIELDS.issubset(payload):
            return
        try:
            observe = getattr(self._get_predictor(), "observe", None)
            if observe is not None:
                observe(payload)
        except Exception as exc:                                  # jamais bloquant
            logger.debug("Standby observe ignored: %s", exc)

    def _predict_failure(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Use MP1 ML for full sensor records; label legacy fallback explicitly."""
        if self.ML_REQUIRED_FIELDS.issubset(payload):
            prediction = self._get_predictor().predict(payload)
            anomalies = (
                [prediction["predicted_fault"]]
                if prediction["anomaly"] and prediction["predicted_fault"] != "NONE"
                else []
            )
            return {
                **prediction,
                "risk_level": self._risk_level(float(prediction["risk_score"])),
                "anomaly_count": len(anomalies),
                "anomalies": anomalies,
                "anomaly_detected": bool(prediction["anomaly"]),
                "method": "MP1_ML",
            }

        # Backward compatibility for manually submitted, incomplete FAILURE_PREDICTION
        # tasks. The real MP1 simulator always sends the full contract and uses ML.
        detection = self._detect_anomalies(payload)
        anomaly_count = len(detection["anomalies"])
        risk_level = "LOW" if anomaly_count == 0 else "MEDIUM" if anomaly_count == 1 else "HIGH"
        risk_score = {"LOW": 0.25, "MEDIUM": 0.55, "HIGH": 0.85}[risk_level]
        predicted_fault = (
            "BEARING_WEAR" if "HIGH_VIBRATION" in detection["anomalies"]
            else "OVERHEATING" if "HIGH_TEMPERATURE" in detection["anomalies"]
            else "NONE"
        )
        return {
            "risk_level": risk_level,
            "risk_score": risk_score,
            "anomaly_count": anomaly_count,
            "anomalies": detection["anomalies"],
            "anomaly_detected": bool(detection["anomalies"]),
            "predicted_fault": predicted_fault,
            "severity": {"LOW": "NORMAL", "MEDIUM": "WARNING", "HIGH": "CRITICAL"}[risk_level],
            "model_version": "mp2-rule-fallback-v1",
            "method": "RULE_BASED_FALLBACK",
        }

    def _preprocess_data(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not payload:
            raise ValueError("The payload cannot be empty.")
        return {"received_fields": list(payload.keys()), "field_count": len(payload), "data_ready": True}

    def execute(self, task: TaskRequest) -> dict[str, Any]:
        task_type = task.task_type.upper()
        if task_type == "ANOMALY_DETECTION":
            return self._detect_anomalies(task.payload)
        if task_type == "FAILURE_PREDICTION":
            return self._predict_failure(task.payload)
        if task_type == "DATA_PREPROCESSING":
            return self._preprocess_data(task.payload)
        raise ValueError(f"Unsupported task type: {task_type}")

    async def process_next(self) -> TaskEvent:
        task = await self.queue_manager.get_task()
        started_at = datetime.now(timezone.utc)
        queue_wait_ms = max((started_at - task.created_at).total_seconds() * 1000, 0)
        running_event = TaskEvent(
            task_id=task.task_id, task_type=task.task_type,
            source_fog=task.source_fog, destination_fog=self.config.fog_id,
            priority=task.priority, status=TaskStatus.RUNNING,
            created_at=task.created_at, started_at=started_at,
            queue_wait_ms=queue_wait_ms, critical=task.critical,
        )
        self._publish_task_event(running_event)

        try:
            result = self.execute(task)
            status = TaskStatus.COMPLETED
        except Exception as error:
            logger.exception("Task %s failed on %s", task.task_id, self.config.fog_id)
            result = {"error": str(error)}
            status = TaskStatus.FAILED
        finally:
            self.queue_manager.task_done(task.task_id)

        completed_at = datetime.now(timezone.utc)
        processing_time_ms = max((completed_at - started_at).total_seconds() * 1000, 0)
        end_to_end_ms = max((completed_at - task.created_at).total_seconds() * 1000, 0)
        final_event = TaskEvent(
            task_id=task.task_id, task_type=task.task_type,
            source_fog=task.source_fog, destination_fog=self.config.fog_id,
            priority=task.priority, status=status, created_at=task.created_at,
            started_at=started_at, queue_wait_ms=queue_wait_ms,
            processing_time_ms=processing_time_ms, completed_at=completed_at,
            result=result, critical=task.critical,
            reason=result.get("error") if isinstance(result, dict) else None,
        )

        if task.task_type.upper() == "FAILURE_PREDICTION" and status is TaskStatus.COMPLETED:
            machine_id = task.machine_id or task.payload.get("machine_id")
            timestamp_value = task.payload.get("timestamp")
            try:
                timestamp = datetime.fromisoformat(str(timestamp_value).replace("Z", "+00:00"))
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                timestamp = started_at

            if machine_id and self.mp3_adapter is not None:
                risk_score = float(result.get("risk_score", 0.0))
                anomaly = bool(result.get("anomaly", result.get("anomaly_detected", False)))
                predicted_fault = result.get("predicted_fault", "NONE")
                severity = result.get("severity") or {
                    "LOW": "NORMAL", "MEDIUM": "WARNING", "HIGH": "CRITICAL"
                }.get(result.get("risk_level"), "NORMAL")
                model_version = result.get("model_version", "mp2-rule-fallback-v1")
                try:
                    self.mp3_adapter.publish_prediction(
                        machine_id=machine_id, fog_id=self.config.fog_id,
                        timestamp=timestamp, risk_score=risk_score,
                        anomaly=anomaly, predicted_fault=predicted_fault,
                        severity=severity, model_version=model_version,
                    )
                    if self._alert_tracker.should_alert(machine_id, anomaly, severity):
                        self.mp3_adapter.publish_alert(
                            machine_id=machine_id, fog_id=self.config.fog_id,
                            timestamp=timestamp,
                            alert_type="PREDICTED_FAILURE" if severity == "CRITICAL" else "ANOMALY_DETECTED",
                            severity=severity,
                            message="; ".join(result.get("anomalies", [predicted_fault])),
                            recommended_action="Inspect the affected machine and sensor readings.",
                        )
                except MP3ContractError as exc:
                    logger.warning("Prediction or alert not published to MP3: %s", exc)

        metrics.record_task_completion(
            fog_id=self.config.fog_id, task_type=task.task_type.upper(),
            status=status.value, queue_wait_ms=queue_wait_ms,
            processing_time_ms=processing_time_ms, end_to_end_ms=end_to_end_ms,
        )
        self._publish_task_event(final_event)
        return final_event
