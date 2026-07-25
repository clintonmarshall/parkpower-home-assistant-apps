import asyncio
import logging
import signal
from datetime import datetime, timezone

import httpx

from .client import ParkPowerClient
from .config import AgentConfig
from .home_assistant import read_home_assistant_info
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
