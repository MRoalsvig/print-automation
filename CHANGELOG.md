# Changelog

## 2026-05-29

### Added

- Python project scaffold for Klipper/Moonraker printer connectivity.
- `MoonrakerClient` — REST API wrapper (status, objects, G-code, file upload).
- `MoonrakerWebSocket` — live printer status over websocket.
- CLI: `status`, `info`, `objects`, `gcode`, `watch`.
- Local print queue with `Queue/` and `Completed Prints/` folders.
- `PrintQueueManager` — chronological queue processing, auto-start prints, move files on completion.
- CLI: `queue list`, `queue run`, `queue start-next`, `queue reconcile`.
- Environment-based configuration (`.env` / `.env.example`).

### Tested

- Printer connection to Elegoo Centauri Carbon at `192.168.68.67`.
- `python -m print_automation status` and `queue list` on Windows with Python 3.14.
