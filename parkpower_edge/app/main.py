import asyncio
import logging
import signal
import time
from datetime import datetime, timezone

import httpx

from .client import ParkPowerClient
from .buffer import ReadingBuffer
from .config import AgentConfig
from .home_assistant import (
    press_reset_meter_reading,
    read_home_assistant_info,
    read_inventory,
    read_meter_readings,
    set_outlet_switch,
)
from .identity import IdentityStore
from .status import AgentStatus, start_status_server

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)
LOGGER = logging.getLogger("parkpower-edge")


async def run() -> None:
    config = AgentConfig.load()
    identity_store = IdentityStore(config.data_directory)
    identity = identity_store.load_or_create()
    reading_buffer = ReadingBuffer(config.data_directory)
    client = ParkPowerClient(config)
    status = AgentStatus()
    status.site_name = identity.site_name
    status.organisation_name = identity.organisation_name
    start_status_server(status)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signal_name, stopping.set)

    interval = config.heartbeat_seconds
    next_inventory_at = 0.0
    next_reading_at = 0.0
    while not stopping.is_set():
        try:
            info = await read_home_assistant_info(config)
            if not identity.agent_token:
                if not config.pairing_code:
                    status.state = "waiting_for_pairing_code"
                    status.last_error = "Enter a one-time ParkPower pairing code"
                    raise RuntimeError(status.last_error)
                paired = await client.pair(identity, info)
                identity.agent_id = paired.agent_id
                identity.agent_token = paired.agent_token
                identity.organisation_name = paired.organisation_name
                identity.site_name = paired.site_name
                identity_store.save(identity)
                interval = paired.heartbeat_seconds
                status.organisation_name = paired.organisation_name
                status.site_name = paired.site_name
                LOGGER.info("Paired with %s / %s", paired.organisation_name, paired.site_name)

            interval = await client.heartbeat(identity, info)
            remote_config = await client.configuration(identity)
            monotonic_now = time.monotonic()
            if monotonic_now >= next_inventory_at:
                await client.sync_inventory(
                    identity,
                    await read_inventory(config),
                )
                next_inventory_at = monotonic_now + int(
                    remote_config["inventory_interval_seconds"]
                )
            if monotonic_now >= next_reading_at:
                reading_buffer.append(
                    await read_meter_readings(
                        config,
                        remote_config["outlets"],
                    )
                )
                buffered = reading_buffer.load()
                if buffered:
                    await client.upload_readings(identity, buffered)
                    reading_buffer.clear()
                next_reading_at = monotonic_now + int(
                    remote_config["reading_interval_seconds"]
                )
            allowed_resets = {
                outlet.get("reset_button_entity_id"): outlet
                for outlet in remote_config["outlets"]
                if outlet.get("reset_button_entity_id")
            }
            allowed_switches = {
                outlet.get("switch_entity_id"): outlet
                for outlet in remote_config["outlets"]
                if outlet.get("switch_entity_id")
            }
            for command in await client.commands(identity):
                command_type = command.get("command_type")
                outlet = (
                    allowed_resets.get(command["entity_id"])
                    if command_type == "button.press"
                    else allowed_switches.get(command["entity_id"])
                    if command_type in {"switch.turn_on", "switch.turn_off"}
                    else None
                )
                valid = bool(
                    outlet
                    and outlet["outlet_id"] == command["outlet_id"]
                    and (
                        command_type != "button.press"
                        or outlet["energy_entity_id"]
                        == command["energy_entity_id"]
                    )
                )
                if not valid:
                    await client.acknowledge_command(
                        identity,
                        command["id"],
                        success=False,
                        message="Command rejected by the local outlet allow-list.",
                    )
                    continue
                try:
                    if command_type == "button.press":
                        value = await press_reset_meter_reading(
                            config,
                            button_entity_id=command["entity_id"],
                            energy_entity_id=command["energy_entity_id"],
                        )
                        await client.acknowledge_command(
                            identity,
                            command["id"],
                            success=True,
                            message=(
                                "button.press executed and near-zero reading verified"
                            ),
                            energy_kwh=str(value),
                        )
                    else:
                        action = command_type.removeprefix("switch.turn_")
                        await set_outlet_switch(
                            config,
                            switch_entity_id=command["entity_id"],
                            action=action,
                        )
                        await client.acknowledge_command(
                            identity,
                            command["id"],
                            success=True,
                            message=f"Home Assistant confirmed switch {action}.",
                        )
                except (httpx.HTTPError, RuntimeError, ValueError) as command_error:
                    await client.acknowledge_command(
                        identity,
                        command["id"],
                        success=False,
                        message=str(command_error)[:500],
                    )
            status.state = "online"
            status.last_success_at = datetime.now(timezone.utc).isoformat()
            status.last_error = info.error
        except (httpx.HTTPError, RuntimeError, ValueError) as exc:
            status.state = (
                status.state
                if status.state == "waiting_for_pairing_code"
                else "degraded"
            )
            status.last_error = str(exc)[:500]
            LOGGER.warning("ParkPower contact failed: %s", status.last_error)

        try:
            await asyncio.wait_for(
                stopping.wait(),
                timeout=max(30, min(300, interval)),
            )
        except TimeoutError:
            pass


if __name__ == "__main__":
    asyncio.run(run())
