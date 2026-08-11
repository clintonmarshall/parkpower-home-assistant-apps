import copy
import html
import json
from collections.abc import Mapping, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from typing import Any
from urllib.parse import urlsplit

_UNCHANGED = object()
_RECONCILIATION_STATES = {
    "matched": ("Matched", "matched"),
    "mapped_elsewhere": ("Mapped elsewhere", "warning"),
    "mapping_mismatch": ("Mapping mismatch", "danger"),
    "server_only": ("Server only", "warning"),
    "home_assistant_only": ("Home Assistant only", "warning"),
}


class AgentStatus:
    def __init__(self):
        self._snapshot_lock = Lock()
        self.state = "starting"
        self.site_name: str | None = None
        self.organisation_name: str | None = None
        self.last_success_at: str | None = None
        self.last_error: str | None = None
        self.last_inventory_sync_at: str | None = None
        self.last_reading_upload_at: str | None = None
        self.last_command_poll_at: str | None = None
        self.last_diagnostic_upload_at: str | None = None
        self.backup_state: str = "idle"
        self.last_backup_at: str | None = None
        self.last_backup_error: str | None = None
        self.agent_version: str | None = None
        self.admin_portal_url: str | None = None
        self.home_assistant_version: str | None = None
        self.server_snapshot_at: str | None = None
        self.device_compared_at: str | None = None
        self.device_rows: list[dict[str, Any]] = []

    def replace_device_snapshot(
        self,
        device_rows: Sequence[Mapping[str, Any]],
        *,
        agent_version: str | None | object = _UNCHANGED,
        home_assistant_version: str | None | object = _UNCHANGED,
        server_snapshot_at: str | None | object = _UNCHANGED,
        device_compared_at: str | None | object = _UNCHANGED,
    ) -> None:
        """Atomically publish a comparison snapshot to the status reader thread."""
        rows = copy.deepcopy([dict(row) for row in device_rows])
        with self._snapshot_lock:
            self.device_rows = rows
            if agent_version is not _UNCHANGED:
                self.agent_version = agent_version  # type: ignore[assignment]
            if home_assistant_version is not _UNCHANGED:
                self.home_assistant_version = home_assistant_version  # type: ignore[assignment]
            if server_snapshot_at is not _UNCHANGED:
                self.server_snapshot_at = server_snapshot_at  # type: ignore[assignment]
            if device_compared_at is not _UNCHANGED:
                self.device_compared_at = device_compared_at  # type: ignore[assignment]

    def payload(self) -> dict:
        with self._snapshot_lock:
            return {
                "state": self.state,
                "organisation_name": self.organisation_name,
                "site_name": self.site_name,
                "last_success_at": self.last_success_at,
                "last_error": self.last_error,
                "last_inventory_sync_at": self.last_inventory_sync_at,
                "last_reading_upload_at": self.last_reading_upload_at,
                "last_command_poll_at": self.last_command_poll_at,
                "last_diagnostic_upload_at": self.last_diagnostic_upload_at,
                "backup_state": self.backup_state,
                "last_backup_at": self.last_backup_at,
                "last_backup_error": self.last_backup_error,
                "agent_version": self.agent_version,
                "admin_portal_url": self.admin_portal_url,
                "home_assistant_version": self.home_assistant_version,
                "server_snapshot_at": self.server_snapshot_at,
                "device_compared_at": self.device_compared_at,
                "device_rows": copy.deepcopy(self.device_rows),
            }

    def health_payload(self) -> dict:
        """Return only aggregate liveness data safe for a health probe."""
        with self._snapshot_lock:
            return {
                "state": self.state,
                "last_success_at": self.last_success_at,
                "last_inventory_sync_at": self.last_inventory_sync_at,
                "backup_state": self.backup_state,
                "last_backup_at": self.last_backup_at,
                "agent_version": self.agent_version,
            }


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _first(*candidates: tuple[Mapping[str, Any], Sequence[str]]) -> Any:
    for source, keys in candidates:
        for key in keys:
            value = source.get(key)
            if value is not None and value != "":
                return value
    return None


def _plain(value: Any, fallback: str = "Not reported") -> str:
    if value is None or value == "":
        return fallback
    if isinstance(value, Mapping) or (
        isinstance(value, Sequence) and not isinstance(value, (str, bytes))
    ):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def _has_value(value: Any) -> bool:
    if value is None or value == "":
        return False
    if isinstance(value, Mapping) or (
        isinstance(value, Sequence) and not isinstance(value, (str, bytes))
    ):
        return bool(value)
    return True


def _escape(value: Any, fallback: str = "Not reported") -> str:
    return html.escape(_plain(value, fallback), quote=True)


def _safe_http_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    parsed = urlsplit(candidate)
    if (
        parsed.scheme.casefold() not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        return None
    return candidate


def _normalise_status(value: Any) -> str:
    normalised = str(value or "").strip().casefold().replace("-", "_").replace(" ", "_")
    return normalised if normalised in _RECONCILIATION_STATES else "unknown"


def _as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return None
    normalised = str(value).strip().casefold()
    if normalised in {"1", "true", "yes", "present", "available", "online"}:
        return True
    if normalised in {"0", "false", "no", "missing", "unavailable", "offline"}:
        return False
    return None


def _availability(value: Any, *, present: bool) -> tuple[str, str]:
    if not present:
        return "Not present", "muted"
    available = _as_bool(value)
    if available is True:
        return "Available", "available"
    if available is False:
        return "Unavailable", "unavailable"
    if value is None or value == "":
        return "Availability unknown", "muted"
    return _plain(value), "muted"


def _row_view(value: Any) -> dict[str, Any]:
    row = _mapping(value)
    home_assistant = _mapping(
        _first(
            (row, ("home_assistant", "ha", "home_assistant_snapshot")),
        )
    )
    server = _mapping(
        _first(
            (row, ("server", "platform", "server_snapshot")),
        )
    )
    bay_value = _first((row, ("bay",)), (server, ("bay",)))
    bay = _mapping(bay_value)
    assignment = _mapping(
        _first(
            (row, ("billing_assignment", "current_billing_assignment")),
            (server, ("billing_assignment", "current_billing_assignment")),
        )
    )
    tenant = _mapping(
        _first(
            (assignment, ("tenant", "billing_tenant")),
            (row, ("billing_tenant", "tenant", "current_tenant")),
            (server, ("billing_tenant", "tenant", "current_tenant")),
        )
    )
    status_value = _first(
        (row, ("status", "comparison_status", "reconciliation_status")),
    )
    status = _normalise_status(status_value)

    explicit_ha_present = _as_bool(
        _first(
            (row, ("home_assistant_present", "ha_present")),
            (home_assistant, ("present",)),
        )
    )
    if explicit_ha_present is None:
        local_ha_evidence = _first(
            (
                row,
                (
                    "home_assistant_device_id",
                    "ha_device_id",
                    "entity_ids",
                    "home_assistant_last_seen_at",
                    "ha_last_seen_at",
                ),
            ),
        )
        ha_present = bool(home_assistant) or _has_value(local_ha_evidence)
    else:
        ha_present = explicit_ha_present

    explicit_server_present = _as_bool(
        _first(
            (row, ("server_present", "platform_present")),
            (server, ("present",)),
        )
    )
    if explicit_server_present is None:
        server_present = bool(server) or status in {
            "matched",
            "mapped_elsewhere",
            "mapping_mismatch",
            "server_only",
        }
        server_present = server_present or any(
            _has_value(row.get(key))
            for key in ("outlet_id", "server_device_id", "server_status")
        )
    else:
        server_present = explicit_server_present

    device_name = _first(
        (home_assistant, ("device_name", "name", "name_by_user", "display_name")),
        (
            row,
            (
                "device_name",
                "home_assistant_device_name",
                "ha_device_name",
                "display_name",
            ),
        ),
        (server, ("device_name", "display_name", "name")),
    )
    manufacturer = _first(
        (home_assistant, ("manufacturer",)),
        (row, ("manufacturer", "ha_manufacturer")),
        (server, ("manufacturer",)),
    )
    model = _first(
        (home_assistant, ("model", "model_id")),
        (row, ("model", "ha_model")),
        (server, ("model", "model_id")),
    )
    hardware_version = _first(
        (home_assistant, ("hardware_version", "hw_version")),
        (row, ("hardware_version", "ha_hardware_version", "hw_version")),
        (server, ("hardware_version", "hw_version")),
    )
    home_assistant_firmware = _first(
        (
            home_assistant,
            ("firmware", "firmware_version", "sw_version", "software_version"),
        ),
        (row, ("home_assistant_firmware", "ha_firmware", "ha_software_version")),
    )
    server_firmware = _first(
        (row, ("server_firmware",)),
        (server, ("firmware", "firmware_version", "sw_version", "software_version")),
    )
    home_assistant_available = _first(
        (row, ("home_assistant_available", "ha_available", "ha_availability")),
        (home_assistant, ("available", "availability", "state")),
    )
    server_available = _first(
        (row, ("server_available", "platform_available")),
        (server, ("available", "availability")),
    )
    assignment_status = _first(
        (assignment, ("status",)),
        (row, ("billing_assignment_status", "assignment_status")),
    )
    assignment_conflict_count = _first(
        (assignment, ("conflict_count",)),
        (row, ("billing_conflict_count", "assignment_conflict_count")),
    )
    normalised_assignment_status = str(assignment_status or "").strip().casefold()
    assignment_conflict = normalised_assignment_status == "conflict"
    assignment_unassigned = normalised_assignment_status == "unassigned"
    tenant_status = _first(
        (row, ("billing_tenant_status", "tenant_status")),
        (tenant, ("status",)),
    )
    tenant_status_needs_attention = (
        str(tenant_status or "").strip().casefold() in {"inactive", "suspended"}
    )
    server_status = _first(
        (row, ("server_status", "outlet_status")),
        (server, ("server_status", "outlet_status", "status")),
    )
    server_status_needs_attention = (
        str(server_status or "").strip().casefold()
        in {"offline", "stale", "unavailable", "unknown"}
    )
    attention = (
        status != "matched"
        or _as_bool(home_assistant_available) is False
        or _as_bool(server_available) is False
        or server_status_needs_attention
        or assignment_conflict
        or assignment_unassigned
        or tenant_status_needs_attention
    )
    bay_code = _first(
        (row, ("bay_code",)),
        (bay, ("code", "bay_code", "name")),
        (server, ("bay_code",)),
    )
    if bay_code is None and bay_value is not None and not bay:
        bay_code = bay_value

    return {
        "status": status,
        "status_value": status_value,
        "match_basis": _first(
            (row, ("match_basis", "matched_by")),
        ),
        "ha_present": ha_present,
        "server_present": server_present,
        "device_name": device_name,
        "manufacturer": manufacturer,
        "model": model,
        "hardware_version": hardware_version,
        "home_assistant_firmware": home_assistant_firmware,
        "server_firmware": server_firmware,
        "home_assistant_available": home_assistant_available,
        "server_available": server_available,
        "home_assistant_device_id": _first(
            (row, ("home_assistant_device_id", "ha_device_id")),
            (home_assistant, ("device_id", "id")),
            (server, ("home_assistant_device_id",)),
        ),
        "server_device_id": _first(
            (row, ("server_device_id",)),
            (server, ("server_device_id", "device_id")),
        ),
        "outlet_id": _first(
            (row, ("outlet_id", "server_outlet_id")),
            (server, ("outlet_id", "id")),
        ),
        "server_status": server_status,
        "mapping_source": _first(
            (row, ("mapping_source",)),
            (server, ("mapping_source",)),
        ),
        "mapped_to_this_edge": _first(
            (row, ("mapped_to_this_edge",)),
            (server, ("mapped_to_this_edge",)),
        ),
        "bay_id": _first(
            (row, ("bay_id",)),
            (bay, ("id", "bay_id")),
            (server, ("bay_id",)),
        ),
        "bay_code": bay_code,
        "bay_level": _first(
            (row, ("bay_level",)),
            (bay, ("level", "bay_level")),
            (server, ("bay_level",)),
        ),
        "tenant_name": _first(
            (row, ("billing_tenant_name", "tenant_name")),
            (tenant, ("name", "display_name")),
            (assignment, ("tenant_name",)),
        ),
        "tenant_id": _first(
            (row, ("billing_tenant_id", "tenant_id")),
            (tenant, ("id", "tenant_id")),
            (assignment, ("tenant_id",)),
        ),
        "tenant_status": tenant_status,
        "assignment_status": assignment_status,
        "assignment_conflict_count": assignment_conflict_count,
        "assignment_source": _first(
            (assignment, ("source",)),
            (row, ("billing_assignment_source",)),
        ),
        "assignment_start": _first(
            (assignment, ("starts_on", "effective_from", "start_at", "starts_at")),
            (row, ("billing_starts_on", "tenant_effective_from", "effective_from")),
        ),
        "assignment_end": _first(
            (assignment, ("ends_on", "effective_to", "end_at", "ends_at")),
            (row, ("billing_ends_on", "tenant_effective_to", "effective_to")),
        ),
        "entity_ids": _first(
            (row, ("entity_ids",)),
            (home_assistant, ("entity_ids", "entities")),
        ),
        "energy_entity_id": _first(
            (row, ("energy_entity_id",)),
            (home_assistant, ("energy_entity_id",)),
            (server, ("energy_entity_id",)),
        ),
        "energy_entity_unique_id": _first(
            (row, ("energy_entity_unique_id",)),
            (home_assistant, ("energy_entity_unique_id", "entity_unique_id")),
            (server, ("energy_entity_unique_id",)),
        ),
        "home_assistant_last_seen_at": _first(
            (row, ("home_assistant_last_seen_at", "ha_last_seen_at")),
            (home_assistant, ("last_seen_at", "last_updated", "last_changed")),
        ),
        "server_last_seen_at": _first(
            (row, ("server_last_seen_at",)),
            (server, ("last_seen_at",)),
        ),
        "attention": attention,
    }


def _fact(label: str, value: Any, fallback: str) -> str:
    return (
        "<div class='fact'>"
        f"<dt>{_escape(label)}</dt><dd>{_escape(value, fallback)}</dd>"
        "</div>"
    )


def _badge(label: Any, kind: str) -> str:
    return f"<span class='badge badge-{kind}'>{_escape(label)}</span>"


def _device_table_row(view: Mapping[str, Any]) -> str:
    status = str(view["status"])
    status_label, status_kind = _RECONCILIATION_STATES.get(
        status,
        (_plain(view.get("status_value"), "Needs review"), "neutral"),
    )
    name = view.get("device_name")
    if not name:
        name = (
            view.get("outlet_id")
            or view.get("home_assistant_device_id")
            or "Unnamed device"
        )
    model_bits = [
        _plain(value, "")
        for value in (view.get("manufacturer"), view.get("model"))
        if _has_value(value)
    ]
    model_line = " ".join(model_bits)
    if _has_value(view.get("hardware_version")):
        model_line = (model_line + " · " if model_line else "") + (
            f"Hardware {_plain(view['hardware_version'])}"
        )

    availability_label, availability_kind = _availability(
        view.get("home_assistant_available"),
        present=bool(view.get("ha_present")),
    )
    ha_presence = _badge(
        "Present" if view.get("ha_present") else "Not found",
        "available" if view.get("ha_present") else "muted",
    )
    ha_availability = _badge(availability_label, availability_kind)

    server_lines = [_badge(status_label, status_kind)]
    if view.get("server_present"):
        server_description = " · ".join(
            _plain(value, "")
            for value in (view.get("outlet_id"), view.get("server_status"))
            if _has_value(value)
        )
        if server_description:
            server_lines.append(f"<span>{_escape(server_description)}</span>")
        if _has_value(view.get("server_last_seen_at")):
            server_lines.append(
                "<span class='secondary'>"
                f"Last seen {_escape(view['server_last_seen_at'])}"
                "</span>"
            )
        if view.get("server_available") is not None:
            server_available, server_available_kind = _availability(
                view.get("server_available"), present=True
            )
            server_lines.append(_badge(server_available, server_available_kind))
        mapping_bits = []
        mapping_source = str(view.get("mapping_source") or "").strip().casefold()
        if _has_value(view.get("mapping_source")):
            mapping_bits.append(f"Mapping: {_plain(view['mapping_source'])}")
        mapped_here = _as_bool(view.get("mapped_to_this_edge"))
        if mapped_here is True:
            mapping_bits.append("assigned to this Edge")
        elif mapped_here is False:
            mapping_bits.append(
                "not assigned" if mapping_source in {"", "none", "unmapped"}
                else "assigned elsewhere"
            )
        if mapping_bits:
            server_lines.append(
                f"<span class='secondary'>{_escape(' · '.join(mapping_bits))}</span>"
            )
    else:
        server_lines.append("<span class='secondary'>No server outlet</span>")
    if _has_value(view.get("match_basis")):
        server_lines.append(
            f"<span class='secondary'>Matched by {_escape(view['match_basis'])}</span>"
        )

    firmware = view.get("home_assistant_firmware")
    software_lines = [f"<strong>{_escape(firmware, 'Not reported')}</strong>"]
    server_firmware = view.get("server_firmware")
    if _has_value(server_firmware):
        software_lines.append(
            f"<span class='secondary'>Server record: {_escape(server_firmware)}</span>"
        )

    bay_lines = [f"<strong>{_escape(view.get('bay_code'), 'Unmapped')}</strong>"]
    if _has_value(view.get("bay_level")):
        bay_lines.append(
            f"<span class='secondary'>Level {_escape(view['bay_level'])}</span>"
        )

    tenant_name = view.get("tenant_name")
    assignment_status = view.get("assignment_status")
    normalised_assignment_status = str(assignment_status or "").strip().casefold()
    assignment_conflict = normalised_assignment_status == "conflict"
    if assignment_conflict:
        tenant_heading = "Assignment conflict"
    elif _has_value(tenant_name):
        tenant_heading = tenant_name
    elif normalised_assignment_status == "unassigned":
        tenant_heading = "Unassigned"
    else:
        tenant_heading = "Not reported"
    tenant_lines = [f"<strong>{_escape(tenant_heading)}</strong>"]
    if assignment_conflict and _has_value(view.get("assignment_conflict_count")):
        tenant_lines.append(
            "<span class='secondary'>"
            f"{_escape(view['assignment_conflict_count'])} conflicting assignments"
            "</span>"
        )
    assignment_bits = [
        _plain(value, "")
        for value in (assignment_status, view.get("tenant_status"))
        if _has_value(value)
    ]
    if assignment_bits:
        tenant_lines.append(
            f"<span class='secondary'>{_escape(' · '.join(assignment_bits))}</span>"
        )
    starts_on = view.get("assignment_start")
    ends_on = view.get("assignment_end")
    if _has_value(starts_on) and _has_value(ends_on):
        date_text = f"{_plain(starts_on)} to {_plain(ends_on)}"
    elif _has_value(starts_on):
        date_text = f"From {_plain(starts_on)}"
    elif _has_value(ends_on):
        date_text = f"Until {_plain(ends_on)}"
    else:
        date_text = (
            "No effective dates"
            if _has_value(assignment_status)
            else "Assignment details not reported"
        )
    tenant_lines.append(f"<span class='secondary'>{_escape(date_text)}</span>")
    if _has_value(view.get("assignment_source")):
        tenant_lines.append(
            f"<span class='secondary'>Source: {_escape(view['assignment_source'])}</span>"
        )

    detail_values = [
        ("HA device", view.get("home_assistant_device_id")),
        ("Server device", view.get("server_device_id")),
        ("Outlet", view.get("outlet_id")),
        ("Bay", view.get("bay_id")),
        ("Tenant", view.get("tenant_id")),
        ("Entities", view.get("entity_ids")),
        ("Energy entity", view.get("energy_entity_id")),
        ("Energy unique ID", view.get("energy_entity_unique_id")),
        ("HA last seen", view.get("home_assistant_last_seen_at")),
        ("Server last seen", view.get("server_last_seen_at")),
    ]
    detail_rows = "".join(
        f"<dt>{_escape(label)}</dt><dd>{_escape(value)}</dd>"
        for label, value in detail_values
        if _has_value(value)
    )
    details = (
        "<details><summary>View identifiers</summary>"
        f"<dl class='identifiers'>{detail_rows}</dl></details>"
        if detail_rows
        else "<span class='secondary'>No identifiers reported</span>"
    )

    return (
        f"<tr data-status='{status}' data-attention="
        f"'{'true' if view.get('attention') else 'false'}'>"
        "<td data-label='Device / model'>"
        f"<strong>{_escape(name)}</strong>"
        + (
            f"<span class='secondary'>{_escape(model_line)}</span>"
            if model_line
            else ""
        )
        + "</td>"
        "<td data-label='Home Assistant'><div class='cell-stack'>"
        f"{ha_presence}{ha_availability}</div></td>"
        "<td data-label='Server mapping / status'><div class='cell-stack'>"
        f"{''.join(server_lines)}</div></td>"
        "<td data-label='HA-reported software'><div class='cell-stack'>"
        f"{''.join(software_lines)}</div></td>"
        "<td data-label='Bay'><div class='cell-stack'>"
        f"{''.join(bay_lines)}</div></td>"
        "<td data-label='Current billing tenant'><div class='cell-stack'>"
        f"{''.join(tenant_lines)}</div></td>"
        f"<td data-label='Identifiers / details'>{details}</td>"
        "</tr>"
    )


def render_status_page(payload: Mapping[str, Any]) -> str:
    """Render a standalone, escaped Home Assistant ingress status page."""
    admin_portal_url = _safe_http_url(payload.get("admin_portal_url"))
    admin_portal_link = (
        "<a class='portal-link' href='"
        f"{html.escape(admin_portal_url, quote=True)}' target='_blank' "
        "rel='noopener noreferrer'>Open ParkPower Admin "
        "<span aria-hidden='true'>&nearr;</span></a>"
        if admin_portal_url
        else ""
    )
    rows_value = payload.get("device_rows")
    if isinstance(rows_value, Sequence) and not isinstance(rows_value, (str, bytes)):
        views = [_row_view(row) for row in rows_value]
    else:
        views = []
    home_assistant_count = sum(bool(view["ha_present"]) for view in views)
    server_count = sum(bool(view["server_present"]) for view in views)
    matched_count = sum(view["status"] == "matched" for view in views)
    attention_count = sum(bool(view["attention"]) for view in views)
    table_rows = "".join(_device_table_row(view) for view in views)

    connection_facts = "".join(
        (
            _fact("Status", payload.get("state"), "Unknown"),
            _fact("Organisation", payload.get("organisation_name"), "Not paired"),
            _fact("Site", payload.get("site_name"), "Not paired"),
            _fact("Last contact", payload.get("last_success_at"), "Never"),
            _fact("Last error", payload.get("last_error"), "None"),
        )
    )
    backup_facts = "".join(
        (
            _fact("Buffered delivery", "Diagnostics enabled", "Diagnostics enabled"),
            _fact("Backup", payload.get("backup_state"), "Idle"),
            _fact("Last backup", payload.get("last_backup_at"), "Never"),
            _fact("Backup error", payload.get("last_backup_error"), "None"),
        )
    )
    version_facts = "".join(
        (
            _fact("Edge agent", payload.get("agent_version"), "Not reported"),
            _fact(
                "Home Assistant",
                payload.get("home_assistant_version"),
                "Not reported",
            ),
            _fact(
                "Server snapshot",
                payload.get("server_snapshot_at"),
                "Not received",
            ),
            _fact(
                "HA inventory",
                payload.get("last_inventory_sync_at"),
                "Not synced",
            ),
            _fact(
                "Compared",
                payload.get("device_compared_at"),
                "Not compared yet",
            ),
        )
    )
    metrics = "".join(
        (
            f"<article class='metric'><span>HA devices</span><strong>{home_assistant_count}</strong></article>",
            f"<article class='metric'><span>Server outlets</span><strong>{server_count}</strong></article>",
            f"<article class='metric'><span>Mapped in both</span><strong>{matched_count}</strong></article>",
            f"<article class='metric metric-attention'><span>Needs attention</span><strong>{attention_count}</strong></article>",
        )
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>ParkPower Edge</title>
  <style>
    :root {{
      color-scheme: light dark;
      --page: #f4f7f8;
      --surface: #ffffff;
      --surface-soft: #f8fafb;
      --text: #142126;
      --muted: #66777e;
      --line: #dbe3e6;
      --brand: #087f5b;
      --brand-soft: #dff5ec;
      --warning: #9a6700;
      --warning-soft: #fff2c7;
      --danger: #b42318;
      --danger-soft: #fee4e2;
      --shadow: 0 12px 30px rgba(26, 45, 52, .08);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--page);
      color: var(--text);
      font: 15px/1.5 system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }}
    main {{ width: min(1440px, 100%); margin: 0 auto; padding: 28px; }}
    h1, h2, h3, p {{ margin-top: 0; }}
    h1 {{ margin-bottom: 4px; font-size: clamp(1.75rem, 4vw, 2.4rem); }}
    h2 {{ margin-bottom: 14px; font-size: 1.25rem; }}
    .eyebrow {{ color: var(--brand); font-size: .76rem; font-weight: 750; letter-spacing: .1em; text-transform: uppercase; }}
    .lede, .secondary, .table-meta {{ color: var(--muted); }}
    .lede {{ margin-bottom: 0; }}
    .page-header {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 20px; margin-bottom: 24px; }}
    .portal-link {{ display: inline-flex; align-items: center; gap: 6px; flex: 0 0 auto; padding: 10px 14px; border-radius: 10px; background: var(--brand); color: #fff; font-weight: 750; text-decoration: none; box-shadow: var(--shadow); }}
    .portal-link:hover {{ filter: brightness(.94); }}
    .portal-link:focus-visible {{ outline: 3px solid color-mix(in srgb, var(--brand) 30%, transparent); outline-offset: 3px; }}
    .summary-grid {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px; margin-bottom: 28px; }}
    .panel, .table-panel {{ background: var(--surface); border: 1px solid var(--line); border-radius: 16px; box-shadow: var(--shadow); }}
    .panel {{ padding: 20px; }}
    dl {{ margin: 0; }}
    .fact {{ display: grid; grid-template-columns: minmax(7rem, .8fr) minmax(0, 1.2fr); gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--line); }}
    .fact:last-child {{ border-bottom: 0; }}
    .fact dt {{ color: var(--muted); }}
    .fact dd {{ margin: 0; overflow-wrap: anywhere; font-weight: 600; }}
    .section-heading {{ display: flex; align-items: end; justify-content: space-between; gap: 20px; margin-bottom: 14px; }}
    .section-heading h2, .section-heading p {{ margin-bottom: 0; }}
    .metrics {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }}
    .metric {{ background: var(--surface); border: 1px solid var(--line); border-radius: 14px; padding: 16px; display: flex; align-items: center; justify-content: space-between; gap: 12px; }}
    .metric span {{ color: var(--muted); font-weight: 650; }}
    .metric strong {{ font-size: 1.8rem; line-height: 1; }}
    .metric-attention strong {{ color: var(--warning); }}
    .table-panel {{ overflow: hidden; }}
    .controls {{ display: grid; grid-template-columns: minmax(15rem, 1fr) minmax(12rem, .35fr); gap: 12px; padding: 16px; border-bottom: 1px solid var(--line); }}
    label {{ display: grid; gap: 6px; color: var(--muted); font-size: .8rem; font-weight: 650; }}
    input, select {{ width: 100%; min-height: 42px; padding: 9px 11px; border: 1px solid var(--line); border-radius: 9px; background: var(--surface); color: var(--text); font: inherit; }}
    input:focus, select:focus {{ outline: 3px solid color-mix(in srgb, var(--brand) 20%, transparent); border-color: var(--brand); }}
    .table-meta {{ padding: 10px 16px; font-size: .84rem; border-bottom: 1px solid var(--line); }}
    .table-scroll {{ overflow-x: auto; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 1180px; }}
    th, td {{ padding: 14px 12px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--line); }}
    th {{ background: var(--surface-soft); color: var(--muted); font-size: .76rem; letter-spacing: .02em; }}
    tbody tr:last-child td {{ border-bottom: 0; }}
    tbody tr:hover {{ background: color-mix(in srgb, var(--brand) 4%, var(--surface)); }}
    td strong, td .secondary {{ display: block; overflow-wrap: anywhere; }}
    td .secondary {{ margin-top: 3px; font-size: .82rem; }}
    .cell-stack {{ display: flex; flex-direction: column; align-items: flex-start; gap: 6px; }}
    .badge {{ display: inline-flex; width: fit-content; padding: 3px 8px; border-radius: 999px; font-size: .74rem; font-weight: 750; white-space: nowrap; }}
    .badge-matched, .badge-available {{ color: var(--brand); background: var(--brand-soft); }}
    .badge-warning {{ color: var(--warning); background: var(--warning-soft); }}
    .badge-danger, .badge-unavailable {{ color: var(--danger); background: var(--danger-soft); }}
    .badge-neutral, .badge-muted {{ color: var(--muted); background: var(--surface-soft); border: 1px solid var(--line); }}
    details summary {{ color: var(--brand); cursor: pointer; font-weight: 650; white-space: nowrap; }}
    .identifiers {{ margin-top: 8px; display: grid; grid-template-columns: max-content minmax(9rem, 1fr); gap: 4px 8px; font-size: .75rem; }}
    .identifiers dt {{ color: var(--muted); }}
    .identifiers dd {{ margin: 0; overflow-wrap: anywhere; }}
    .empty {{ padding: 36px 16px; text-align: center; color: var(--muted); }}
    [hidden] {{ display: none !important; }}
    @media (max-width: 980px) {{
      .summary-grid {{ grid-template-columns: 1fr 1fr; }}
      .summary-grid .panel:last-child {{ grid-column: 1 / -1; }}
      .metrics {{ grid-template-columns: 1fr 1fr; }}
    }}
    @media (max-width: 720px) {{
      main {{ padding: 20px 12px; }}
      .page-header {{ align-items: stretch; flex-direction: column; }}
      .portal-link {{ justify-content: center; width: 100%; }}
      .summary-grid, .metrics, .controls {{ grid-template-columns: 1fr; }}
      .summary-grid .panel:last-child {{ grid-column: auto; }}
      .section-heading {{ align-items: flex-start; flex-direction: column; gap: 4px; }}
      .table-scroll {{ overflow: visible; }}
      table, tbody, tr, td {{ display: block; min-width: 0; width: 100%; }}
      thead {{ display: none; }}
      tbody {{ padding: 12px; }}
      tbody tr {{ margin-bottom: 12px; padding: 12px; border: 1px solid var(--line); border-radius: 12px; background: var(--surface); }}
      tbody tr:last-child {{ margin-bottom: 0; }}
      td {{ display: grid; grid-template-columns: minmax(7.5rem, .65fr) minmax(0, 1.35fr); gap: 12px; padding: 10px 0; }}
      td::before {{ content: attr(data-label); color: var(--muted); font-size: .76rem; font-weight: 700; }}
    }}
    @media (prefers-color-scheme: dark) {{
      :root {{
        --page: #101719;
        --surface: #172125;
        --surface-soft: #1d292d;
        --text: #eef5f3;
        --muted: #a7b8bd;
        --line: #314147;
        --brand: #66ddb5;
        --brand-soft: #153e32;
        --warning: #ffd166;
        --warning-soft: #493b17;
        --danger: #ff9b91;
        --danger-soft: #4b2524;
        --shadow: none;
      }}
    }}
  </style>
</head>
<body>
  <main>
    <header class="page-header">
      <div>
        <p class="eyebrow">Home Assistant ingress</p>
        <h1>ParkPower Edge</h1>
        <p class="lede">Connection, backup and device reconciliation status for this Edge installation.</p>
      </div>
      {admin_portal_link}
    </header>

    <section class="summary-grid" aria-label="Agent summary">
      <article class="panel"><h2>Connection</h2><dl>{connection_facts}</dl></article>
      <article class="panel"><h2>Delivery &amp; backup</h2><dl>{backup_facts}</dl></article>
      <article class="panel"><h2>Versions &amp; snapshots</h2><dl>{version_facts}</dl></article>
    </section>

    <section aria-labelledby="devices-heading">
      <div class="section-heading">
        <div><p class="eyebrow">Cross-system inventory</p><h2 id="devices-heading">Device reconciliation</h2></div>
        <p>Compare what Home Assistant can see with the ParkPower server mapping.</p>
      </div>
      <div class="metrics">{metrics}</div>
      <div class="table-panel">
        <div class="controls">
          <label for="device-search">Search devices
            <input id="device-search" type="search" placeholder="Device, bay, tenant or identifier" autocomplete="off">
          </label>
          <label for="status-filter">Filter status
            <select id="status-filter">
              <option value="">All reconciliation states</option>
              <option value="matched">Matched</option>
              <option value="attention">Needs attention</option>
              <option value="mapped_elsewhere">Mapped elsewhere</option>
              <option value="mapping_mismatch">Mapping mismatch</option>
              <option value="server_only">Server only</option>
              <option value="home_assistant_only">Home Assistant only</option>
            </select>
          </label>
        </div>
        <div class="table-meta" id="table-count" aria-live="polite">{len(views)} of {len(views)} devices</div>
        <div class="table-scroll">
          <table>
            <thead><tr>
              <th>Device / model</th>
              <th>HA presence / availability</th>
              <th>Server mapping / status</th>
              <th>HA-reported software</th>
              <th>Bay</th>
              <th>Current billing tenant / effective dates</th>
              <th>Identifiers / details</th>
            </tr></thead>
            <tbody id="device-rows">{table_rows}</tbody>
          </table>
        </div>
        <p class="empty" id="empty-state"{" hidden" if views else ""}>{"No matching devices." if views else "No device comparison has been received yet."}</p>
      </div>
    </section>
  </main>
  <script>
    (() => {{
      const search = document.getElementById('device-search');
      const filter = document.getElementById('status-filter');
      const rows = Array.from(document.querySelectorAll('#device-rows tr'));
      const count = document.getElementById('table-count');
      const empty = document.getElementById('empty-state');
      const applyFilters = () => {{
        const query = search.value.trim().toLocaleLowerCase();
        const selected = filter.value;
        let visible = 0;
        rows.forEach((row) => {{
          const status = row.dataset.status;
          const statusMatches = !selected ||
            (selected === 'attention' ? row.dataset.attention === 'true' : status === selected);
          const textMatches = !query || row.textContent.toLocaleLowerCase().includes(query);
          row.hidden = !(statusMatches && textMatches);
          if (!row.hidden) visible += 1;
        }});
        count.textContent = `${{visible}} of ${{rows.length}} devices`;
        empty.textContent = rows.length ? 'No matching devices.' : 'No device comparison has been received yet.';
        empty.hidden = visible !== 0;
      }};
      search.addEventListener('input', applyFilters);
      filter.addEventListener('change', applyFilters);
      applyFilters();
    }})();
  </script>
</body>
</html>"""


def start_status_server(status: AgentStatus, port: int = 8099) -> Thread:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.partition("?")[0].rstrip("/")
            if path == "/health":
                body = json.dumps(status.health_payload()).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
            else:
                body = render_status_page(status.payload()).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread
