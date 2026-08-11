import asyncio
import logging
import signal
import time
from datetime import datetime, timezone

import httpx

from .backups import create_supervisor_backup, download_supervisor_backup
from .client import AGENT_VERSION, ParkPowerClient
from .buffer import ReadingBuffer
from .config import AgentConfig
from .device_status import compare_devices
from .diagnostics import diagnostic_payload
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


def apply_pairing(identity, paired, identity_store, status) -> int:
    identity.agent_id = paired.agent_id
    identity.agent_token = paired.agent_token
    identity.recovery_token = paired.recovery_token
    identity.organisation_name = paired.organisation_name
    identity.site_name = paired.site_name
    identity_store.save(identity)
    status.organisation_name = paired.organisation_name
    status.site_name = paired.site_name
    LOGGER.info("Paired with %s / %s", paired.organisation_name, paired.site_name)
    return paired.heartbeat_seconds


def apply_recovery(identity, recovered, identity_store, status) -> int:
    identity.agent_token = recovered.agent_token
    identity.organisation_name = recovered.organisation_name
    identity.site_name = recovered.site_name
    identity_store.save(identity)
    status.organisation_name = recovered.organisation_name
    status.site_name = recovered.site_name
    LOGGER.info(
        "Operating credential recovered automatically for %s / %s",
        recovered.organisation_name,
        recovered.site_name,
    )
    return recovered.heartbeat_seconds


async def run() -> None:
    config = AgentConfig.load()
    identity_store = IdentityStore(config.data_directory)
    identity = identity_store.load_or_create()
    reading_buffer = ReadingBuffer(config.data_directory)
    client = ParkPowerClient(config)
    status = AgentStatus()
    status.agent_version = AGENT_VERSION
    status.admin_portal_url = config.admin_portal_url
    status.site_name = identity.site_name
    status.organisation_name = identity.organisation_name
    start_status_server(status)
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signal_name, stopping.set)

    interval = config.heartbeat_seconds
    runtime_started_at = datetime.now(timezone.utc)
    next_inventory_at = 0.0
    next_reading_at = 0.0
    next_diagnostic_at = 0.0
    local_inventory: list[dict] = []
    while not stopping.is_set():
        try:
            home_assistant_started_at = time.monotonic()
            info = await read_home_assistant_info(config)
            home_assistant_latency_ms = int(
                (time.monotonic() - home_assistant_started_at) * 1000
            )
            if not identity.agent_token:
                if not config.pairing_code:
                    status.state = "waiting_for_pairing_code"
                    status.last_error = "Enter a one-time ParkPower pairing code"
                    raise RuntimeError(status.last_error)
                paired = await client.pair(identity, info)
                interval = apply_pairing(
                    identity,
                    paired,
                    identity_store,
                    status,
                )

            platform_started_at = time.monotonic()
            try:
                interval = await client.heartbeat(identity, info)
            except httpx.HTTPStatusError as heartbeat_error:
                if heartbeat_error.response.status_code != 401:
                    raise
                recovered = None
                if identity.agent_id and identity.recovery_token:
                    try:
                        recovered = await client.recover(identity)
                    except httpx.HTTPStatusError as recovery_error:
                        if recovery_error.response.status_code not in {
                            401,
                            409,
                        }:
                            raise
                        LOGGER.warning(
                            "Automatic credential recovery was rejected; "
                            "trying the configured one-time code."
                        )
                if recovered is not None:
                    interval = apply_recovery(
                        identity,
                        recovered,
                        identity_store,
                        status,
                    )
                elif config.pairing_code:
                    try:
                        paired = await client.pair(identity, info)
                    except httpx.HTTPStatusError as pairing_error:
                        raise RuntimeError(
                            "Edge credential and configured pairing code were "
                            "rejected. Use Reset credential or Replace "
                            "installation in ParkPower admin."
                        ) from pairing_error
                    interval = apply_pairing(
                        identity,
                        paired,
                        identity_store,
                        status,
                    )
                else:
                    raise RuntimeError(
                        "Edge credential was rejected and automatic recovery "
                        "is unavailable. Use Replace installation in "
                        "ParkPower admin."
                    )
                interval = await client.heartbeat(identity, info)
            if not identity.recovery_token:
                identity.recovery_token = await client.enrol_recovery(identity)
                identity_store.save(identity)
                LOGGER.info("Automatic credential recovery enrolled")
            platform_latency_ms = int(
                (time.monotonic() - platform_started_at) * 1000
            )
            remote_config = await client.configuration(identity)
            monotonic_now = time.monotonic()
            if monotonic_now >= next_inventory_at:
                refreshed_inventory = await read_inventory(config)
                await client.sync_inventory(
                    identity,
                    refreshed_inventory,
                )
                local_inventory = refreshed_inventory
                status.last_inventory_sync_at = datetime.now(
                    timezone.utc
                ).isoformat()
                next_inventory_at = monotonic_now + int(
                    remote_config["inventory_interval_seconds"]
                )
            server_devices = remote_config.get("server_devices")
            if not isinstance(server_devices, list):
                # Older ParkPower servers only return the operational outlet
                # allow-list. Keeping this fallback makes the new Edge App safe
                # to roll out before the server is upgraded.
                server_devices = remote_config.get("outlets") or []
            status.replace_device_snapshot(
                device_rows=compare_devices(server_devices, local_inventory),
                server_snapshot_at=remote_config.get("server_time"),
                device_compared_at=datetime.now(timezone.utc).isoformat(),
                home_assistant_version=info.version,
                agent_version=AGENT_VERSION,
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
                    status.last_reading_upload_at = datetime.now(
                        timezone.utc
                    ).isoformat()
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
            commands = await client.commands(identity)
            status.last_command_poll_at = datetime.now(timezone.utc).isoformat()
            for command in commands:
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

            if monotonic_now >= next_diagnostic_at:
                error_code = None
                if info.error:
                    error_code = "home_assistant.probe_failed"
                elif reading_buffer.diagnostics()[0] >= 4500:
                    error_code = "reading_buffer.near_capacity"
                await client.upload_diagnostics(
                    identity,
                    diagnostic_payload(
                        config,
                        status,
                        reading_buffer,
                        runtime_started_at=runtime_started_at,
                        home_assistant_reachable=info.error is None,
                        home_assistant_latency_ms=home_assistant_latency_ms,
                        platform_latency_ms=platform_latency_ms,
                        error_code=error_code,
                    ),
                )
                status.last_diagnostic_upload_at = datetime.now(
                    timezone.utc
                ).isoformat()
                next_diagnostic_at = monotonic_now + 300

            backup_job = await client.backup_job(identity)
            if backup_job:
                supervisor_slug = None
                status.backup_state = "creating"
                status.last_backup_error = None
                try:
                    supervisor_slug = await create_supervisor_backup(config)
                    status.backup_state = "uploading"
                    async with download_supervisor_backup(
                        config,
                        supervisor_slug,
                    ) as backup_response:
                        result = await client.upload_backup(
                            identity,
                            str(backup_job["id"]),
                            filename=f"{supervisor_slug}.tar",
                            supervisor_slug=supervisor_slug,
                            content=backup_response.aiter_bytes(),
                        )
                    status.backup_state = "succeeded"
                    status.last_backup_at = datetime.now(
                        timezone.utc
                    ).isoformat()
                    LOGGER.info(
                        "Backup %s uploaded (%s bytes, sha256 %s)",
                        backup_job["id"],
                        result.get("size_bytes"),
                        result.get("sha256"),
                    )
                except (httpx.HTTPError, RuntimeError, ValueError) as backup_error:
                    status.backup_state = "failed"
                    status.last_backup_error = str(backup_error)[:500]
                    try:
                        await client.fail_backup(
                            identity,
                            str(backup_job["id"]),
                            message=status.last_backup_error,
                            supervisor_slug=supervisor_slug,
                        )
                    except httpx.HTTPError:
                        LOGGER.exception(
                            "Could not report failed backup %s",
                            backup_job["id"],
                        )
                    LOGGER.warning(
                        "Backup %s failed: %s",
                        backup_job["id"],
                        status.last_backup_error,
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
