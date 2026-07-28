from contextlib import asynccontextmanager
from datetime import datetime, timezone

import httpx

from .config import AgentConfig


def _supervisor_headers(config: AgentConfig) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {config.home_assistant_token}",
        "Content-Type": "application/json",
    }


async def create_supervisor_backup(config: AgentConfig) -> str:
    if not config.supervisor_mode:
        raise RuntimeError("Supervisor backup is unavailable for this installation")
    name = f"ParkPower {datetime.now(timezone.utc).strftime('%Y-%m-%d %H%M UTC')}"
    async with httpx.AsyncClient(timeout=3600) as client:
        response = await client.post(
            "http://supervisor/backups/new/full",
            headers=_supervisor_headers(config),
            json={
                "name": name,
                "compressed": True,
                "background": False,
            },
        )
        response.raise_for_status()
        body = response.json()
    data = (
        body.get("data") or body
        if isinstance(body, dict)
        else None
    )
    slug = (data or {}).get("slug")
    if not slug:
        raise RuntimeError("Supervisor did not return a backup identifier")
    return str(slug)


@asynccontextmanager
async def download_supervisor_backup(
    config: AgentConfig,
    slug: str,
):
    client = httpx.AsyncClient(timeout=None)
    try:
        async with client.stream(
            "GET",
            f"http://supervisor/backups/{slug}/download",
            headers=_supervisor_headers(config),
        ) as response:
            response.raise_for_status()
            yield response
    finally:
        await client.aclose()
