import asyncio
from pathlib import Path

from app import home_assistant
from app.config import AgentConfig


def _config() -> AgentConfig:
    return AgentConfig(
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


def test_read_inventory_enriches_local_state_and_device_metadata(monkeypatch):
    async def states(_config):
        return [
            {
                "entity_id": "sensor.bay_a_energy",
                "state": "12.3",
                "last_updated": "2026-08-11T10:00:00+00:00",
                "attributes": {
                    "friendly_name": "Bay A Energy",
                    "device_class": "energy",
                    "state_class": "total_increasing",
                    "unit_of_measurement": "kWh",
                },
            },
            {
                "entity_id": "switch.bay_a",
                "state": "unavailable",
                "last_updated": "2026-08-11T10:00:01+00:00",
                "attributes": {"friendly_name": "Bay A"},
            },
            {
                "entity_id": "sensor.bay_a_temperature",
                "state": "21",
                "attributes": {"device_class": "temperature"},
            },
        ]

    async def registry(_config):
        return (
            [
                {
                    "id": "registry-energy-a",
                    "entity_id": "sensor.bay_a_energy",
                    "unique_id": "unique-energy-a",
                    "device_id": "device-a",
                },
                {
                    "id": "registry-switch-a",
                    "entity_id": "switch.bay_a",
                    "unique_id": "unique-switch-a",
                    "device_id": "device-a",
                },
            ],
            [
                {
                    "id": "device-a",
                    "name": "ParkPower A",
                    "manufacturer": "ParkPower",
                    "model": "PP-4",
                    "sw_version": "2.3.4",
                    "hw_version": "rev-c",
                }
            ],
        )

    monkeypatch.setattr(home_assistant, "read_states", states)
    monkeypatch.setattr(home_assistant, "read_registry_inventory", registry)

    inventory = asyncio.run(home_assistant.read_inventory(_config()))

    assert [item["entity_id"] for item in inventory] == [
        "sensor.bay_a_energy",
        "switch.bay_a",
    ]
    energy, switch = inventory
    assert energy["state"] == "12.3"
    assert energy["available"] is True
    assert switch["available"] is False
    assert energy["manufacturer"] == "ParkPower"
    assert energy["model"] == "PP-4"
    assert energy["sw_version"] == "2.3.4"
    assert energy["hw_version"] == "rev-c"


def test_unknown_state_is_not_reported_available(monkeypatch):
    async def states(_config):
        return [
            {
                "entity_id": "sensor.bay_a_energy",
                "state": "unknown",
                "attributes": {"device_class": "energy"},
            }
        ]

    async def registry(_config):
        return [], []

    monkeypatch.setattr(home_assistant, "read_states", states)
    monkeypatch.setattr(home_assistant, "read_registry_inventory", registry)

    inventory = asyncio.run(home_assistant.read_inventory(_config()))

    assert inventory[0]["available"] is False


def test_inventory_links_unified_telemetry_and_native_controls(monkeypatch):
    async def states(_config):
        return [
            {
                "entity_id": "sensor.native_meter_reading",
                "state": "1.234",
                "attributes": {
                    "device_class": "energy",
                    "state_class": "total_increasing",
                    "unit_of_measurement": "kWh",
                },
            },
            {
                "entity_id": "sensor.native_parkpower_id",
                "state": "D84BF4",
                "attributes": {"friendly_name": "Native ParkPower ID"},
            },
            {
                "entity_id": "button.native_reset_meter_reading",
                "state": "unknown",
                "attributes": {"friendly_name": "Reset Meter Reading"},
            },
            {
                "entity_id": "sensor.unified_meter_reading",
                "state": "1.234",
                "attributes": {
                    "device_class": "energy",
                    "state_class": "total_increasing",
                    "unit_of_measurement": "kWh",
                },
            },
        ]

    async def registry(_config):
        return (
            [
                {
                    "entity_id": "sensor.native_meter_reading",
                    "device_id": "native-device",
                },
                {
                    "entity_id": "sensor.native_parkpower_id",
                    "original_name": "ParkPower ID",
                    "device_id": "native-device",
                },
                {
                    "entity_id": "button.native_reset_meter_reading",
                    "device_id": "native-device",
                },
                {
                    "entity_id": "sensor.unified_meter_reading",
                    "device_id": "unified-device",
                    "platform": "parkpower_ble",
                },
            ],
            [
                {"id": "native-device", "name": "ParkPower D84BF4"},
                {
                    "id": "unified-device",
                    "name": "ParkPower unified D84BF4",
                    "identifiers": [["parkpower_ble", "D84BF4"]],
                },
            ],
        )

    monkeypatch.setattr(home_assistant, "read_states", states)
    monkeypatch.setattr(home_assistant, "read_registry_inventory", registry)

    inventory = asyncio.run(home_assistant.read_inventory(_config()))
    by_id = {item["entity_id"]: item for item in inventory}

    assert by_id["sensor.native_meter_reading"]["parkpower_id"] == "D84BF4"
    assert by_id["button.native_reset_meter_reading"]["parkpower_id"] == "D84BF4"
    assert by_id["sensor.unified_meter_reading"]["parkpower_id"] == "D84BF4"
    assert (
        by_id["sensor.unified_meter_reading"]["integration_domain"]
        == "parkpower_ble"
    )


def test_conflicting_identity_sources_fail_closed(monkeypatch):
    async def states(_config):
        return [
            {
                "entity_id": "sensor.meter_reading",
                "state": "1",
                "attributes": {"device_class": "energy"},
            },
            {
                "entity_id": "sensor.parkpower_id",
                "state": "D84BF4",
                "attributes": {"friendly_name": "ParkPower ID"},
            },
        ]

    async def registry(_config):
        return (
            [
                {"entity_id": "sensor.meter_reading", "device_id": "device-a"},
                {
                    "entity_id": "sensor.parkpower_id",
                    "original_name": "ParkPower ID",
                    "device_id": "device-a",
                },
            ],
            [
                {
                    "id": "device-a",
                    "identifiers": [["parkpower_ble", "D8401C"]],
                }
            ],
        )

    monkeypatch.setattr(home_assistant, "read_states", states)
    monkeypatch.setattr(home_assistant, "read_registry_inventory", registry)

    inventory = asyncio.run(home_assistant.read_inventory(_config()))

    assert inventory[0]["parkpower_id"] is None
