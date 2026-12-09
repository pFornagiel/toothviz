"""A left-button drag on the 3D render tile, made of synthetic mouse events.

The events go through the app's own pointer handlers, the same path as a real
drag, so the reduced pixel ratio during interaction is part of the measurement.
"""

from __future__ import annotations

import asyncio
import math
import time

from .cdp import CdpSession

RADIUS_FRACTION = 0.25  # circle radius, as a fraction of the tile's shorter side
SECONDS_PER_REVOLUTION = 2.0
# The pointer spirals out from the centre over this time, so the drag moves past
# the app's 6-px click threshold in small steps instead of one jump.
RAMP_S = 0.3


async def drag_in_circles(cdp: CdpSession, tile: dict, seconds: float, events_per_s: float) -> int:
    """Press at the tile centre, circle around it for ``seconds``, release.

    Returns the number of mouse-move events sent.
    """
    centre_x = tile["x"] + tile["width"] / 2
    centre_y = tile["y"] + tile["height"] / 2
    radius = RADIUS_FRACTION * min(tile["width"], tile["height"])

    await _mouse(cdp, "mouseMoved", centre_x, centre_y, buttons=0)
    await _mouse(cdp, "mousePressed", centre_x, centre_y, buttons=1, button="left", clickCount=1)

    x, y = centre_x, centre_y
    events = 0
    started = time.monotonic()
    while (elapsed := time.monotonic() - started) < seconds:
        x, y = pointer_position(centre_x, centre_y, radius, elapsed)
        await _mouse(cdp, "mouseMoved", x, y, buttons=1, button="left")
        events += 1
        # Sleep until the next scheduled event rather than a fixed period, so
        # time spent sending does not lower the event rate.
        next_event_at = started + events / events_per_s
        await asyncio.sleep(max(0.0, next_event_at - time.monotonic()))

    await _mouse(cdp, "mouseReleased", x, y, buttons=0, button="left", clickCount=1)
    return events


def pointer_position(
    centre_x: float, centre_y: float, radius: float, elapsed_s: float
) -> tuple[float, float]:
    current_radius = radius * min(1.0, elapsed_s / RAMP_S)
    angle = 2 * math.pi * elapsed_s / SECONDS_PER_REVOLUTION
    return (
        centre_x + current_radius * math.cos(angle),
        centre_y + current_radius * math.sin(angle),
    )


async def _mouse(cdp: CdpSession, event_type: str, x: float, y: float, **fields: object) -> None:
    await cdp.send("Input.dispatchMouseEvent", type=event_type, x=x, y=y, **fields)
