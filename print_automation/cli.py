from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime

import httpx

from print_automation.config import MoonrakerConfig, QueueConfig
from print_automation.moonraker import MoonrakerClient, MoonrakerError, MoonrakerWebSocket
from print_automation.queue_manager import PrintQueueManager, file_creation_time, list_queued_files


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, sort_keys=True))


def cmd_status(_: argparse.Namespace) -> int:
    with MoonrakerClient() as client:
        _print_json(client.status_snapshot())
    return 0


def cmd_info(_: argparse.Namespace) -> int:
    with MoonrakerClient() as client:
        _print_json(
            {
                "server": client.server_info(),
                "printer": client.printer_info(),
            }
        )
    return 0


def cmd_objects(args: argparse.Namespace) -> int:
    with MoonrakerClient() as client:
        if args.list:
            _print_json(client.list_objects())
        else:
            _print_json(client.query_objects(*args.names))
    return 0


def cmd_gcode(args: argparse.Namespace) -> int:
    with MoonrakerClient() as client:
        result = client.send_gcode(args.script)
        if result:
            _print_json(result)
        else:
            print("G-code sent.")
    return 0


def cmd_watch(args: argparse.Namespace) -> int:
    async def run() -> None:
        ws = MoonrakerWebSocket(MoonrakerConfig.from_env())
        await ws.listen_for_status(duration_seconds=args.seconds)

    asyncio.run(run())
    return 0


def _configure_logging(verbose: bool) -> None:
    import logging

    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )


def cmd_queue_list(_: argparse.Namespace) -> int:
    config = QueueConfig.from_env()
    queued = list_queued_files(config)
    if not queued:
        print("Queue is empty.")
        return 0

    print(f"Queue folder: {config.queue_dir}")
    for index, path in enumerate(queued, start=1):
        created = datetime.fromtimestamp(file_creation_time(path))
        print(f"{index}. {path.name}  (created {created:%Y-%m-%d %H:%M:%S})")
    return 0


def cmd_queue_start_next(args: argparse.Namespace) -> int:
    _configure_logging(args.verbose)
    with PrintQueueManager() as manager:
        started = manager.start_next()
        if started:
            print(f"Started: {started.name}")
        else:
            print("No print started.")
    return 0


def cmd_queue_run(args: argparse.Namespace) -> int:
    _configure_logging(args.verbose)
    with PrintQueueManager() as manager:
        manager.run_forever()
    return 0


def cmd_queue_reconcile(args: argparse.Namespace) -> int:
    _configure_logging(args.verbose)
    with PrintQueueManager() as manager:
        completed = manager.reconcile()
        if completed:
            print(f"Moved to completed: {completed}")
        else:
            print("No completed job to archive.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Connect to a Klipper printer through Moonraker.",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Moonraker host (overrides MOONRAKER_HOST)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    status_parser = subparsers.add_parser("status", help="Show a concise printer status snapshot")
    status_parser.set_defaults(func=cmd_status)

    info_parser = subparsers.add_parser("info", help="Show server and printer info")
    info_parser.set_defaults(func=cmd_info)

    objects_parser = subparsers.add_parser("objects", help="Query Klipper objects")
    objects_parser.add_argument(
        "names",
        nargs="*",
        help="Object names to query, e.g. extruder heater_bed print_stats",
    )
    objects_parser.add_argument(
        "--list",
        action="store_true",
        help="List all available Klipper objects",
    )
    objects_parser.set_defaults(func=cmd_objects)

    gcode_parser = subparsers.add_parser("gcode", help="Send a G-code script")
    gcode_parser.add_argument("script", help='G-code to send, e.g. "M115" or "G28"')
    gcode_parser.set_defaults(func=cmd_gcode)

    watch_parser = subparsers.add_parser("watch", help="Stream live status updates over websocket")
    watch_parser.add_argument(
        "--seconds",
        type=float,
        default=30.0,
        help="How long to listen before exiting",
    )
    watch_parser.set_defaults(func=cmd_watch)

    queue_parser = subparsers.add_parser("queue", help="Manage the local print queue")
    queue_subparsers = queue_parser.add_subparsers(dest="queue_command", required=True)

    queue_list_parser = queue_subparsers.add_parser("list", help="List queued prints in order")
    queue_list_parser.set_defaults(func=cmd_queue_list)

    queue_start_parser = queue_subparsers.add_parser(
        "start-next",
        help="Upload and start the oldest queued file if the printer is idle",
    )
    queue_start_parser.add_argument("-v", "--verbose", action="store_true")
    queue_start_parser.set_defaults(func=cmd_queue_start_next)

    queue_reconcile_parser = queue_subparsers.add_parser(
        "reconcile",
        help="Move a finished print to Completed Prints and start the next job",
    )
    queue_reconcile_parser.add_argument("-v", "--verbose", action="store_true")
    queue_reconcile_parser.set_defaults(func=cmd_queue_reconcile)

    queue_run_parser = queue_subparsers.add_parser(
        "run",
        help="Continuously watch the queue and printer until interrupted",
    )
    queue_run_parser.add_argument("-v", "--verbose", action="store_true")
    queue_run_parser.set_defaults(func=cmd_queue_run)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.host:
        import os

        os.environ["MOONRAKER_HOST"] = args.host

    try:
        return args.func(args)
    except MoonrakerError as exc:
        print(f"Moonraker error: {exc}", file=sys.stderr)
        return 1
    except (httpx.HTTPError, httpx.ConnectError, httpx.TimeoutException) as exc:
        print(f"Connection error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
