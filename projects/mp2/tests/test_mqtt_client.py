
import os
import socket
import time

import pytest

from mqtt.mqtt_client import MQTTClient


def _broker_available() -> bool:
    host = os.getenv("MQTT_BROKER_HOST", "127.0.0.1")
    port = int(os.getenv("MQTT_BROKER_PORT", "1883"))
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


# Ces tests utilisent un vrai broker MQTT : ils sont ignores (et non en echec) s'il est absent.
pytestmark = pytest.mark.skipif(
    not _broker_available(),
    reason="broker MQTT indisponible (MQTT_BROKER_HOST/MQTT_BROKER_PORT)",
)


def test_mqtt_publish_and_receive():
    received_messages = []

    subscriber = MQTTClient(
        client_id="test-subscriber",
    )

    publisher = MQTTClient(
        client_id="test-publisher",
    )

    subscriber.subscribe(
        "fog/test/python",
        lambda message: received_messages.append(message),
    )

    subscriber.connect()
    publisher.connect()

    try:
        time.sleep(1)

        publisher.publish(
            "fog/test/python",
            {
                "fog_id": "fog-a",
                "message": "Hello from Python",
            },
        )

        for _ in range(20):
            if received_messages:
                break
            time.sleep(0.2)

        assert len(received_messages) == 1
        assert received_messages[0]["fog_id"] == "fog-a"
        assert received_messages[0]["message"] == "Hello from Python"

    finally:
        publisher.disconnect()
        subscriber.disconnect()


def test_mqtt_wildcard_subscription():
    received_messages = []

    subscriber = MQTTClient(
        client_id="test-subscriber-wildcard",
    )

    publisher = MQTTClient(
        client_id="test-publisher-wildcard",
    )

    subscriber.subscribe(
        "fog/+/status",
        lambda payload: received_messages.append(payload),
    )

    subscriber.connect()
    publisher.connect()

    try:
        time.sleep(1)

        publisher.publish(
            "fog/fog-a/status",
            {
                "fog_id": "fog-a",
                "status": "ONLINE",
                "test_id": "wildcard-test",
            },
        )

        publisher.publish(
            "fog/fog-b/status",
            {
                "fog_id": "fog-b",
                "status": "DEGRADED",
                "test_id": "wildcard-test",
            },
        )

        # Wait for the test messages
        for _ in range(20):
            test_messages = [
                message
                for message in received_messages
                if message.get("test_id") == "wildcard-test"
            ]

            if len(test_messages) == 2:
                break

            time.sleep(0.2)

        assert len(test_messages) == 2

        fog_ids = {message["fog_id"] for message in test_messages}

        assert fog_ids == {"fog-a", "fog-b"}

    finally:
        publisher.disconnect()
        subscriber.disconnect()
