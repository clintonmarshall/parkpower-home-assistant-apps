import json
import sys
from pathlib import Path

EDGE_AGENT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EDGE_AGENT_ROOT))

from parkpower_edge.app.status import AgentStatus, render_status_page


def test_render_status_page_escapes_device_tenant_and_identifier_values():
    page = render_status_page(
        {
            "state": "connected",
            "organisation_name": "Owners & Operators",
            "site_name": "Basement <North>",
            "device_rows": [
                {
                    "status": "matched",
                    "display_name": "Meter <img src=x onerror=alert(1)>",
                    "manufacturer": "Acme & Co",
                    "model": 'Charge "One"',
                    "home_assistant_available": True,
                    "home_assistant_firmware": "1.2<script>alert(2)</script>",
                    "outlet_id": "outlet-<01>",
                    "bay": {"code": "B&1", "level": "<Lower>"},
                    "billing_assignment": {
                        "status": "assigned",
                        "tenant": {
                            "id": "tenant-<1>",
                            "name": "Taylor & <script>alert(3)</script>",
                        },
                        "starts_on": "2026-08-01",
                        "ends_on": "2026-09-01",
                    },
                    "entity_ids": ["sensor.safe", "sensor.<unsafe>"],
                }
            ],
        }
    )

    assert "Meter &lt;img src=x onerror=alert(1)&gt;" in page
    assert "Taylor &amp; &lt;script&gt;alert(3)&lt;/script&gt;" in page
    assert "1.2&lt;script&gt;alert(2)&lt;/script&gt;" in page
    assert "sensor.&lt;unsafe&gt;" in page
    assert "<img src=x onerror=alert(1)>" not in page
    assert "<script>alert(2)</script>" not in page
    assert "<script>alert(3)</script>" not in page


def test_render_status_page_has_reconciliation_summary_columns_and_filters():
    page = render_status_page(
        {
            "device_rows": [
                {
                    "status": "matched",
                    "home_assistant": {"device_id": "ha-1", "available": True},
                    "server": {"outlet_id": "outlet-1"},
                },
                {"status": "mapped_elsewhere", "home_assistant_device_id": "ha-2"},
                {"status": "mapping_mismatch", "outlet_id": "outlet-3"},
                {"status": "server_only", "outlet_id": "outlet-4"},
                {"status": "home_assistant_only", "home_assistant_device_id": "ha-5"},
            ]
        }
    )

    for label in (
        "Device reconciliation",
        "HA devices",
        "Server outlets",
        "Mapped in both",
        "Needs attention",
        "Mapped elsewhere",
        "Mapping mismatch",
        "Server only",
        "Home Assistant only",
        "HA presence / availability",
        "Server mapping / status",
        "HA-reported software",
        "Current billing tenant / effective dates",
        "Identifiers / details",
    ):
        assert label in page

    assert "Device, bay, tenant or identifier" in page
    assert "data-status='matched'" in page
    assert "data-status='mapped_elsewhere'" in page
    assert "data-status='mapping_mismatch'" in page


def test_render_status_page_links_to_safe_parkpower_admin_portal():
    page = render_status_page(
        {
            "admin_portal_url": "https://parkpower.example/admin",
            "device_rows": [],
        }
    )

    assert "Open ParkPower Admin" in page
    assert "href='https://parkpower.example/admin'" in page
    assert "target='_blank'" in page
    assert "rel='noopener noreferrer'" in page


def test_render_status_page_rejects_unsafe_admin_portal_url():
    page = render_status_page(
        {
            "admin_portal_url": "javascript:alert(1)",
            "device_rows": [],
        }
    )

    assert "Open ParkPower Admin" not in page
    assert "javascript:alert(1)" not in page


def test_mapped_elsewhere_without_local_snapshot_is_not_counted_as_ha_present():
    page = render_status_page(
        {
            "device_rows": [
                {
                    "status": "mapped_elsewhere",
                    "outlet_id": "outlet-remote",
                    "server": {
                        "home_assistant_device_id": "recorded-server-id",
                        "mapped_to_this_edge": False,
                    },
                    "home_assistant": None,
                    "home_assistant_device_id": None,
                    "entity_ids": [],
                }
            ]
        }
    )

    assert "<span>HA devices</span><strong>0</strong>" in page
    assert "Not found" in page
    assert "data-attention='true'" in page


def test_matched_unavailable_or_billing_conflict_still_needs_attention():
    page = render_status_page(
        {
            "device_rows": [
                {
                    "status": "matched",
                    "outlet_id": "outlet-conflict",
                    "home_assistant_device_id": "ha-conflict",
                    "home_assistant_available": False,
                    "server_available": True,
                    "billing_assignment": {
                        "status": "conflict",
                        "conflict_count": 2,
                    },
                }
            ]
        }
    )

    assert "<span>Mapped in both</span><strong>1</strong>" in page
    assert "<span>Needs attention</span><strong>1</strong>" in page
    assert "data-status='matched' data-attention='true'" in page
    assert "Assignment conflict" in page
    assert "2 conflicting assignments" in page


def test_stale_server_observation_needs_attention_without_claiming_unavailable():
    page = render_status_page(
        {
            "device_rows": [
                {
                    "status": "matched",
                    "outlet_id": "outlet-stale",
                    "home_assistant_device_id": "ha-stale",
                    "home_assistant_available": True,
                    "server_status": "stale",
                    "server_available": None,
                }
            ]
        }
    )

    assert "outlet-stale · stale" in page
    assert "data-attention='true'" in page
    assert "Unavailable" not in page


def test_missing_billing_metadata_is_not_presented_as_unassigned():
    page = render_status_page(
        {
            "device_rows": [
                {
                    "status": "matched",
                    "outlet_id": "outlet-old-server",
                    "home_assistant_device_id": "ha-old-server",
                    "home_assistant_available": True,
                }
            ]
        }
    )

    assert "Assignment details not reported" in page
    assert "<strong>Not reported</strong>" in page
    assert "<strong>Unassigned</strong>" not in page


def test_unmapped_server_outlet_is_not_labelled_assigned_elsewhere():
    page = render_status_page(
        {
            "device_rows": [
                {
                    "status": "server_only",
                    "outlet_id": "outlet-unmapped",
                    "mapping_source": "unmapped",
                    "mapped_to_this_edge": False,
                }
            ]
        }
    )

    assert "Mapping: unmapped · not assigned" in page
    assert "assigned elsewhere" not in page


def test_explicitly_unassigned_billing_is_included_in_needs_attention():
    page = render_status_page(
        {
            "device_rows": [
                {
                    "status": "matched",
                    "outlet_id": "outlet-unassigned",
                    "home_assistant_device_id": "ha-unassigned",
                    "home_assistant_available": True,
                    "server_status": "online",
                    "billing_assignment": {"status": "unassigned"},
                }
            ]
        }
    )

    assert "<strong>Unassigned</strong>" in page
    assert "<span>Needs attention</span><strong>1</strong>" in page
    assert "data-attention='true'" in page


def test_health_payload_is_compact_and_excludes_identity_devices_and_tenants():
    status = AgentStatus()
    status.state = "connected"
    status.organisation_name = "Private organisation"
    status.site_name = "Private site"
    status.last_error = "Tenant Private Resident failed"
    status.agent_version = "1.2.3"
    status.admin_portal_url = "https://private.example/admin"
    status.replace_device_snapshot(
        [
            {
                "display_name": "Private device",
                "billing_tenant_name": "Private Resident",
            }
        ],
        server_snapshot_at="2026-08-11T01:02:03Z",
        device_compared_at="2026-08-11T01:02:04Z",
    )

    health = status.health_payload()
    health_json = json.dumps(health)

    assert set(health) == {
        "state",
        "last_success_at",
        "last_inventory_sync_at",
        "backup_state",
        "last_backup_at",
        "agent_version",
    }
    assert health["state"] == "connected"
    assert "Private" not in health_json
    assert "device_rows" not in health
    assert "server_snapshot_at" not in health
    assert "device_compared_at" not in health
    assert "admin_portal_url" not in health


def test_replace_device_snapshot_copies_rows_and_replaces_metadata_atomically():
    status = AgentStatus()
    rows = [
        {
            "status": "matched",
            "billing_assignment": {"tenant": {"name": "Original tenant"}},
        }
    ]

    status.replace_device_snapshot(
        rows,
        agent_version="2.0.0",
        home_assistant_version="2026.8.1",
        server_snapshot_at="2026-08-11T02:00:00Z",
        device_compared_at="2026-08-11T02:00:01Z",
    )
    rows[0]["billing_assignment"]["tenant"]["name"] = "Mutated outside"
    first_payload = status.payload()
    first_payload["device_rows"][0]["status"] = "server_only"
    second_payload = status.payload()

    assert second_payload["device_rows"][0]["status"] == "matched"
    assert (
        second_payload["device_rows"][0]["billing_assignment"]["tenant"]["name"]
        == "Original tenant"
    )
    assert second_payload["agent_version"] == "2.0.0"
    assert second_payload["home_assistant_version"] == "2026.8.1"
    assert second_payload["server_snapshot_at"] == "2026-08-11T02:00:00Z"
    assert second_payload["device_compared_at"] == "2026-08-11T02:00:01Z"
