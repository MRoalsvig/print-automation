from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import websockets

from print_automation.config import MoonrakerConfig


class MoonrakerError(Exception):
    """Raised when Moonraker returns an error response."""


class MoonrakerClient:
    """HTTP client for Moonraker's REST API."""

    def __init__(self, config: MoonrakerConfig | None = None) -> None:
        self.config = config or MoonrakerConfig.from_env()
        headers: dict[str, str] = {}
        if self.config.api_key:
            headers["X-Api-Key"] = self.config.api_key
        self._client = httpx.Client(
            base_url=self.config.base_url,
            headers=headers,
            timeout=10.0,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> MoonrakerClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _get(self, path: str, **params: Any) -> dict[str, Any]:
        response = self._client.get(path, params=params or None)
        return self._parse_response(response)

    def _post(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self._client.post(path, json=payload or {})
        return self._parse_response(response)

    @staticmethod
    def _parse_response(response: httpx.Response) -> dict[str, Any]:
        response.raise_for_status()
        data = response.json()
        if "error" in data:
            error = data["error"]
            message = error.get("message", str(error))
            raise MoonrakerError(message)
        return data.get("result", data)

    def server_info(self) -> dict[str, Any]:
        return self._get("/server/info")

    def printer_info(self) -> dict[str, Any]:
        return self._get("/printer/info")

    def list_objects(self) -> list[str]:
        return self._get("/printer/objects/list")["objects"]

    def query_objects(self, *objects: str) -> dict[str, Any]:
        if not objects:
            raise ValueError("At least one object name is required")
        # Moonraker expects object names as query keys, e.g. ?extruder&heater_bed
        params = [(name, "") for name in objects]
        response = self._client.get("/printer/objects/query", params=params)
        return self._parse_response(response)

    def send_gcode(self, script: str) -> dict[str, Any]:
        return self._post("/printer/gcode/script", {"script": script})

    def emergency_stop(self) -> dict[str, Any]:
        return self._post("/printer/emergency_stop")

    def get_print_stats(self) -> dict[str, Any]:
        return self.query_objects("print_stats")["status"]["print_stats"]

    def upload_gcode(
        self,
        file_path: Path,
        *,
        start_print: bool = False,
        timeout: float = 300.0,
    ) -> dict[str, Any]:
        with file_path.open("rb") as handle:
            response = self._client.post(
                "/server/files/upload",
                files={"file": (file_path.name, handle, "application/octet-stream")},
                data={"print": "true" if start_print else "false"},
                timeout=timeout,
            )
        return self._parse_response(response)

    def status_snapshot(self) -> dict[str, Any]:
        """Return a small, human-friendly view of printer state."""
        info = self.printer_info()
        objects = self.query_objects(
            "extruder",
            "heater_bed",
            "print_stats",
            "toolhead",
        )["status"]

        extruder = objects["extruder"]
        bed = objects["heater_bed"]
        stats = objects["print_stats"]
        toolhead = objects["toolhead"]

        return {
            "hostname": info.get("hostname"),
            "klipper_state": info.get("state"),
            "state_message": info.get("state_message"),
            "software_version": info.get("software_version"),
            "print_state": stats.get("state"),
            "filename": stats.get("filename") or "(none)",
            "extruder_temp": extruder.get("temperature"),
            "extruder_target": extruder.get("target"),
            "bed_temp": bed.get("temperature"),
            "bed_target": bed.get("target"),
            "position": toolhead.get("position"),
            "homed_axes": toolhead.get("homed_axes"),
        }


class MoonrakerWebSocket:
    """Minimal JSON-RPC websocket client for live Moonraker notifications."""

    def __init__(self, config: MoonrakerConfig | None = None) -> None:
        self.config = config or MoonrakerConfig.from_env()
        self._request_id = 0

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    async def connect_and_identify(self) -> websockets.ClientConnection:
        websocket = await websockets.connect(self.config.websocket_url)
        identify_params: dict[str, Any] = {
            "client_name": "print-automation",
            "version": "0.1.0",
            "type": "other",
            "url": "https://github.com/local/print-automation",
        }
        if self.config.api_key:
            identify_params["api_key"] = self.config.api_key

        await self._request(
            websocket,
            "server.connection.identify",
            identify_params,
        )
        return websocket

    async def _request(
        self,
        websocket: websockets.ClientConnection,
        method: str,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
            "id": self._next_id(),
        }
        await websocket.send(json.dumps(payload))
        while True:
            message = json.loads(await websocket.recv())
            if message.get("id") == payload["id"]:
                if "error" in message:
                    raise MoonrakerError(message["error"].get("message", str(message["error"])))
                return message.get("result", {})
            # Ignore push notifications while waiting for the RPC reply.

    async def subscribe(self, objects: dict[str, list[str] | None]) -> websockets.ClientConnection:
        websocket = await self.connect_and_identify()
        await self._request(
            websocket,
            "printer.objects.subscribe",
            {"objects": objects},
        )
        return websocket

    async def listen_for_status(
        self,
        duration_seconds: float = 30.0,
        objects: dict[str, list[str] | None] | None = None,
    ) -> None:
        objects = objects or {
            "extruder": ["temperature", "target"],
            "heater_bed": ["temperature", "target"],
            "print_stats": ["state", "filename"],
        }
        websocket = await self.subscribe(objects)
        try:
            deadline = asyncio.get_running_loop().time() + duration_seconds
            while asyncio.get_running_loop().time() < deadline:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    break
                try:
                    message = json.loads(
                        await asyncio.wait_for(websocket.recv(), timeout=remaining)
                    )
                except TimeoutError:
                    break

                if message.get("method") != "notify_status_update":
                    continue

                status = message.get("params", [{}])[0]
                extruder = status.get("extruder", {})
                bed = status.get("heater_bed", {})
                stats = status.get("print_stats", {})
                print(
                    f"[update] extruder {extruder.get('temperature', '?')}°C "
                    f"(target {extruder.get('target', '?')}°C) | "
                    f"bed {bed.get('temperature', '?')}°C | "
                    f"print {stats.get('state', '?')}"
                )
        finally:
            await websocket.close()
