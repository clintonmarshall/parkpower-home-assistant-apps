import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import uuid4


@dataclass
class AgentIdentity:
    installation_id: str
    agent_id: str | None = None
    agent_token: str | None = None
    recovery_token: str | None = None
    organisation_name: str | None = None
    site_name: str | None = None


class IdentityStore:
    def __init__(self, data_directory: Path):
        self.data_directory = data_directory
        self.path = data_directory / "identity.json"

    def load_or_create(self) -> AgentIdentity:
        self.data_directory.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            return AgentIdentity(**json.loads(self.path.read_text(encoding="utf-8")))
        identity = AgentIdentity(installation_id=str(uuid4()))
        self.save(identity)
        return identity

    def save(self, identity: AgentIdentity) -> None:
        self.data_directory.mkdir(parents=True, exist_ok=True)
        temporary_path = self.path.with_suffix(".tmp")
        temporary_path.write_text(
            json.dumps(asdict(identity), separators=(",", ":")),
            encoding="utf-8",
        )
        os.chmod(temporary_path, 0o600)
        temporary_path.replace(self.path)
