from copy import deepcopy

import pytest

from app.device_status import compare_devices, group_home_assistant_entities


def _entity(
    entity_id,
    *,
    device_id=None,
    registry_id=None,
    unique_id=None,
    domain="sensor",
    device_class="energy",
    available=True,
    **metadata,
):
    return {
        "entity_id": entity_id,
        "entity_registry_id": registry_id,
        "entity_unique_id": unique_id,
        "device_id": device_id,
        "domain": domain,
        "device_class": device_class,
        "available": available,
        "last_seen_at": "2026-08-11T10:00:00+00:00",
        **metadata,
    }


def test_compare_devices_reports_all_reconciliation_states_and_metadata():
    local = [
        _entity(
            "sensor.bay_a_energy",
            device_id="device-a",
            registry_id="registry-a",
            unique_id="unique-a",
            device_name="Bay A Device",
            manufacturer="ParkPower",
            model="PP-4",
            sw_version="2.3.4",
            hw_version="rev-c",
        ),
        _entity(
            "switch.bay_a",
            device_id="device-a",
            registry_id="registry-switch-a",
            unique_id="unique-switch-a",
            domain="switch",
            device_class=None,
            available=False,
        ),
        _entity(
            "sensor.bay_b_energy",
            device_id="device-b-new",
            registry_id="registry-b",
            unique_id="unique-b",
        ),
        _entity(
            "sensor.unmapped_power",
            device_id="device-local-only",
            registry_id="registry-local-only",
            unique_id="unique-local-only",
            device_class="power",
        ),
        _entity(
            "switch.unrelated",
            device_id="device-switch-only",
            domain="switch",
            device_class=None,
        ),
    ]
    server = [
        {
            "outlet_id": "outlet-a",
            "display_name": "Bay A Outlet",
            "bay": {"id": "bay-a", "code": "A01", "level": "1"},
            "home_assistant_device_id": "device-a",
            "energy_entity_registry_id": "registry-a",
            "energy_entity_unique_id": "unique-a",
            "energy_entity_id": "sensor.bay_a_energy",
            "mapping_source": "edge",
            "mapped_to_this_edge": True,
            "server_status": "online",
            "last_seen_at": "2026-08-11T09:59:00+00:00",
            "billing_assignment": {
                "status": "current",
                "tenant": {
                    "id": "tenant-a",
                    "name": "Resident A",
                    "status": "active",
                },
            },
        },
        {
            "outlet_id": "outlet-b",
            "display_name": "Bay B Outlet",
            "home_assistant_device_id": "device-b-old",
            "energy_entity_registry_id": "registry-b",
            "energy_entity_unique_id": "unique-b",
            "energy_entity_id": "sensor.bay_b_energy",
            "mapping_source": "edge",
            "mapped_to_this_edge": True,
            "server_status": "stale",
        },
        {
            "outlet_id": "outlet-elsewhere",
            "display_name": "Direct HA Outlet",
            "home_assistant_device_id": "device-direct",
            "mapping_source": "home_assistant",
            "mapped_to_this_edge": False,
            "server_status": "online",
        },
        {
            "outlet_id": "outlet-missing",
            "display_name": "Missing Edge Outlet",
            "home_assistant_device_id": "device-missing",
            "mapping_source": "edge",
            "mapped_to_this_edge": True,
            "server_status": "offline",
        },
    ]
    server_before = deepcopy(server)
    local_before = deepcopy(local)

    rows = compare_devices(server, local)

    assert server == server_before
    assert local == local_before
    assert [row["status"] for row in rows] == [
        "matched",
        "mapping_mismatch",
        "mapped_elsewhere",
        "server_only",
        "home_assistant_only",
    ]
    matched = rows[0]
    assert matched["match_basis"] == "device_id"
    assert matched["server_available"] is None
    assert matched["home_assistant_available"] is True
    assert matched["home_assistant_firmware"] == "2.3.4"
    assert matched["manufacturer"] == "ParkPower"
    assert matched["model"] == "PP-4"
    assert matched["hardware_version"] == "rev-c"
    assert matched["billing_tenant_id"] == "tenant-a"
    assert matched["billing_tenant_name"] == "Resident A"
    assert matched["billing_tenant_status"] == "active"
    assert matched["entity_ids"] == ["sensor.bay_a_energy", "switch.bay_a"]
    assert rows[1]["match_basis"] == "entity_registry_id"
    assert rows[1]["server_available"] is None
    assert rows[-1]["home_assistant_device_id"] == "device-local-only"
    assert all(row["home_assistant_device_id"] != "device-switch-only" for row in rows)


@pytest.mark.parametrize(
    ("server", "entity", "basis"),
    [
        (
            {"home_assistant_device_id": "device-a"},
            _entity("sensor.a", device_id="device-a"),
            "device_id",
        ),
        (
            {"energy_entity_registry_id": "registry-a"},
            _entity("sensor.a", registry_id="registry-a"),
            "entity_registry_id",
        ),
        (
            {"energy_entity_unique_id": "unique-a"},
            _entity("sensor.a", unique_id="unique-a"),
            "entity_unique_id",
        ),
        (
            {"energy_entity_id": "sensor.a"},
            _entity("sensor.a"),
            "entity_id",
        ),
    ],
)
def test_compare_devices_uses_stable_identifier_fallback_order(server, entity, basis):
    server.update(
        {
            "outlet_id": "outlet-a",
            "mapped_to_this_edge": True,
            "mapping_source": "edge",
        }
    )

    rows = compare_devices([server], [entity])

    assert len(rows) == 1
    assert rows[0]["status"] == "matched"
    assert rows[0]["match_basis"] == basis


def test_group_home_assistant_entities_groups_by_device_id():
    groups = group_home_assistant_entities(
        [
            _entity(
                "sensor.a_energy",
                device_id="device-a",
                registry_id="registry-energy",
                unique_id="unique-energy",
                available=False,
            ),
            _entity(
                "switch.a",
                device_id="device-a",
                registry_id="registry-switch",
                unique_id="unique-switch",
                domain="switch",
                device_class=None,
                available=True,
            ),
        ]
    )

    assert len(groups) == 1
    assert groups[0]["device_id"] == "device-a"
    assert groups[0]["available"] is True
    assert groups[0]["entity_ids"] == ["sensor.a_energy", "switch.a"]
    assert groups[0]["entity_registry_ids"] == [
        "registry-energy",
        "registry-switch",
    ]


def test_conflicting_identifiers_and_duplicate_mappings_are_mismatches():
    local = [
        _entity(
            "sensor.a",
            device_id="device-a",
            registry_id="registry-a",
            unique_id="unique-a",
        ),
        _entity(
            "sensor.b",
            device_id="device-b",
            registry_id="registry-b",
            unique_id="unique-b",
        ),
    ]
    server = [
        {
            "outlet_id": "outlet-conflict",
            "home_assistant_device_id": "device-a",
            "energy_entity_unique_id": "unique-b",
            "mapping_source": "edge",
            "mapped_to_this_edge": True,
        },
        {
            "outlet_id": "outlet-duplicate",
            "home_assistant_device_id": "device-a",
            "mapping_source": "edge",
            "mapped_to_this_edge": True,
        },
    ]

    rows = compare_devices(server, local)

    assert [row["status"] for row in rows] == [
        "mapping_mismatch",
        "mapping_mismatch",
    ]
    assert rows[0]["identity_conflict"] is True
    assert rows[0]["conflicting_home_assistant_device_ids"] == [
        "device-a",
        "device-b",
    ]


def test_local_device_matching_an_unmapped_server_row_needs_attention():
    rows = compare_devices(
        [
            {
                "outlet_id": "outlet-a",
                "bay_id": "bay-a",
                "bay_code": "A01",
                "bay_level": "1",
                "energy_entity_unique_id": "unique-a",
                "mapping_source": "unmapped",
                "mapped_to_this_edge": False,
            }
        ],
        [_entity("sensor.a", device_id="device-a", unique_id="unique-a")],
    )

    assert len(rows) == 1
    assert rows[0]["status"] == "mapping_mismatch"
    assert rows[0]["bay"] == {"id": "bay-a", "code": "A01", "level": "1"}
