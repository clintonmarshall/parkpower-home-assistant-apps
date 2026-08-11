from dataclasses import dataclass
import hashlib

import httpx

from .config import AgentConfig
from .home_assistant import HomeAssistantInfo
from .identity import AgentIdentity

AGENT_VERSION = "0.7.0"
BASE_CAPABILITIES = [
    "buffered_meter_readings",
    "credential_recovery",
    "device_reconciliation",
    "fleet_diagnostics",
    "heartbeat",
    "home_assistant_api",
    "inventory_sync",
    "scoped_button_press",
    "scoped_switch_control",
]

# Keep this in lockstep with apps/api/app/routes/edge.py::InventoryEntity.
# read_inventory also returns local status and device metadata used by the Edge
# status page; those fields must not make the inventory API forward-incompatible.
INVENTORY_ENTITY_FIELDS = (
    "entity_id",
    "domain",
    "device_class",
    "state_class",
    "unit_of_measurement",
    "friendly_name",
    "entity_registry_id",
    "entity_unique_id",
    "integration_domain",
    "device_id",
    "device_name",
    "parkpower_id",
    "last_seen_at",
)


@dataclass(frozen=True)
class PairResult:
    agent_id: str
    agent_token: str
    recovery_token: str | None
    organisation_name: str
    site_name: str
    heartbeat_seconds: int


@dataclass(frozen=True)
class RecoveryResult:
    agent_token: str
    organisation_name: str
    site_name: str
    heartbeat_seconds: int


class ParkPowerClient:
    def __init__(self, config: AgentConfig):
        self.config = config

    @property
    def capabilities(self) -> list[str]:
        values = list(BASE_CAPABILITIES)
        if self.config.supervisor_mode:
            values.append("supervisor_backup")
        return values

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
                    "capabilities": self.capabilities,
                },
            )
            response.raise_for_status()
            result = response.json()
        return PairResult(
            agent_id=result["agent_id"],
            agent_token=result["agent_token"],
            recovery_token=result.get("recovery_token"),
            organisation_name=result["organisation_name"],
            site_name=result["site_name"],
            heartbeat_seconds=result["heartbeat_seconds"],
        )

    async def enrol_recovery(self, identity: AgentIdentity) -> str:
        async with self._client() as client:
            response = await client.post(
                "/api/edge/recovery/enrol",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
            )
            response.raise_for_status()
            return str(response.json()["recovery_token"])

    async def recover(self, identity: AgentIdentity) -> RecoveryResult:
        async with self._client() as client:
            response = await client.post(
                "/api/edge/recover",
                json={
                    "agent_id": identity.agent_id,
                    "installation_id": identity.installation_id,
                    "recovery_token": identity.recovery_token,
                },
            )
            response.raise_for_status()
            result = response.json()
        return RecoveryResult(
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
                    "capabilities": self.capabilities,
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
        upload_entities = [
            {
                field: entity[field]
                for field in INVENTORY_ENTITY_FIELDS
                if field in entity
            }
            for entity in entities
        ]
        async with self._client() as client:
            response = await client.post(
                "/api/edge/inventory",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
                json={"entities": upload_entities},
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

    async def upload_diagnostics(
        self,
        identity: AgentIdentity,
        payload: dict,
    ) -> None:
        async with self._client() as client:
            response = await client.post(
                "/api/edge/diagnostics",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
                json=payload,
            )
            response.raise_for_status()

    async def backup_job(self, identity: AgentIdentity) -> dict | None:
        async with self._client() as client:
            response = await client.get(
                "/api/edge/backups/jobs",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
            )
            response.raise_for_status()
            return response.json().get("job")

    async def fail_backup(
        self,
        identity: AgentIdentity,
        backup_id: str,
        *,
        message: str,
        supervisor_slug: str | None = None,
    ) -> None:
        async with self._client() as client:
            response = await client.post(
                f"/api/edge/backups/{backup_id}/fail",
                headers={"Authorization": f"Bearer {identity.agent_token}"},
                json={
                    "message": message[:1000],
                    "supervisor_slug": supervisor_slug,
                },
            )
            response.raise_for_status()

    async def upload_backup(
        self,
        identity: AgentIdentity,
        backup_id: str,
        *,
        filename: str,
        supervisor_slug: str,
        content,
    ) -> dict:
        hasher = hashlib.sha256()

        async def checksummed_content():
            async for chunk in content:
                hasher.update(chunk)
                yield chunk

        async with httpx.AsyncClient(
            base_url=self.config.parkpower_url,
            timeout=None,
            verify=self.config.verify_tls,
            follow_redirects=False,
        ) as client:
            response = await client.put(
                f"/api/edge/backups/{backup_id}/content",
                headers={
                    "Authorization": f"Bearer {identity.agent_token}",
                    "Content-Type": "application/x-tar",
                    "X-Backup-Filename": filename,
                    "X-Supervisor-Slug": supervisor_slug,
                },
                content=checksummed_content(),
            )
            response.raise_for_status()
            result = response.json()
        if result.get("sha256") != hasher.hexdigest():
            raise RuntimeError("ParkPower backup checksum verification failed")
        return result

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
