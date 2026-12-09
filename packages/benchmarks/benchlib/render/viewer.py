"""The ToothViz viewer page, driven over the DevTools protocol."""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from ..common import SetupError
from .cdp import CdpSession, find_page_ws_url

# Installs window.__tvBench in the page, see the comment at the top of the file.
PAGE_HELPERS_JS = (Path(__file__).parent / "page_helpers.js").read_text()

POLL_INTERVAL_S = 0.5
AFTER_NAVIGATION_S = 1.0
AFTER_SCAN_LOADED_S = 2.0  # textures upload and the first frames settle
AFTER_LAYOUT_CHANGE_S = 1.5
AFTER_BRING_TO_FRONT_S = 0.3


@dataclass(frozen=True)
class Recording:
    frame_times_ms: list[float]  # requestAnimationFrame timestamps
    draw_durations_ms: list[float]  # CPU time of each NiiVue drawScene() call


@contextlib.asynccontextmanager
async def connected_viewer(port: int) -> AsyncIterator[Viewer]:
    cdp = await CdpSession.connect(find_page_ws_url(port))
    try:
        await cdp.send("Page.enable")
        await cdp.send("Page.bringToFront")
        yield Viewer(cdp)
    finally:
        await cdp.close()


class Viewer:
    def __init__(self, cdp: CdpSession) -> None:
        self.cdp = cdp

    # -- Opening a scan ------------------------------------------------------

    async def find_study_id(self, name: str) -> str:
        """Id of the study with this name: an exact match, or else the only partial match."""
        studies = await self.cdp.evaluate(f"""
            fetch('/storage/studies?page_size=100&name=' + encodeURIComponent({json.dumps(name)}))
              .then((response) => response.json())
              .then((page) => page.items.map((study) => ({{ id: study.id, name: study.name }})))
        """)
        exact = [study for study in studies if study["name"] == name]
        if exact:
            return exact[0]["id"]
        if len(studies) == 1:
            return studies[0]["id"]
        if not studies:
            raise SetupError(f"no study named {name!r}")
        names = ", ".join(repr(study["name"]) for study in studies)
        raise SetupError(f"{name!r} matches several studies ({names}); give the full name")

    async def open_study(self, study_id: str, timeout_s: float) -> None:
        # The backend serves the app only at "/", so load that and open the
        # viewer through the client-side router instead of loading
        # /visualize/<id> directly.
        app_url = await self.cdp.evaluate("location.origin + '/' + location.search")
        await self.cdp.send("Page.navigate", url=app_url)
        await self._wait_for(
            "Boolean(document.querySelector('#root')?.childElementCount)", timeout_s, "the app"
        )
        viewer_path = json.dumps(f"/visualize/{study_id}")
        await self.cdp.evaluate(f"""
            history.pushState(null, '', {viewer_path} + location.search);
            dispatchEvent(new PopStateEvent('popstate'));
        """)
        await asyncio.sleep(AFTER_NAVIGATION_S)

    async def wait_until_scan_loaded(self, timeout_s: float) -> None:
        # The helpers are installed in the same expression that is polled, so
        # they are back even if the page reloaded while the scan was loading.
        await self._wait_for(
            f"({PAGE_HELPERS_JS}) && window.__tvBench.state().ready", timeout_s, "the scan to load"
        )
        await asyncio.sleep(AFTER_SCAN_LOADED_S)

    # -- Layout and window ---------------------------------------------------

    async def select_layout(self, label: str) -> None:
        """Click a slice-type button of the sidebar; its aria-label is the label shown."""
        selector = json.dumps(f"button[aria-label={json.dumps(label)}]")
        clicked = await self.cdp.evaluate(f"""
            (() => {{
              const button = document.querySelector({selector});
              button?.click();
              return Boolean(button);
            }})()
        """)
        if not clicked:
            raise SetupError(
                f"layout button {label!r} not found; open the 'Render View' section of the sidebar"
            )
        await asyncio.sleep(AFTER_LAYOUT_CHANGE_S)

    async def ensure_visible(self) -> None:
        """Chromium throttles animation frames of hidden windows, which would spoil the numbers."""
        await self.cdp.send("Page.bringToFront")
        await asyncio.sleep(AFTER_BRING_TO_FRONT_S)
        if await self.cdp.evaluate("document.visibilityState") != "visible":
            raise SetupError(
                "the ToothViz window is hidden or covered, so Chromium throttles its frames; "
                "bring it to the front, keep it uncovered, and run again"
            )

    # -- Page state (needs the helpers, installed by wait_until_scan_loaded) --

    async def state(self) -> dict:
        """Canvas size, pixel ratio, window size and scan dimensions."""
        return await self.cdp.evaluate("window.__tvBench.state()")

    async def render_tile(self) -> dict | None:
        """``{x, y, width, height, fractionOfCanvas}`` of the 3D tile in CSS pixels, or None."""
        return await self.cdp.evaluate("window.__tvBench.renderTile()")

    async def gl_info(self) -> dict | None:
        return await self.cdp.evaluate("window.__tvBench.glInfo()")

    async def browser_version(self) -> str | None:
        return (await self.cdp.send("Browser.getVersion")).get("product")

    async def start_recording(self) -> None:
        await self.cdp.evaluate("window.__tvBench.startRecording()")

    async def stop_recording(self) -> Recording:
        data = await self.cdp.evaluate("window.__tvBench.stopRecording()")
        return Recording(data["frameTimes"], data["drawDurations"])

    # ------------------------------------------------------------------------

    async def _wait_for(self, expression: str, timeout_s: float, what: str) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                if await self.cdp.evaluate(expression):
                    return
            except RuntimeError:
                pass  # the page may throw while it is still loading
            await asyncio.sleep(POLL_INTERVAL_S)
        raise SetupError(f"timed out after {timeout_s:.0f} s waiting for {what}")
