from dataclasses import dataclass

import httpx

from .config import AgentConfig
from .home_assistant import HomeAssistantInfo
from .identity import AgentIdentity

AGENT_VERSION = "0.1.0"
CAPABILITIES = ["heartbeat", "home_assistant_api"]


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

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self.config.parkpower_url,
            timeout=20,
            verify=self.config.verify_tls,
            follow_redirects=False,
        )
