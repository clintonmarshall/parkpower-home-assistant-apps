import json
from pathlib import Path


class ReadingBuffer:
    def __init__(self, data_directory: Path):
        self.path = data_directory / "reading-buffer.json"

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return value if isinstance(value, list) else []

    def append(self, readings: list[dict]) -> None:
        if not readings:
            return
        combined = self.load() + readings
        deduplicated = {
            (
                item.get("outlet_id"),
                item.get("read_at"),
            ): item
            for item in combined
        }
        self._save(list(deduplicated.values())[-5000:])

    def clear(self) -> None:
        self._save([])

    def diagnostics(self) -> tuple[int, str | None]:
        readings = self.load()
        timestamps = [
            str(item["read_at"])
            for item in readings
            if item.get("read_at")
        ]
        return len(readings), min(timestamps) if timestamps else None

    def _save(self, readings: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(readings, separators=(",", ":")),
            encoding="utf-8",
        )
        temporary.replace(self.path)
