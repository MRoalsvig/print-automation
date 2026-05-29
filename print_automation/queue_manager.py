from __future__ import annotations

import json
import logging
import shutil
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from print_automation.config import QueueConfig
from print_automation.moonraker import MoonrakerClient, MoonrakerError

logger = logging.getLogger(__name__)

IDLE_PRINT_STATES = frozenset({"standby", "complete", "cancelled", "error"})


@dataclass
class ActiveJob:
    local_path: str
    filename: str
    started_at: str

    @classmethod
    def from_path(cls, path: Path) -> ActiveJob:
        return cls(
            local_path=str(path.resolve()),
            filename=path.name,
            started_at=datetime.now(timezone.utc).isoformat(),
        )


@dataclass
class QueueState:
    active_job: ActiveJob | None = None

    @classmethod
    def load(cls, path: Path) -> QueueState:
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        active = data.get("active_job")
        return cls(active_job=ActiveJob(**active) if active else None)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"active_job": asdict(self.active_job) if self.active_job else None}
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def file_creation_time(path: Path) -> float:
    stat = path.stat()
    return getattr(stat, "st_birthtime", stat.st_ctime)


def list_queued_files(config: QueueConfig) -> list[Path]:
    if not config.queue_dir.exists():
        return []

    files = [
        path
        for path in config.queue_dir.iterdir()
        if path.is_file() and path.suffix.lower() in config.gcode_extensions
    ]
    return sorted(files, key=file_creation_time)


def unique_destination(directory: Path, filename: str) -> Path:
    destination = directory / filename
    if not destination.exists():
        return destination

    stem = Path(filename).stem
    suffix = Path(filename).suffix
    counter = 1
    while True:
        candidate = directory / f"{stem} ({counter}){suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


class PrintQueueManager:
    def __init__(
        self,
        queue_config: QueueConfig | None = None,
        moonraker: MoonrakerClient | None = None,
    ) -> None:
        self.config = queue_config or QueueConfig.from_env()
        self._owns_client = moonraker is None
        self.client = moonraker or MoonrakerClient()
        self.state = QueueState.load(self.config.state_file)

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> PrintQueueManager:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _save_state(self) -> None:
        self.state.save(self.config.state_file)

    def _move_to_completed(self, source: Path) -> Path:
        self.config.completed_dir.mkdir(parents=True, exist_ok=True)
        destination = unique_destination(self.config.completed_dir, source.name)
        shutil.move(str(source), str(destination))
        return destination

    def _resolve_active_job_path(self) -> Path | None:
        if not self.state.active_job:
            return None
        path = Path(self.state.active_job.local_path)
        return path if path.exists() else None

    def _printer_is_idle(self) -> bool:
        return self.client.get_print_stats().get("state") in IDLE_PRINT_STATES

    def _filename_on_printer(self) -> str:
        filename = self.client.get_print_stats().get("filename") or ""
        return Path(filename).name

    def _clear_active_job_if_done(self) -> Path | None:
        """Move the active job to Completed Prints when the printer finishes."""
        active_path = self._resolve_active_job_path()
        if not active_path and not self.state.active_job:
            return None

        stats = self.client.get_print_stats()
        state = stats.get("state")
        printer_file = self._filename_on_printer()

        if self.state.active_job:
            expected_name = self.state.active_job.filename
        elif active_path:
            expected_name = active_path.name
        else:
            return None

        if state in {"cancelled", "error"}:
            logger.warning(
                "Print ended with state %s for %s; leaving file in the queue",
                state,
                expected_name,
            )
            self.state.active_job = None
            self._save_state()
            return None

        if state != "complete":
            return None

        if printer_file and printer_file != expected_name:
            logger.warning(
                "Printer reports complete for %s, but active job is %s",
                printer_file,
                expected_name,
            )

        if active_path is None:
            logger.warning("Active job file missing from queue: %s", expected_name)
            self.state.active_job = None
            self._save_state()
            return None

        destination = self._move_to_completed(active_path)
        logger.info("Moved completed print to %s", destination)
        self.state.active_job = None
        self._save_state()
        return destination

    def start_next(self) -> Path | None:
        """Upload and start the oldest queued file if the printer is idle."""
        if self.state.active_job:
            logger.info("A job is already tracked as active; not starting another.")
            return None

        if not self._printer_is_idle():
            logger.info("Printer is busy; waiting before starting the next job.")
            return None

        queued = list_queued_files(self.config)
        if not queued:
            logger.info("Queue is empty.")
            return None

        next_file = queued[0]
        logger.info("Starting print: %s", next_file.name)
        result = self.client.upload_gcode(next_file, start_print=True)
        if not result.get("print_started"):
            raise MoonrakerError(f"Upload succeeded but print did not start for {next_file.name}")

        self.state.active_job = ActiveJob.from_path(next_file)
        self._save_state()
        return next_file

    def reconcile(self) -> Path | None:
        """Handle a completed print and optionally start the next one."""
        completed = self._clear_active_job_if_done()
        started = self.start_next()
        if started:
            logger.info("Started next queued print: %s", started.name)
        return completed

    def run_forever(self) -> None:
        logger.info("Watching queue at %s", self.config.queue_dir)
        while True:
            try:
                self.reconcile()
            except MoonrakerError as exc:
                logger.error("Moonraker error: %s", exc)
            except Exception:
                logger.exception("Unexpected error while managing the print queue")
            time.sleep(self.config.poll_interval_seconds)
