"""Minimal Hue CLIP API v2 client used by HueExtend.

Gradient lights such as the Festavia are only controllable through the v2 API,
and only the parts of it this integration needs are implemented here.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import json
import logging
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)


class HueApiError(Exception):
    """Raised when the bridge rejects a request."""


class HueConnectionError(HueApiError):
    """Raised when the bridge cannot be reached."""


class HueAuthError(HueApiError):
    """Raised when the application key is rejected."""


class HueBridgeClient:
    """Talks to a single Hue bridge over CLIP v2."""

    def __init__(self, session: aiohttp.ClientSession, host: str, app_key: str) -> None:
        """Initialize the client."""
        self._session = session
        self.host = host
        self._app_key = app_key

    @property
    def _headers(self) -> dict[str, str]:
        return {"hue-application-key": self._app_key}

    def _url(self, path: str) -> str:
        return f"https://{self.host}{path}"

    async def request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Send a request and return the `data` list of the response."""
        try:
            async with self._session.request(
                method,
                self._url(path),
                headers=self._headers,
                json=payload,
                ssl=False,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status in (401, 403):
                    raise HueAuthError("Application key was rejected by the bridge")
                body = await resp.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise HueConnectionError(f"Error talking to bridge {self.host}: {err}") from err

        errors = (body or {}).get("errors") or []
        if errors:
            raise HueApiError("; ".join(e.get("description", str(e)) for e in errors))
        return (body or {}).get("data") or []

    async def get_resources(self, resource_type: str) -> list[dict[str, Any]]:
        """Return all resources of a given type (light, device, ...)."""
        return await self.request("GET", f"/clip/v2/resource/{resource_type}")

    async def get_bridge(self) -> dict[str, Any]:
        """Return the bridge resource."""
        data = await self.get_resources("bridge")
        if not data:
            raise HueApiError("Bridge resource missing")
        return data[0]

    async def put_light(self, light_id: str, payload: dict[str, Any]) -> None:
        """Update a light resource."""
        _LOGGER.debug("PUT light %s: %s", light_id, payload)
        await self.request("PUT", f"/clip/v2/resource/light/{light_id}", payload)

    async def create_scene(self, payload: dict[str, Any]) -> str:
        """Create a scene and return its id."""
        _LOGGER.debug("POST scene: %s", payload)
        data = await self.request("POST", "/clip/v2/resource/scene", payload)
        if not data or "rid" not in data[0]:
            raise HueApiError("Bridge did not return the new scene id")
        return data[0]["rid"]

    async def put_scene(self, scene_id: str, payload: dict[str, Any]) -> None:
        """Update or recall a scene."""
        _LOGGER.debug("PUT scene %s: %s", scene_id, payload)
        await self.request("PUT", f"/clip/v2/resource/scene/{scene_id}", payload)

    async def event_stream(self) -> AsyncIterator[list[dict[str, Any]]]:
        """Yield event batches from the bridge's server-sent event stream.

        Returns when the bridge closes the connection; the caller reconnects.
        """
        headers = {**self._headers, "Accept": "text/event-stream"}
        try:
            async with self._session.get(
                self._url("/eventstream/clip/v2"),
                headers=headers,
                ssl=False,
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=None),
            ) as resp:
                if resp.status in (401, 403):
                    raise HueAuthError("Application key was rejected by the bridge")
                if resp.status != 200:
                    raise HueConnectionError(f"Event stream returned HTTP {resp.status}")
                async for raw_line in resp.content:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        events = json.loads(line[5:].strip())
                    except ValueError:
                        _LOGGER.debug("Skipping malformed event line: %s", line)
                        continue
                    if isinstance(events, list):
                        yield events
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise HueConnectionError(f"Event stream from {self.host} failed: {err}") from err
