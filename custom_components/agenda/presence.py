"""The house left empty: who is in the zone, and what that does to the absence mode.

Pure Python, without Home Assistant.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

HOME_ZONE = "zone.home"
# minutes everyone must have been gone for
DELAY_MIN, DELAY_MAX = 1, 14 * 24 * 60

START, END = "start", "end"

Distance = Callable[[float, float, float, float], float | None]


@dataclass(frozen=True)
class Departure:
    """Nobody in the zone since then. One departure starts the absence once at most: not again
    after it was ended from afar, nor after the date it was set to end."""

    since: datetime
    used: bool = False

    def spent(self) -> Departure:
        return replace(self, used=True)


def located(
    state: str, attributes: Mapping[str, Any], zone_id: str, zone: Mapping[str, Any], distance: Distance
) -> bool | None:
    """Whether a person is in the zone, None when their place is not known.

    Home always counts. The state of a person only names the smallest zone they are in, and
    older versions of Home Assistant list no other: a wider one is measured.
    """
    if state in ("unknown", "unavailable"):
        return None
    if state == "home" or zone_id in (attributes.get("in_zones") or []):
        return True
    if zone_id == HOME_ZONE:
        return False
    if state.casefold() == str(zone.get("friendly_name", "")).casefold():
        return True
    places = [source.get(key) for source in (attributes, zone) for key in ("latitude", "longitude")]
    radius = zone.get("radius")
    if radius is None or None in places:
        return False
    away = distance(*places)
    return away is not None and away - (attributes.get("gps_accuracy") or 0) < radius


def someone(people: Iterable[bool | None]) -> bool | None:
    """Whether anyone is there, None when it cannot be told."""
    places = list(people)
    if any(places):
        return True
    return None if not places or None in places else False


def step(
    departure: Departure | None, there: bool | None, absence: Mapping[str, Any] | None, now: datetime, delay: timedelta
) -> tuple[Departure | None, str | None]:
    """The departure under way, and what to do with the absence mode."""
    if there is None:
        return departure, None
    if there:
        # an absence started by hand is left alone
        return None, END if absence and absence.get("auto") else None
    if departure is None:
        departure = Departure(now)
    if absence is None and not departure.used and now >= departure.since + delay:
        return departure.spent(), START
    return departure, None
