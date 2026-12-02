"""Authentification MQTT optionnelle du worker d'ingestion."""
from unittest.mock import MagicMock

from app.config import Settings
from app.ingest.worker import MqttWorker


def make_worker(**settings_kwargs):
    client = MagicMock()
    MqttWorker(Settings(**settings_kwargs), sessions=MagicMock(), client=client)
    return client


def test_no_credentials_by_default():
    client = make_worker()
    client.username_pw_set.assert_not_called()


def test_credentials_applied_when_configured():
    client = make_worker(mqtt_username="fogsys", mqtt_password="s3cret")
    client.username_pw_set.assert_called_once_with("fogsys", "s3cret")


def test_password_is_not_exposed_in_settings_repr():
    assert "s3cret" not in repr(Settings(mqtt_username="fogsys", mqtt_password="s3cret"))
