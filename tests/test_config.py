from pathlib import Path

from parkpower_edge.app.config import AgentConfig


def _config(parkpower_url: str) -> AgentConfig:
    return AgentConfig(
        parkpower_url=parkpower_url,
        pairing_code="",
        agent_name="Test Edge",
        verify_tls=True,
        heartbeat_seconds=60,
        data_directory=Path("/tmp/parkpower-test"),
        home_assistant_url="http://supervisor/core/api",
        home_assistant_token="test",
        supervisor_mode=True,
    )


def test_admin_portal_url_uses_configured_server_origin():
    assert (
        _config("https://parkpower.example/api?ignored=yes").admin_portal_url
        == "https://parkpower.example/admin"
    )


def test_admin_portal_url_rejects_embedded_credentials():
    assert _config("https://user:secret@parkpower.example").admin_portal_url is None
