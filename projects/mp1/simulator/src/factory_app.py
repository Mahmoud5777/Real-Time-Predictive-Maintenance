"""Independent operator page for the MP1 simulator."""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Iterable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from math import sin, tau
from pathlib import Path
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import paho.mqtt.client as mqtt
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .contract import MACHINE_IDS, TYPE_OF, ZONE_OF, MachineData, make_message_id
from .machines import GRID_HZ, LOAD_NOMINAL, PROFILES, power_kw, signals_for_load

ROOT = Path(__file__).parent / "factory_web"
LOGGER = logging.getLogger(__name__)


class MachineControls(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    load: float = Field(default=75, ge=0, le=120)
    state: Literal["RUNNING", "IDLE", "STOPPED", "FAULT"] = "RUNNING"
    temperature: float | None = Field(default=None, ge=-50, le=300)
    vibration: float | None = Field(default=None, ge=0, le=100)
    speed: float | None = Field(default=None, ge=0, le=20000)
    current: float | None = Field(default=None, ge=0, le=1000)
    pressure: float | None = Field(default=None, ge=0, le=100)
    power: float | None = Field(default=None, ge=0, le=1000)
    frequency: float | None = Field(default=None, ge=0, le=400)


class StreamControl(BaseModel):
    enabled: bool


def make_reading(
    machine_id: str, controls: MachineControls, *, elapsed: float | None = None,
) -> MachineData:
    profile = PROFILES[TYPE_OF[machine_id]]
    load = controls.load
    if elapsed is not None and controls.state in {"RUNNING", "FAULT"}:
        phase = tau * (elapsed / 24 + (int(machine_id[1:]) - 1) / len(MACHINE_IDS))
        load = min(120, max(0, load + 4 * sin(phase)))
    if controls.state == "STOPPED":
        signals = dict(temperature=profile.ambient, vibration=0, speed=0, current=0, pressure=(
            None if profile.pressure is None else 0
        ))
    else:
        relative_load = load / (100 * LOAD_NOMINAL)
        signals = signals_for_load(profile, relative_load)
    signals["frequency"] = GRID_HZ
    overrides = controls.model_dump(exclude={"load", "state"}, exclude_none=True)
    signals.update(overrides)
    if "power" not in overrides:
        signals["power"] = power_kw(signals["current"])
    signals = {key: round(value, 2) for key, value in signals.items() if value is not None}
    now = datetime.now(timezone.utc)
    return MachineData(
        **signals,
        machine_id=machine_id,
        zone=ZONE_OF[machine_id],
        timestamp=now,
        message_id=make_message_id(machine_id, int(now.timestamp() * 1000), uuid4().hex),
        state=controls.state,
    )


def publish_readings(client: mqtt.Client, readings: Iterable[MachineData]) -> list[MachineData]:
    if not client.is_connected():
        return []
    deadline = monotonic() + 2
    pending = []
    for reading in readings:
        topic = f"fog/{reading.zone}/sensor/{reading.machine_id}"
        info = client.publish(topic, reading.model_dump_json(exclude_none=True), qos=1)
        if info.rc == mqtt.MQTT_ERR_SUCCESS:
            pending.append((reading, info))

    acknowledged = []
    for reading, info in pending:
        try:
            info.wait_for_publish(timeout=max(0, deadline - monotonic()))
            if info.is_published():
                acknowledged.append(reading)
        except (RuntimeError, ValueError):
            LOGGER.warning("MQTT publication not confirmed for %s", reading.machine_id)
    return acknowledged


class Factory:
    def __init__(self, client: mqtt.Client):
        self.client = client
        self.controls = {machine: MachineControls() for machine in MACHINE_IDS}
        self.latest: dict[str, MachineData] = {}
        self.stream_started: float | None = None
        self.lock = asyncio.Lock()

    @property
    def enabled(self) -> bool:
        return self.stream_started is not None

    async def publish(
        self, updates: dict[str, MachineControls], *, elapsed: float | None = None,
    ) -> dict[str, MachineData]:
        readings = [make_reading(machine, settings, elapsed=elapsed) for machine, settings in updates.items()]
        acknowledged = await asyncio.to_thread(publish_readings, self.client, readings)
        accepted = {reading.machine_id: reading for reading in acknowledged}
        self.latest.update(accepted)
        self.controls.update({machine: updates[machine] for machine in accepted})
        return accepted

    async def tick(self):
        while True:
            async with self.lock:
                if self.stream_started is not None and self.client.is_connected():
                    await self.publish(self.controls, elapsed=monotonic() - self.stream_started)
            await asyncio.sleep(1)

    def machine(self, machine_id: str):
        return {
            "id": machine_id,
            "zone": ZONE_OF[machine_id],
            "type": TYPE_OF[machine_id],
            "controls": self.controls[machine_id],
            "reading": self.latest.get(machine_id),
        }


@asynccontextmanager
async def lifespan(app: FastAPI):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"mp1-factory-{uuid4().hex[:12]}")
    user = os.getenv("MP1_MQTT_USER")
    if user:
        client.username_pw_set(user, os.getenv("MP1_MQTT_PASSWORD"))
    client.connect_async(os.getenv("MP1_MQTT_HOST", "127.0.0.1"), int(os.getenv("MP1_MQTT_PORT", "1883")), 30)
    client.loop_start()
    app.state.factory = Factory(client)
    task = asyncio.create_task(app.state.factory.tick())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        client.disconnect()
        await asyncio.to_thread(client.loop_stop)


app = FastAPI(title="Atelier MP1", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
app.mount("/assets", StaticFiles(directory=ROOT), name="assets")


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(ROOT / "index.html")


@app.get("/api/factory")
async def factory_status(request: Request):
    factory = request.app.state.factory
    dashboard_url = os.getenv("MP1_DASHBOARD_URL", "http://localhost:3001/")
    try:
        parsed = urlsplit(dashboard_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            dashboard_url = None
    except ValueError:
        dashboard_url = None
    return {
        "broker_connected": factory.client.is_connected(),
        "streaming": factory.enabled,
        "dashboard_url": dashboard_url,
        "machines": [factory.machine(machine) for machine in MACHINE_IDS],
    }


@app.put("/api/factory/machines/{machine_id}")
async def update_machine(machine_id: str, controls: MachineControls, request: Request):
    factory = request.app.state.factory
    if machine_id not in factory.controls:
        raise HTTPException(404, "Machine inconnue.")
    async with factory.lock:
        accepted = await factory.publish({machine_id: controls})
        if not accepted:
            raise HTTPException(503, "Publication MQTT non confirmée. Vérifiez le broker puis réessayez.")
        return factory.machine(machine_id)


@app.put("/api/factory/stream")
async def update_stream(control: StreamControl, request: Request):
    factory = request.app.state.factory
    async with factory.lock:
        if control.enabled and not factory.client.is_connected():
            raise HTTPException(503, "Broker MQTT indisponible.")
        if not control.enabled:
            factory.stream_started = None
        elif factory.stream_started is None:
            factory.stream_started = monotonic()
        return {"streaming": factory.enabled}
