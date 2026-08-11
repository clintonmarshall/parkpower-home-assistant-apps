import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import re
from urllib.parse import urlsplit, urlunsplit

import httpx
import websockets
from websockets.exceptions import WebSocketException

from .config import AgentConfig


PARKPOWER_ID_PATTERN = re.compile(r"^[0-9A-F]{6}$")


@dataclass(frozen=True)
class HomeAssistantInfo:
    version: str | None
    installation_type: str | None
    error: str | None = None


def _endpoint(config: AgentConfig, path: str) -> str:
    return f"{config.home_assistant_url.rstrip('/')}/{path.lstrip('/')}"


def _headers(config: AgentConfig) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.home_assistant_token}",
        "Content-Type": "application/json",
    }


async def read_home_assistant_info(config: AgentConfig) -> HomeAssistantInfo:
    if not config.home_assistant_url or not config.home_assistant_token:
        return HomeAssistantInfo(
            version=None,
            installation_type=None,
            error="Home Assistant URL/token is not configured",
        )
    endpoint = _endpoint(config, "config")
    try:
        async with httpx.AsyncClient(
            timeout=15,
            verify=config.verify_tls,
        ) as client:
            response = await client.get(
                endpoint,
                headers=_headers(config),
            )
            response.raise_for_status()
            result = response.json()
        return HomeAssistantInfo(
            version=result.get("version"),
            installation_type=result.get("installation_type"),
        )
    except (httpx.HTTPError, ValueError) as exc:
        return HomeAssistantInfo(
            version=None,
            installation_type=None,
            error=f"Home Assistant probe failed: {type(exc).__name__}",
        )


async def read_states(config: AgentConfig) -> list[dict]:
    async with httpx.AsyncClient(timeout=20, verify=config.verify_tls) as client:
        response = await client.get(
            _endpoint(config, "states"),
            headers=_headers(config),
        )
        response.raise_for_status()
        return response.json()


async def read_registry_inventory(
    config: AgentConfig,
) -> tuple[list[dict], list[dict]]:
    parsed = urlsplit(config.home_assistant_url)
    if config.supervisor_mode:
        path = parsed.path.removesuffix("/api") + "/websocket"
    else:
        path = parsed.path.rstrip("/") + "/websocket"
    websocket_url = urlunsplit(
        (
            "wss" if parsed.scheme == "https" else "ws",
            parsed.netloc,
            path,
            "",
            "",
        )
    )
    async with websockets.connect(
        websocket_url,
        open_timeout=20,
        close_timeout=5,
    ) as socket:
        await socket.recv()
        await socket.send(
            json.dumps(
                {
                    "type": "auth",
                    "access_token": config.home_assistant_token,
                }
            )
        )
        authenticated = json.loads(await socket.recv())
        if authenticated.get("type") != "auth_ok":
            raise RuntimeError("Home Assistant registry authentication failed")
        results = []
        for message_id, command in enumerate(
            ("config/entity_registry/list", "config/device_registry/list"),
            start=1,
        ):
            await socket.send(
                json.dumps({"id": message_id, "type": command})
            )
            response = json.loads(await socket.recv())
            if not response.get("success"):
                raise RuntimeError(f"Home Assistant denied {command}")
            results.append(response.get("result") or [])
    return results[0], results[1]


def _normalise_parkpower_id(value: object) -> str | None:
    candidate = re.sub(r"[\s:-]", "", str(value or "").strip().upper())
    return candidate if PARKPOWER_ID_PATTERN.fullmatch(candidate) else None


def _parkpower_ids_by_device(
    states: list[dict],
    entity_by_id: dict[str, dict],
    device_by_id: dict[str, dict],
) -> dict[str, str]:
    """Resolve only unambiguous firmware or ParkPower-owned device identities."""
    candidates: dict[str, set[str]] = {}

    def add(device_id: object, value: object) -> None:
        normalised = _normalise_parkpower_id(value)
        if device_id and normalised:
            candidates.setdefault(str(device_id), set()).add(normalised)

    for device_id, device in device_by_id.items():
        for identifier in device.get("identifiers") or []:
            if (
                isinstance(identifier, (list, tuple))
                and len(identifier) == 2
                and str(identifier[0]).casefold() == "parkpower_ble"
            ):
                add(device_id, identifier[1])

    for state in states:
        entity_id = str(state.get("entity_id") or "")
        registry = entity_by_id.get(entity_id) or {}
        attributes = state.get("attributes") or {}
        original_name = str(registry.get("original_name") or "").strip().casefold()
        friendly_name = str(attributes.get("friendly_name") or "").strip().casefold()
        is_identity_sensor = (
            original_name == "parkpower id"
            or friendly_name.endswith(" parkpower id")
            or entity_id.endswith("_parkpower_id")
        )
        if is_identity_sensor:
            add(registry.get("device_id"), state.get("state"))

    return {
        device_id: next(iter(values))
        for device_id, values in candidates.items()
        if len(values) == 1
    }


async def read_inventory(config: AgentConfig) -> list[dict]:
    states = await read_states(config)
    try:
        entity_registry, device_registry = await read_registry_inventory(config)
    except (OSError, RuntimeError, TimeoutError, WebSocketException):
        entity_registry, device_registry = [], []
    entity_by_id = {
        str(item.get("entity_id")): item for item in entity_registry
    }
    device_by_id = {
        str(item.get("id")): item for item in device_registry
    }
    parkpower_ids = _parkpower_ids_by_device(
        states,
        entity_by_id,
        device_by_id,
    )
    inventory = []
    for state in states:
        entity_id = str(state.get("entity_id") or "")
        domain, separator, _ = entity_id.partition(".")
        if not separator or domain not in {"sensor", "switch", "button"}:
            continue
        attributes = state.get("attributes") or {}
        registry = entity_by_id.get(entity_id) or {}
        device = device_by_id.get(str(registry.get("device_id"))) or {}
        current_state = state.get("state")
        device_class = str(attributes.get("device_class") or "").casefold()
        name = str(attributes.get("friendly_name") or "")
        if domain == "sensor" and device_class not in {
            "energy",
            "power",
            "voltage",
            "current",
        }:
            continue
        if domain == "button" and "reset meter reading" not in (
            f"{name} {entity_id}".replace("_", " ").casefold()
        ):
            continue
        inventory.append(
            {
                "entity_id": entity_id,
                "domain": domain,
                "device_class": device_class or None,
                "state_class": attributes.get("state_class"),
                "unit_of_measurement": attributes.get("unit_of_measurement"),
                "friendly_name": name or None,
                "entity_registry_id": registry.get("id") or registry.get("entity_id"),
                "entity_unique_id": registry.get("unique_id"),
                "integration_domain": registry.get("platform"),
                "device_id": registry.get("device_id"),
                "device_name": device.get("name_by_user") or device.get("name"),
                "parkpower_id": parkpower_ids.get(
                    str(registry.get("device_id"))
                ),
                # These fields are intentionally local-only. ParkPowerClient filters
                # inventory uploads back to the server's InventoryEntity contract.
                "state": current_state,
                "available": (
                    current_state is not None
                    and str(current_state).casefold()
                    not in {"unknown", "unavailable"}
                ),
                "manufacturer": device.get("manufacturer"),
                "model": device.get("model"),
                "sw_version": device.get("sw_version"),
                "hw_version": device.get("hw_version"),
                "last_seen_at": (
                    state.get("last_updated")
                    or state.get("last_changed")
                    or datetime.now(timezone.utc).isoformat()
                ),
            }
        )
    return inventory


def _decimal_state(state: dict | None) -> Decimal | None:
    if not state or state.get("state") in {None, "unknown", "unavailable"}:
        return None
    try:
        return Decimal(str(state["state"]))
    except (InvalidOperation, ValueError):
        return None


def _energy_kwh(state: dict | None) -> Decimal | None:
    value = _decimal_state(state)
    if value is None:
        return None
    unit = str((state or {}).get("attributes", {}).get("unit_of_measurement") or "kWh")
    if unit.casefold() == "wh":
        return value / Decimal("1000")
    if unit.casefold() == "mwh":
        return value * Decimal("1000")
    return value


async def read_meter_readings(
    config: AgentConfig,
    outlets: list[dict],
) -> list[dict]:
    states = {
        state["entity_id"]: state for state in await read_states(config)
    }
    observed_at = datetime.now(timezone.utc).isoformat()
    readings = []
    for outlet in outlets:
        energy = states.get(outlet["energy_entity_id"])
        energy_kwh = _energy_kwh(energy)
        if energy_kwh is None:
            continue
        readings.append(
            {
                "outlet_id": outlet["outlet_id"],
                "read_at": observed_at,
                "energy_kwh": str(energy_kwh),
                "power_w": (
                    str(value)
                    if (
                        value := _decimal_state(
                            states.get(outlet.get("power_entity_id"))
                        )
                    )
                    is not None
                    else None
                ),
                "voltage_v": (
                    str(value)
                    if (
                        value := _decimal_state(
                            states.get(outlet.get("voltage_entity_id"))
                        )
                    )
                    is not None
                    else None
                ),
                "current_a": (
                    str(value)
                    if (
                        value := _decimal_state(
                            states.get(outlet.get("current_entity_id"))
                        )
                    )
                    is not None
                    else None
                ),
                "relay_state": (
                    str(switch.get("state")).casefold()
                    if (
                        (switch := states.get(outlet.get("switch_entity_id")))
                        and str(switch.get("state")).casefold() in {"on", "off"}
                    )
                    else "unknown"
                ),
            }
        )
    return readings


async def press_reset_meter_reading(
    config: AgentConfig,
    *,
    button_entity_id: str,
    energy_entity_id: str,
) -> Decimal:
    if not button_entity_id.startswith("button."):
        raise ValueError("Edge command is not an allow-listed button entity")
    async with httpx.AsyncClient(timeout=20, verify=config.verify_tls) as client:
        response = await client.post(
            _endpoint(config, "services/button/press"),
            headers=_headers(config),
            json={"entity_id": button_entity_id},
        )
        response.raise_for_status()
        for attempt in range(5):
            if attempt:
                await asyncio.sleep(2)
            state_response = await client.get(
                _endpoint(config, f"states/{energy_entity_id}"),
                headers=_headers(config),
            )
            state_response.raise_for_status()
            value = _energy_kwh(state_response.json())
            if value is not None and value <= Decimal("0.01"):
                return value
    raise RuntimeError("Reset command executed but near-zero reading was not verified")


async def set_outlet_switch(
    config: AgentConfig,
    *,
    switch_entity_id: str,
    action: str,
) -> str:
    if not switch_entity_id.startswith("switch."):
        raise ValueError("Edge command is not an allow-listed switch entity")
    if action not in {"on", "off"}:
        raise ValueError("Edge switch action must be on or off")
    async with httpx.AsyncClient(timeout=20, verify=config.verify_tls) as client:
        response = await client.post(
            _endpoint(config, f"services/switch/turn_{action}"),
            headers=_headers(config),
            json={"entity_id": switch_entity_id},
        )
        response.raise_for_status()
        for attempt in range(5):
            if attempt:
                await asyncio.sleep(1)
            state_response = await client.get(
                _endpoint(config, f"states/{switch_entity_id}"),
                headers=_headers(config),
            )
            state_response.raise_for_status()
            actual = str(state_response.json().get("state") or "unknown").casefold()
            if actual == action:
                return actual
    raise RuntimeError(
        f"Switch command executed but Home Assistant did not confirm '{action}'"
    )
