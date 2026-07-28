import shutil
from datetime import datetime, timezone

from .buffer import ReadingBuffer
from .config import AgentConfig
from .status import AgentStatus


def diagnostic_payload(
    config: AgentConfig,
    status: AgentStatus,
    reading_buffer: ReadingBuffer,
    *,
    runtime_started_at: datetime,
    home_assistant_reachable: bool,
    home_assistant_latency_ms: int | None,
    platform_latency_ms: int | None,
    error_code: str | None,
) -> dict:
    captured_at = datetime.now(timezone.utc)
    buffered_readings, oldest_buffered_at = reading_buffer.diagnostics()
    try:
        disk = shutil.disk_usage(config.data_directory)
        disk_total_bytes = disk.total
        disk_free_bytes = disk.free
    except OSError:
        disk_total_bytes = None
        disk_free_bytes = None
    return {
        "captured_at": captured_at.isoformat(),
        "runtime_started_at": runtime_started_at.isoformat(),
        "uptime_seconds": max(
            0,
            int((captured_at - runtime_started_at).total_seconds()),
        ),
        "buffered_readings": buffered_readings,
        "oldest_buffered_at": oldest_buffered_at,
        "disk_total_bytes": disk_total_bytes,
        "disk_free_bytes": disk_free_bytes,
        "home_assistant_reachable": home_assistant_reachable,
        "home_assistant_latency_ms": home_assistant_latency_ms,
        "platform_latency_ms": platform_latency_ms,
        "last_inventory_sync_at": status.last_inventory_sync_at,
        "last_reading_upload_at": status.last_reading_upload_at,
        "last_command_poll_at": status.last_command_poll_at,
        "error_code": error_code,
    }
