import asyncio
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response

from shared.metrics import metrics

from shared.models import TaskPriority, TaskRequest, TaskStatus

from .config import config
from ..common.queue_manager import QueueManager
from ..common.processor import TaskProcessor
from ..common.monitor import ResourceMonitor
from mqtt.mqtt_client import MQTTClient
from ..common.takeover import ZoneTakeover
from mqtt.mp3_adapter import MP3ContractError, MP3MQTTAdapter


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)



# Initialize Fog components
queue_manager = QueueManager(config)

monitor = ResourceMonitor(config)

# Initialize MQTT client
mqtt_client = MQTTClient(
    client_id=config.fog_id,
    broker_host=os.getenv("MQTT_BROKER_HOST", "127.0.0.1"),
    broker_port=int(os.getenv("MQTT_BROKER_PORT", "1883")),
)

# Initialize task processor
processor = TaskProcessor(
    queue_manager=queue_manager,
    config=config,
    mqtt_client=mqtt_client,
)
mp3_adapter = MP3MQTTAdapter(mqtt_client)
# Reprise du flux capteurs d'une zone dont le Fog est tombe (voir common/takeover.py).
takeover = ZoneTakeover.from_env(config.zone)

# Store processed task events
task_history = []



async def task_worker():
    """Continuously retrieve and process tasks."""

    while True:
        event = await processor.process_next()
        task_history.append(event)


async def heartbeat_worker():
    """Periodically publish Fog B status through MQTT."""

    while True:
        status = await asyncio.to_thread(
            monitor.get_status,
            queued_tasks=queue_manager.get_queue_size()
        )

        payload = status.model_dump(mode="json")

        metrics.record_node_snapshot(
            fog_id=config.fog_id,
            cpu=payload.get("cpu_percent") or 0,
            ram=payload.get("ram_percent") or 0,
            queued_tasks=payload.get("queued_tasks") or 0,
        )

        payload["zone"] = config.zone
        payload["timestamp"] = datetime.now(timezone.utc).isoformat()

        topic = f"mp2/fog/{config.fog_id}/status"

        mqtt_client.publish(topic, payload)
        try:
            mp3_adapter.publish_heartbeat(
                status,
                zone=config.zone,
                active_tasks=queue_manager.get_active_task_count(),
            )
        except MP3ContractError as exc:
            logger.warning("Heartbeat not published to MP3: %s", exc)

        logger.info("MQTT heartbeat published: %s", topic)
        takeover.log_transitions(logger)

        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage Fog application lifecycle."""

    logger.info("Starting %s", config.fog_id)

    loop = asyncio.get_running_loop()
    dropped_samples = [0]

    def handle_sensor(payload: dict) -> None:
        if not takeover.should_process(payload.get("zone")):
            if takeover.keep_warm:
                # Fog de secours : garde l'historique ML de cette zone au chaud (sans rien publier).
                loop.call_soon_threadsafe(processor.observe_sensor, payload)
            return
        machine_id = payload.get("machine_id")
        if not isinstance(machine_id, str):
            return

        async def enqueue_prediction() -> None:
            timestamp_value = payload.get("timestamp")
            try:
                created_at = datetime.fromisoformat(
                    str(timestamp_value).replace("Z", "+00:00")
                )
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                created_at = datetime.now(timezone.utc)

            task = TaskRequest(
                task_id=str(uuid4()),
                task_type="FAILURE_PREDICTION",
                priority=TaskPriority.MEDIUM,
                payload=payload,
                source_fog=config.fog_id,
                machine_id=machine_id,
                created_at=created_at,
            )
            task.ensure_mp3_task_id()
            try:
                accepted = queue_manager.add_task(task)
            except asyncio.QueueFull:
                # File saturee : la mesure est abandonnee proprement (journal limite : 1 message sur 100).
                dropped_samples[0] += 1
                if dropped_samples[0] == 1 or dropped_samples[0] % 100 == 0:
                    logger.warning(
                        "Queue full on %s: %d sensor sample(s) dropped so far",
                        config.fog_id, dropped_samples[0],
                    )
                return
            if accepted:
                processor.publish_queued_task(task)

        loop.call_soon_threadsafe(loop.create_task, enqueue_prediction())

    if takeover.enabled:
        # Ecoute toutes les zones : seules celles dont ce Fog est proprietaire sont traitees.
        mqtt_client.subscribe("fog/+/sensor/+", handle_sensor)
        mqtt_client.subscribe(
            "mp2/fog/+/status",
            lambda payload: takeover.record_heartbeat(payload.get("zone")),
        )
    else:
        mqtt_client.subscribe(f"fog/{config.zone}/sensor/+", handle_sensor)

    # Connect to MQTT broker
    mqtt_client.connect()

    # Wait for MQTT connection
    for _ in range(50):
        if mqtt_client.client.is_connected():
            break
        await asyncio.sleep(0.1)

    if mqtt_client.client.is_connected():
        logger.info("Connected to MQTT broker")
    else:
        logger.warning("MQTT broker connection not confirmed")

    # Start background workers
    worker = asyncio.create_task(task_worker())
    heartbeat = asyncio.create_task(heartbeat_worker())

    yield

    # Stop background workers
    worker.cancel()
    heartbeat.cancel()

    await asyncio.gather(
        worker,
        heartbeat,
        return_exceptions=True
    )

    # Disconnect MQTT
    mqtt_client.disconnect()

    logger.info("Stopped %s", config.fog_id)


app = FastAPI(
    title=f"Fog Node {config.fog_id}",
    description="Collaborative Fog Computing API - Zone B",
    version="1.0.0",
    lifespan=lifespan
)

@app.get("/metrics")
async def get_prometheus_metrics():
    return Response(
        content=metrics.prometheus_data(),
        media_type=metrics.prometheus_content_type,
    )

@app.get("/health")
async def health():
    return {
        "message": "Fog Node is running",
        "fog_id": config.fog_id,
        "zone": config.zone
    }


@app.get("/status")
async def get_status():

    return monitor.get_status(
        queued_tasks=queue_manager.get_queue_size()
    )


@app.post("/tasks", status_code=202)
async def submit_task(task: TaskRequest):

    task.ensure_mp3_task_id()

    try:
        accepted = queue_manager.add_task(task)

        if not accepted:
            raise HTTPException(
                status_code=409,
                detail="Task already known by this Fog node"
            )
        processor.publish_queued_task(task)

    except asyncio.QueueFull:
        raise HTTPException(
            status_code=503,
            detail="Fog queue is full"
        )

    return {
        "message": "Task accepted locally",
        "task_id": task.task_id,
        "fog_id": config.fog_id,
        "status": TaskStatus.PENDING
    }


@app.post("/tasks/receive", status_code=202)
async def receive_migrated_task(task: TaskRequest):
    """Receive a task migrated from another Fog node."""

    if task.source_fog is None:
        raise HTTPException(
            status_code=400,
            detail="Source Fog node is required for migrated tasks"
        )

    if task.source_fog == config.fog_id:
        raise HTTPException(
            status_code=400,
            detail="A Fog node cannot receive its own migrated task"
        )

    task.ensure_mp3_task_id()

    try:
        accepted = queue_manager.add_task(task)

        if not accepted:
            raise HTTPException(
                status_code=409,
                detail="Task already known by this Fog node"
            )
        processor.publish_queued_task(task)

    except asyncio.QueueFull:
        raise HTTPException(
            status_code=503,
            detail="Destination Fog queue is full"
        )

    logger.info(
        "Migrated task %s received from %s",
        task.task_id,
        task.source_fog
    )

    return {
        "message": "Migrated task accepted",
        "task_id": task.task_id,
        "source_fog": task.source_fog,
        "destination_fog": config.fog_id,
        "status": TaskStatus.PENDING
    }

@app.post("/tasks/local", status_code=202)
async def receive_local_task(task: TaskRequest):
    """Enqueue a task for local execution."""

    task.ensure_mp3_task_id()

    try:
        accepted = queue_manager.add_task(task)

        if not accepted:
            raise HTTPException(
                status_code=409,
                detail="Task already known by this Fog node"
            )
        processor.publish_queued_task(task)
    except asyncio.QueueFull:
        raise HTTPException(
            status_code=503,
            detail="Local Fog queue is full"
        )

    logger.info(
        "Local task %s accepted by %s",
        task.task_id,
        config.fog_id
    )

    return {
        "message": "Task accepted for local execution",
        "task_id": task.task_id,
        "fog_id": config.fog_id,
        "status": TaskStatus.PENDING
    }


@app.get("/tasks/queue")
async def get_queue():

    return {
        "fog_id": config.fog_id,
        "queued_tasks": queue_manager.get_queue_size(),
        "queue_full": queue_manager.is_full()
    }


@app.get("/tasks/history")
async def get_history():

    return task_history
