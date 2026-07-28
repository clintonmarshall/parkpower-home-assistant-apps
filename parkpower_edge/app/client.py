from dataclasses import dataclass

import httpx

from .config import AgentConfig
from .home_assistant import HomeAssistantInfo
from .identity import AgentIdentity

AGENT_VERSION = "0.3.0"
CAPABILITIES = [
    "buffered_meter_readings",
    "heartbeat",
    "home_assistant_api",
    "inventory_sync",
    "scoped_button_press",
    "scoped_switch_control",
]


@dataclass(frozen=True)
class PairResult:
    agent_id: str
    agent_token: str
    organisation_name: str
    site_name: str
    heartbeat_seconds: int


class ParkPowerClient:
    def __init__(self, config: AgentConfig):
        self.config = config

    async def pair(
        self,
        identity: AgentIdentity,
        info: HomeAssistantInfo,
    ) -> PairResult:
        async with self._client() as client:
            response = await client.post(
                "/api/edge/pair",
                json={
                    "pairing_code": self.config.pairing_code,
                    "name": self.config.agent_name,
                    "installation_id": identity.installation_id,
                    "agent_version": AGENT_VERSION,
                    "home_assistant_version": info.version,
                    "installation_type": info.installation_type,
                    "capabilities": CAPABILITIES,
                },
            )
            response.raise_for_status()
            result = response.json()
        return PairResult(
            agent_id=result["agent_id"],
            agent_token=result["agent_token"],
            organisation_name=result["organisation_name"],
            site_name=result["site_name"],
            heartbeat_seconds=result["heartbeat_seconds"],
        )

    async def heartbeat(
        self,
        identity: AgentIdentity,
        info: HomeAssistantInfo,
    ) -> int:
        async with self._client() as client:
            response = await client.post(
                "/api/edge/heartbeat",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
                json={
                    "agent_version": AGENT_VERSION,
                    "home_assistant_version": info.version,
                    "installation_type": info.installation_type,
                    "capabilities": CAPABILITIES,
                    "last_error": info.error,
                },
            )
            response.raise_for_status()
            return int(response.json()["heartbeat_seconds"])

    async def configuration(self, identity: AgentIdentity) -> dict:
        async with self._client() as client:
            response = await client.get(
                "/api/edge/config",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
            )
            response.raise_for_status()
            return response.json()

    async def sync_inventory(
        self,
        identity: AgentIdentity,
        entities: list[dict],
    ) -> None:
        async with self._client() as client:
            response = await client.post(
                "/api/edge/inventory",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
                json={"entities": entities},
            )
            response.raise_for_status()

    async def upload_readings(
        self,
        identity: AgentIdentity,
        readings: list[dict],
    ) -> None:
        async with self._client() as client:
            response = await client.post(
                "/api/edge/readings",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
                json={"readings": readings},
            )
            response.raise_for_status()

    async def commands(self, identity: AgentIdentity) -> list[dict]:
        async with self._client() as client:
            response = await client.get(
                "/api/edge/commands",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
            )
            response.raise_for_status()
            return response.json()["commands"]

    async def acknowledge_command(
        self,
        identity: AgentIdentity,
        command_id: str,
        *,
        success: bool,
        message: str,
        energy_kwh: str | None = None,
    ) -> None:
        async with self._client() as client:
            response = await client.post(
                f"/api/edge/commands/{command_id}/acknowledge",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
                json={
                    "success": success,
                    "message": message,
                    "energy_kwh": energy_kwh,
                },
            )
            response.raise_for_status()

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.config.parkpower_url,
            timeout=20,
            verify=self.config.verify_tls,
            follow_redirects=False,
        )
