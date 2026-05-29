# Print Automation

Python tools to connect to a Klipper printer via the Moonraker API and manage a local print queue.

Target printer: **Elegoo Centauri Carbon** running OpenCentauri Cosmos / Moonraker (API 1.5.0).

## Setup

```powershell
cd "c:\Users\roals\OneDrive\Documents\Print Automation"
python -m pip install -r requirements.txt
copy .env.example .env
```

Edit `.env` if your printer IP differs from the default (`192.168.68.67`).

## Print queue workflow

1. Drop sliced `.gcode` files into the **`Queue/`** folder.
2. Files are processed in order by **creation time** (oldest first).
3. Run the queue watcher — it uploads the next file and starts the print.
4. When a print completes, the file moves to **`Completed Prints/`**.

```powershell
# List queued files
python -m print_automation queue list

# Run the automation (leave this terminal open)
python -m print_automation queue run
```

## All commands

| Command | Description |
|---------|-------------|
| `python -m print_automation status` | Printer temps, state, and position |
| `python -m print_automation info` | Server and printer metadata |
| `python -m print_automation queue list` | Show queued prints in order |
| `python -m print_automation queue run` | Watch queue and printer continuously |
| `python -m print_automation queue start-next` | Start the oldest queued file if idle |
| `python -m print_automation queue reconcile` | Archive a finished print and start next |
| `python -m print_automation watch` | Stream live status over websocket |

## Project structure

```
Print Automation/
  Queue/                  # Drop new prints here
  Completed Prints/       # Finished prints moved here automatically
  print_automation/
    config.py             # Moonraker + queue folder settings
    moonraker.py          # REST client and websocket listener
    queue_manager.py      # Queue scan, upload, and file moves
    cli.py                # Command-line interface
  .env                    # Local config (not committed)
  requirements.txt
```

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `MOONRAKER_HOST` | `192.168.68.67` | Printer IP address |
| `MOONRAKER_PORT` | `80` | Moonraker HTTP port |
| `MOONRAKER_API_KEY` | *(empty)* | Only if auth is required |
| `QUEUE_DIR` | `./Queue` | Incoming print folder |
| `COMPLETED_DIR` | `./Completed Prints` | Finished print folder |
| `POLL_INTERVAL_SECONDS` | `5` | How often the watcher checks the printer |

---

## Development notes — 2026-05-29

Initial project build for connecting a Python script to a Klipper/Moonraker printer and automating a local print queue.

### Moonraker client

- Added `MoonrakerClient` with HTTP REST support for printer info, object queries, G-code commands, and file upload.
- Added `MoonrakerWebSocket` for live status subscriptions via JSON-RPC.
- CLI commands: `status`, `info`, `objects`, `gcode`, `watch`.
- Configuration via `.env` (host, port, optional API key).

### Print queue automation

- **`Queue/`** folder — drop G-code files here; processed oldest-first by file creation time.
- **`Completed Prints/`** folder — files moved here automatically when a print finishes successfully.
- `PrintQueueManager` uploads via `/server/files/upload` with `print=true`, tracks the active job in `.print_automation/state.json`, and polls until completion.
- Cancelled or failed prints stay in the queue for retry; duplicate names in Completed get `(1)`, `(2)`, etc.
- CLI commands: `queue list`, `queue run`, `queue start-next`, `queue reconcile`.

### Verified against printer

- Connected to Elegoo Centauri Carbon at `192.168.68.67` (hostname: `elegoo-centauri-carbon1`).
- Confirmed API access without authentication on the local network.
- Tested `status` and `queue list` commands successfully.
