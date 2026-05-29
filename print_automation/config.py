from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class MoonrakerConfig:
    host: str
    port: int = 80
    api_key: str | None = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    @property
    def websocket_url(self) -> str:
        return f"ws://{self.host}:{self.port}/websocket"

    @classmethod
    def from_env(cls) -> MoonrakerConfig:
        return cls(
            host=os.getenv("MOONRAKER_HOST", "192.168.68.67"),
            port=int(os.getenv("MOONRAKER_PORT", "80")),
            api_key=os.getenv("MOONRAKER_API_KEY") or None,
        )


@dataclass(frozen=True)
class QueueConfig:
    queue_dir: Path
    completed_dir: Path
    state_file: Path
    poll_interval_seconds: float = 5.0
    gcode_extensions: frozenset[str] = frozenset({".gcode", ".gco", ".g"})

    @classmethod
    def from_env(cls) -> QueueConfig:
        return cls(
            queue_dir=Path(os.getenv("QUEUE_DIR", PROJECT_ROOT / "Queue")),
            completed_dir=Path(os.getenv("COMPLETED_DIR", PROJECT_ROOT / "Completed Prints")),
            state_file=Path(
                os.getenv("STATE_FILE", PROJECT_ROOT / ".print_automation" / "state.json")
            ),
            poll_interval_seconds=float(os.getenv("POLL_INTERVAL_SECONDS", "5")),
        )
