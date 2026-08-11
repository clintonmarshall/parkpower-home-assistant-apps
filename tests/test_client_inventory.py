import asyncio
from pathlib import Path

from app.client import (
    AGENT_VERSION,
    BASE_CAPABILITIES,
    INVENTORY_ENTITY_FIELDS,
    ParkPowerClient,
)
from app.config import AgentConfig
from app.identity import AgentIdentity


class _Response:
    def __init__(self):
        self.checked = False

    def raise_for_status(self):
        self.checked = True


class _HttpClient:
    def __init__(self):
        self.request = None
        self.response = _Response()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def post(self, path, **kwargs):
        self.request = (path, kwargs)
        return self.response


def _client() -> ParkPowerClient:
    config = AgentConfig(
        parkpower_url="https://parkpower.test",
        pairing_code="pair-code",
        agent_name="Test Edge",
        verify_tls=True,
        heartbeat_seconds=60,
        data_directory=Path("/tmp/parkpower-test"),
        home_assistant_url="http://home-assistant.test/api",
        home_assistant_token="token",
        supervisor_mode=False,
    )
    return ParkPowerClient(config)


def test_inventory_sync_sends_only_server_contract_fields(monkeypatch):
    client = _client()
    http_client = _HttpClient()
    monkeypatch.setattr(client, "_client", lambda: http_client)
    contract_entity = {
        "entity_id": "sensor.bay_a_energy",
        "domain": "sensor",
        "device_class": "energy",
        "state_class": "total_increasing",
        "unit_of_measurement": "kWh",
        "friendly_name": "Bay A Energy",
        "entity_registry_id": "registry-a",
        "entity_unique_id": "unique-a",
        "integration_domain": "parkpower_ble",
        "device_id": "device-a",
        "device_name": "Bay A",
        "parkpower_id": "D84BF4",
        "last_seen_at": "2026-08-11T10:00:00+00:00",
        "state": "12.3",
        "available": True,
        "manufacturer": "ParkPower",
        "model": "PP-4",
        "sw_version": "2.3.4",
        "hw_version": "rev-c",
    }

    asyncio.run(
        client.sync_inventory(
            AgentIdentity(
                installation_id="installation-a",
                agent_token="agent-token",
            ),
            [contract_entity],
        )
    )

    path, request = http_client.request
    assert path == "/api/edge/inventory"
    uploaded = request["json"]["entities"][0]
    assert tuple(uploaded) == INVENTORY_ENTITY_FIELDS
    assert not {
        "state",
        "available",
        "manufacturer",
        "model",
        "sw_version",
        "hw_version",
    }.intersection(uploaded)
    assert http_client.response.checked is True


def test_device_reconciliation_capability_has_new_agent_version():
    assert AGENT_VERSION == "0.7.0"
    assert "device_reconciliation" in BASE_CAPABILITIES
