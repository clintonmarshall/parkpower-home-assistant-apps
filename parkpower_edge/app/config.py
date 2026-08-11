import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def _boolean(value: object, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().casefold() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AgentConfig:
    parkpower_url: str
    pairing_code: str
    agent_name: str
    verify_tls: bool
    heartbeat_seconds: int
    data_directory: Path
    home_assistant_url: str
    home_assistant_token: str
    supervisor_mode: bool

    @property
    def admin_portal_url(self) -> str | None:
        """Return the credential-free ParkPower admin URL for this server."""
        parsed = urlsplit(self.parkpower_url)
        if (
            parsed.scheme.casefold() not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        return urlunsplit((parsed.scheme, parsed.netloc, "/admin", "", ""))

    @classmethod
    def load(cls) -> "AgentConfig":
        options_path = Path(os.getenv("PARKPOWER_OPTIONS_FILE", "/data/options.json"))
        options: dict = {}
        if options_path.exists():
            options = json.loads(options_path.read_text(encoding="utf-8"))

        supervisor_token = os.getenv("SUPERVISOR_TOKEN", "").strip()
        supervisor_mode = bool(supervisor_token)
        parkpower_url = str(
            options.get("parkpower_url")
            or os.getenv("PARKPOWER_URL", "")
        ).rstrip("/")
        if not parkpower_url:
            raise ValueError("ParkPower URL is required")
        heartbeat_seconds = int(
            options.get("heartbeat_seconds")
            or os.getenv("PARKPOWER_HEARTBEAT_SECONDS", "60")
        )
        direct_home_assistant_url = os.getenv(
            "HOME_ASSISTANT_URL", ""
        ).rstrip("/")
        if (
            direct_home_assistant_url
            and not direct_home_assistant_url.endswith("/api")
        ):
            direct_home_assistant_url = f"{direct_home_assistant_url}/api"
        return cls(
            parkpower_url=parkpower_url,
            pairing_code=str(
                options.get("pairing_code")
                or os.getenv("PARKPOWER_PAIRING_CODE", "")
            ).strip(),
            agent_name=str(
                options.get("agent_name")
                or os.getenv("PARKPOWER_AGENT_NAME", "Primary Home Assistant")
            ).strip(),
            verify_tls=_boolean(
                options.get(
                    "verify_tls",
                    os.getenv("PARKPOWER_VERIFY_TLS", "true"),
                )
            ),
            heartbeat_seconds=max(30, min(300, heartbeat_seconds)),
            data_directory=Path(os.getenv("PARKPOWER_DATA_DIR", "/data")),
            home_assistant_url=(
                "http://supervisor/core/api"
                if supervisor_mode
                else direct_home_assistant_url
            ),
            home_assistant_token=(
                supervisor_token
                if supervisor_mode
                else os.getenv("HOME_ASSISTANT_TOKEN", "").strip()
            ),
            supervisor_mode=supervisor_mode,
        )
