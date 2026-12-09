"""A minimal Chrome DevTools Protocol client for one page."""

from __future__ import annotations

import asyncio
import itertools
import json
from typing import Any

import httpx
import websockets

from ..common import SetupError

COMMAND_TIMEOUT_S = 60


def find_page_ws_url(port: int) -> str:
    """WebSocket URL of the app page on the remote debugging port (DevTools windows skipped)."""
    try:
        targets = httpx.get(f"http://127.0.0.1:{port}/json/list", timeout=5).json()
    except httpx.ConnectError:
        raise SetupError(
            f"nothing is listening on port {port}; start ToothViz with "
            f"--remote-debugging-port={port} (see README.md)"
        ) from None
    pages = [
        target
        for target in targets
        if target.get("type") == "page" and not target["url"].startswith("devtools://")
    ]
    if not pages:
        raise SetupError("no ToothViz page found on the debugging port")
    return pages[0]["webSocketDebuggerUrl"]


class CdpSession:
    """Sends commands and matches responses by id. Events from the page are ignored."""

    def __init__(self, ws: websockets.ClientConnection) -> None:
        self._ws = ws
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._reader = asyncio.create_task(self._read_responses())

    @classmethod
    async def connect(cls, ws_url: str) -> CdpSession:
        return cls(await websockets.connect(ws_url, max_size=None))

    async def close(self) -> None:
        self._reader.cancel()
        await self._ws.close()

    async def send(self, method: str, **params: Any) -> dict:
        command_id = next(self._ids)
        response = asyncio.get_running_loop().create_future()
        self._pending[command_id] = response
        await self._ws.send(json.dumps({"id": command_id, "method": method, "params": params}))
        return await asyncio.wait_for(response, timeout=COMMAND_TIMEOUT_S)

    async def evaluate(self, expression: str) -> Any:
        """Evaluate JavaScript in the page, awaiting a returned promise; returns its JSON value."""
        result = await self.send(
            "Runtime.evaluate", expression=expression, awaitPromise=True, returnByValue=True
        )
        if "exceptionDetails" in result:
            raise RuntimeError(f"page error: {result['exceptionDetails']}")
        return result["result"].get("value")

    async def _read_responses(self) -> None:
        try:
            async for raw in self._ws:
                message = json.loads(raw)
                response = self._pending.pop(message.get("id"), None)
                if response is None or response.done():
                    continue  # an event, or a command that already timed out
                if "error" in message:
                    response.set_exception(RuntimeError(f"CDP error: {message['error']}"))
                else:
                    response.set_result(message.get("result", {}))
        finally:
            # Without this, commands sent before the page closed would wait for the full timeout.
            for response in self._pending.values():
                if not response.done():
                    response.set_exception(ConnectionError("DevTools connection closed"))
            self._pending.clear()
