from dataclasses import dataclass

import httpx

from .config import AgentConfig


@dataclass(frozen=True)
class HomeAssistantInfo:
    version: str | None
    installation_type: str | None
    error: str | None = None


async def read_home_assistant_info(config: AgentConfig) -> HomeAssistantInfo:
    if not config.home_assistant_url or not config.home_assistant_token:
        return HomeAssistantInfo(
            version=None,
            installation_type=None,
            error="Home Assistant URL/token is not configured",
        )
    endpoint = (
        f"{config.home_assistant_url}/config"
        if config.supervisor_mode
        else f"{config.home_assistant_url}/api/config"
    )
    try:
        async with httpx.AsyncClient(
            timeout=15,
            verify=config.verify_tls,
        ) as client:
            response = await client.get(
                endpoint,
                headers={"Authorization": f"Bearer {config.home_assistant_token}"},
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
