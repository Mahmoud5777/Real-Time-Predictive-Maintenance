"""L'authentification MQTT est optionnelle : sans MQTT_USERNAME, aucun changement."""
from unittest.mock import patch

from mqtt.mqtt_client import MQTTClient


def test_no_credentials_by_default(monkeypatch):
    monkeypatch.delenv("MQTT_USERNAME", raising=False)
    with patch("mqtt.mqtt_client.mqtt.Client") as client_cls:
        MQTTClient(client_id="t")
    client_cls.return_value.username_pw_set.assert_not_called()


def test_credentials_applied_from_environment(monkeypatch):
    monkeypatch.setenv("MQTT_USERNAME", "fogsys")
    monkeypatch.setenv("MQTT_PASSWORD", "s3cret")
    with patch("mqtt.mqtt_client.mqtt.Client") as client_cls:
        MQTTClient(client_id="t")
    client_cls.return_value.username_pw_set.assert_called_once_with("fogsys", "s3cret")
