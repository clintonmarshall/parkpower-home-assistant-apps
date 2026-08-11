"""Pure reconciliation of ParkPower outlet mappings and HA device inventory."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any


MATCH_BASES = (
    "device_id",
    "entity_registry_id",
    "entity_unique_id",
    "entity_id",
)
METER_DEVICE_CLASSES = {"energy", "power", "voltage", "current"}


def _text(value: object) -> str | None:
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _values(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, (str, bytes)):
        text = _text(value)
        return {text} if text else set()
    if isinstance(value, Mapping):
        values: set[str] = set()
        for item in value.values():
            values.update(_values(item))
        return values
    if isinstance(value, Iterable):
        values = set()
        for item in value:
            values.update(_values(item))
        return values
    text = _text(value)
    return {text} if text else set()


def _first(items: Iterable[Mapping[str, Any]], *keys: str) -> Any:
    for item in items:
        for key in keys:
            value = item.get(key)
            if value is not None and value != "":
                return value
    return None


def _entity_available(entity: Mapping[str, Any]) -> bool | None:
    if "available" in entity:
        value = entity.get("available")
        if isinstance(value, bool):
            return value
        if value is not None:
            return str(value).strip().casefold() in {"1", "true", "yes", "on"}
    state = _text(entity.get("state"))
    if state is None:
        return None
    return state.casefold() not in {"unknown", "unavailable"}


def _device_available(entities: list[Mapping[str, Any]]) -> bool | None:
    values = [_entity_available(entity) for entity in entities]
    if any(value is True for value in values):
        return True
    if any(value is False for value in values):
        return False
    return None


def _latest(items: Iterable[Mapping[str, Any]], *keys: str) -> Any:
    values = [
        value
        for item in items
        for key in keys
        if (value := item.get(key)) is not None
    ]
    if not values:
        return None
    # Inventory timestamps are ISO-8601 strings. String conversion also keeps
    # this helper deterministic for datetime values supplied by unit callers.
    return max(values, key=str)


@dataclass(frozen=True)
class _HomeAssistantDevice:
    key: str
    identifiers: dict[str, set[str]]
    snapshot: dict[str, Any]
    is_meter_device: bool


def _home_assistant_devices(
    local_entities: Iterable[Mapping[str, Any]],
) -> list[_HomeAssistantDevice]:
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for position, entity in enumerate(local_entities):
        device_id = _text(entity.get("device_id"))
        if device_id:
            key = f"device:{device_id}"
        else:
            registry_id = _text(entity.get("entity_registry_id"))
            unique_id = _text(entity.get("entity_unique_id"))
            entity_id = _text(entity.get("entity_id"))
            fallback = registry_id or unique_id or entity_id or str(position)
            key = f"entity:{fallback}"
        groups[key].append(entity)

    devices: list[_HomeAssistantDevice] = []
    for key in sorted(groups):
        entities = sorted(
            groups[key],
            key=lambda item: _text(item.get("entity_id")) or "",
        )
        device_id = _text(_first(entities, "device_id"))
        entity_ids = sorted(
            value
            for entity in entities
            if (value := _text(entity.get("entity_id")))
        )
        registry_ids = sorted(
            value
            for entity in entities
            if (value := _text(entity.get("entity_registry_id")))
        )
        unique_ids = sorted(
            value
            for entity in entities
            if (value := _text(entity.get("entity_unique_id")))
        )
        states = {
            entity_id: entity.get("state")
            for entity in entities
            if (entity_id := _text(entity.get("entity_id")))
        }
        available = _device_available(entities)
        snapshot = {
            "device_id": device_id,
            "device_name": _first(entities, "device_name"),
            "available": available,
            "manufacturer": _first(entities, "manufacturer"),
            "model": _first(entities, "model"),
            "sw_version": _first(entities, "sw_version"),
            "hw_version": _first(entities, "hw_version"),
            "last_seen_at": _latest(
                entities,
                "last_seen_at",
                "last_updated",
                "last_changed",
            ),
            "entity_ids": entity_ids,
            "entity_registry_ids": registry_ids,
            "entity_unique_ids": unique_ids,
            "states": states,
            "entities": deepcopy(entities),
        }
        devices.append(
            _HomeAssistantDevice(
                key=key,
                identifiers={
                    "device_id": {device_id} if device_id else set(),
                    "entity_registry_id": set(registry_ids),
                    "entity_unique_id": set(unique_ids),
                    "entity_id": set(entity_ids),
                },
                snapshot=snapshot,
                is_meter_device=any(
                    _text(entity.get("domain")) == "sensor"
                    and (_text(entity.get("device_class")) or "").casefold()
                    in METER_DEVICE_CLASSES
                    for entity in entities
                ),
            )
        )
    return devices


def group_home_assistant_entities(
    local_entities: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Return the public, deterministic HA device snapshots used by comparison."""

    return [deepcopy(device.snapshot) for device in _home_assistant_devices(local_entities)]


def _server_identifiers(server: Mapping[str, Any]) -> dict[str, set[str]]:
    nested = server.get("stable_mapping_ids")
    stable = nested if isinstance(nested, Mapping) else {}

    def collect(*keys: str) -> set[str]:
        result: set[str] = set()
        for source in (server, stable):
            for key in keys:
                result.update(_values(source.get(key)))
        return result

    device_ids = collect(
        "home_assistant_device_id",
        "reset_button_device_id",
        "ha_device_id",
        "device_id",
        "device_ids",
    )
    registry_ids = collect(
        "energy_entity_registry_id",
        "reset_button_entity_registry_id",
        "entity_registry_id",
        "entity_registry_ids",
    )
    unique_ids = collect(
        "energy_entity_unique_id",
        "reset_button_entity_unique_id",
        "entity_unique_id",
        "entity_unique_ids",
    )
    entity_ids = collect(
        "energy_entity_id",
        "reset_button_entity_id",
        "switch_entity_id",
        "power_entity_id",
        "voltage_entity_id",
        "current_entity_id",
        "entity_id",
        "entity_ids",
        "operational_entity_ids",
    )
    entities = server.get("entities")
    if isinstance(entities, Iterable) and not isinstance(entities, (str, bytes, Mapping)):
        for entity in entities:
            if not isinstance(entity, Mapping):
                continue
            registry_ids.update(_values(entity.get("entity_registry_id")))
            unique_ids.update(_values(entity.get("entity_unique_id")))
            entity_ids.update(_values(entity.get("entity_id")))
            device_ids.update(_values(entity.get("device_id")))
    return {
        "device_id": device_ids,
        "entity_registry_id": registry_ids,
        "entity_unique_id": unique_ids,
        "entity_id": entity_ids,
    }


def _match_device(
    identifiers: Mapping[str, set[str]],
    devices: list[_HomeAssistantDevice],
    *,
    primary_device_id: str | None,
) -> tuple[
    _HomeAssistantDevice | None,
    str | None,
    list[_HomeAssistantDevice],
]:
    chosen: _HomeAssistantDevice | None = None
    chosen_basis: str | None = None
    resolved: dict[str, _HomeAssistantDevice] = {}
    for basis in MATCH_BASES:
        wanted = identifiers.get(basis) or set()
        if not wanted:
            continue
        candidates = [
            device
            for device in devices
            if wanted.intersection(device.identifiers[basis])
        ]
        if candidates:
            candidates.sort(
                key=lambda device: (
                    0
                    if primary_device_id
                    and device.snapshot.get("device_id") == primary_device_id
                    else 1,
                    device.key,
                )
            )
            for candidate in candidates:
                resolved[candidate.key] = candidate
            if chosen is None:
                chosen = candidates[0]
                chosen_basis = basis
    return chosen, chosen_basis, [resolved[key] for key in sorted(resolved)]


def _primary_server_device_id(server: Mapping[str, Any]) -> str | None:
    nested = server.get("stable_mapping_ids")
    stable = nested if isinstance(nested, Mapping) else {}
    return _text(
        server.get("home_assistant_device_id")
        or stable.get("home_assistant_device_id")
        or server.get("device_id")
        or stable.get("device_id")
    )


def _mapped_elsewhere(server: Mapping[str, Any]) -> bool:
    mapping_source = (_text(server.get("mapping_source")) or "").casefold()
    return (
        server.get("mapped_to_this_edge") is False
        and mapping_source not in {"", "none", "unmapped"}
    )


def _server_available(server: Mapping[str, Any]) -> bool | None:
    available = server.get("available")
    if isinstance(available, bool):
        return available
    normalised = (_text(available) or "").casefold()
    if normalised in {"1", "true", "yes", "available"}:
        return True
    if normalised in {"0", "false", "no", "unavailable"}:
        return False
    # The outlet status stored by ParkPower is a last-observed server value,
    # not a live probe of this Home Assistant device. Keep it separate rather
    # than translating online/stale/offline into an availability claim.
    return None


def _firmware(source: Mapping[str, Any]) -> Any:
    for key in ("firmware_version", "sw_version", "firmware"):
        value = source.get(key)
        if isinstance(value, Mapping):
            value = value.get("version") or value.get("sw_version")
        if value is not None and value != "":
            return value
    return None


def _comparison_row(
    server: Mapping[str, Any] | None,
    device: _HomeAssistantDevice | None,
    *,
    status: str,
    match_basis: str | None,
    candidates: list[_HomeAssistantDevice] | None = None,
) -> dict[str, Any]:
    server_snapshot = deepcopy(dict(server)) if server is not None else None
    ha_snapshot = deepcopy(device.snapshot) if device is not None else None
    server = server or {}
    ha = device.snapshot if device is not None else {}
    billing = server.get("billing_assignment")
    billing_snapshot = deepcopy(billing) if isinstance(billing, Mapping) else None
    tenant = billing.get("tenant") if isinstance(billing, Mapping) else None
    tenant = tenant if isinstance(tenant, Mapping) else {}
    server_status = server.get("server_status", server.get("status"))
    server_device_id = (
        server.get("home_assistant_device_id")
        or (
            server.get("stable_mapping_ids", {}).get("home_assistant_device_id")
            if isinstance(server.get("stable_mapping_ids"), Mapping)
            else None
        )
    )
    entity_ids = list(ha.get("entity_ids") or [])
    display_name = (
        server.get("display_name")
        or ha.get("device_name")
        or server_device_id
        or ha.get("device_id")
        or (entity_ids[0] if entity_ids else None)
    )
    bay = server.get("bay")
    if not isinstance(bay, Mapping) and any(
        server.get(key) is not None for key in ("bay_id", "bay_code", "bay_level")
    ):
        bay = {
            "id": server.get("bay_id"),
            "code": server.get("bay_code"),
            "level": server.get("bay_level"),
        }
    candidate_snapshots = [
        deepcopy(candidate.snapshot) for candidate in (candidates or [])
    ]
    conflicting_device_ids = [
        candidate.snapshot.get("device_id")
        or (candidate.snapshot.get("entity_ids") or [candidate.key])[0]
        for candidate in (candidates or [])
    ]
    return {
        "status": status,
        "match_basis": match_basis,
        "outlet_id": server.get("outlet_id"),
        "display_name": display_name,
        "bay": deepcopy(bay),
        "bay_id": (bay or {}).get("id") if isinstance(bay, Mapping) else None,
        "bay_code": (bay or {}).get("code") if isinstance(bay, Mapping) else None,
        "bay_level": (bay or {}).get("level") if isinstance(bay, Mapping) else None,
        "mapping_source": server.get("mapping_source"),
        "mapped_to_this_edge": server.get("mapped_to_this_edge"),
        "server_device_id": server_device_id,
        "home_assistant_device_id": ha.get("device_id"),
        "server_status": server_status,
        "server_available": _server_available(server),
        "home_assistant_available": ha.get("available"),
        "server_last_seen_at": server.get("last_seen_at"),
        "home_assistant_last_seen_at": ha.get("last_seen_at"),
        "server_firmware": _firmware(server),
        "home_assistant_firmware": ha.get("sw_version"),
        "manufacturer": ha.get("manufacturer"),
        "model": ha.get("model"),
        "hardware_version": ha.get("hw_version"),
        "relay_state": server.get("relay_state"),
        "relay_state_changed_at": server.get("relay_state_changed_at"),
        "billing_assignment": billing_snapshot,
        "billing_assignment_status": (
            billing.get("status") if isinstance(billing, Mapping) else None
        ),
        "billing_tenant_id": tenant.get("id"),
        "billing_tenant_name": tenant.get("name"),
        "billing_tenant_status": tenant.get("status"),
        "entity_ids": entity_ids,
        "identity_conflict": len(candidate_snapshots) > 1,
        "conflicting_home_assistant_device_ids": (
            conflicting_device_ids if len(candidate_snapshots) > 1 else []
        ),
        "home_assistant_candidates": (
            candidate_snapshots if len(candidate_snapshots) > 1 else []
        ),
        "server": server_snapshot,
        "home_assistant": ha_snapshot,
    }


def compare_devices(
    server_devices: Iterable[Mapping[str, Any]],
    local_entities: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Compare server outlet mappings with the current HA device inventory.

    Matching uses the most stable available identifier in this order: Home
    Assistant device ID, entity-registry ID, entity unique ID, then entity ID.
    Inputs are not modified and output order follows the server snapshot, with
    unmatched HA meter devices appended in deterministic device order.
    """

    servers = list(server_devices)
    devices = _home_assistant_devices(local_entities)
    matches: list[
        tuple[
            _HomeAssistantDevice | None,
            str | None,
            list[_HomeAssistantDevice],
        ]
    ] = []
    server_identifiers: list[dict[str, set[str]]] = []
    for server in servers:
        identifiers = _server_identifiers(server)
        server_identifiers.append(identifiers)
        matches.append(
            _match_device(
                identifiers,
                devices,
                primary_device_id=_primary_server_device_id(server),
            )
        )

    candidates_by_device: dict[str, list[int]] = defaultdict(list)
    for index, (_device, _basis, candidates) in enumerate(matches):
        for candidate in candidates:
            candidates_by_device[candidate.key].append(index)

    rows: list[dict[str, Any]] = []
    represented_device_keys: set[str] = set()
    for index, server in enumerate(servers):
        device, basis, candidates = matches[index]
        represented_device_keys.update(candidate.key for candidate in candidates)
        duplicate_mapping = bool(
            device is not None
            and len(candidates_by_device.get(device.key, [])) > 1
        )
        mapping_source = (
            _text(server.get("mapping_source")) or ""
        ).casefold()
        unmapped_local_conflict = bool(
            device is not None
            and (
                mapping_source in {"none", "unmapped"}
                or server.get("mapped_to_this_edge") is False
            )
        )
        if _mapped_elsewhere(server):
            status = "mapped_elsewhere"
        elif device is None:
            status = "server_only"
        elif len(candidates) > 1 or duplicate_mapping or unmapped_local_conflict:
            status = "mapping_mismatch"
        else:
            configured_device_ids = server_identifiers[index]["device_id"]
            local_device_id = _text(device.snapshot.get("device_id"))
            if (
                configured_device_ids
                and local_device_id
                and local_device_id not in configured_device_ids
            ):
                status = "mapping_mismatch"
            else:
                status = "matched"
        rows.append(
            _comparison_row(
                server,
                device,
                status=status,
                match_basis=basis,
                candidates=candidates,
            )
        )

    for device in devices:
        if device.key in represented_device_keys or not device.is_meter_device:
            continue
        rows.append(
            _comparison_row(
                None,
                device,
                status="home_assistant_only",
                match_basis=None,
                candidates=[device],
            )
        )
    return rows
