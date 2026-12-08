"""Starts the absence mode when everyone has left, and ends it when someone is back."""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import TrackStates, async_track_point_in_time, async_track_state_change_filtered
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

from . import presence

if TYPE_CHECKING:
    from .shared import Shared


class Watcher:
    def __init__(self, hass: HomeAssistant, shared: Shared) -> None:
        self.hass = hass
        self.shared = shared
        # {"zone": "zone.home", "delay": minutes}, None when the absence mode is only started by hand
        self.settings: dict[str, Any] | None = None
        self.departure: presence.Departure | None = None
        # where each person was last known to be
        self._last: dict[str, bool] = {}
        self._running = False
        self._unsub_people: CALLBACK_TYPE | None = None
        self._unsub_due: CALLBACK_TYPE | None = None

    def load(self, data: dict[str, Any]) -> None:
        self.settings = data.get("auto_absence")
        stored = data.get("departure")
        since = dt_util.parse_datetime(stored["since"]) if stored else None
        if self.settings and since:
            self.departure = presence.Departure(since, bool(stored.get("used")))

    def storage(self) -> dict[str, Any]:
        """Nothing while it is off."""
        if not self.settings:
            return {}
        away = self.departure
        return {
            "auto_absence": self.settings,
            "departure": {"since": away.since.isoformat(), "used": away.used} if away else None,
        }

    @callback
    def start(self) -> None:
        """Home Assistant is up: people are where they say."""
        self._running = True
        self._track()

    @callback
    def configure(self, settings: dict[str, Any] | None) -> None:
        """New settings, for the caller to save."""
        if settings == self.settings:
            return
        self.settings = settings
        self._last.clear()
        if settings is None:
            self.departure = None
            if self.shared.absence:
                # nothing ends it any more: as if started by hand
                self.shared.absence.pop("auto", None)
        self._track()

    @callback
    def rename(self, old: str, new: str) -> bool:
        if not self.settings or self.settings["zone"] != old:
            return False
        self.settings = {**self.settings, "zone": new}
        return True

    @callback
    def spend(self) -> None:
        """The absence mode was started or ended by hand, or came to its date."""
        if self.departure:
            self.departure = self.departure.spent()

    @callback
    def _track(self) -> None:
        if self._unsub_people:
            self._unsub_people()
            self._unsub_people = None
        if self.settings and self._running:
            self._unsub_people = async_track_state_change_filtered(
                self.hass, TrackStates(False, set(), {"person"}), self._evaluate
            ).async_remove
        self._evaluate()

    def people(self) -> dict[str, bool | None]:
        """Whether each person is in the zone, those without any device to locate them left out."""
        if not self.settings:
            return {}
        zone_id = self.settings["zone"]
        zone = self.hass.states.get(zone_id)
        found: dict[str, bool | None] = {}
        for state in self.hass.states.async_all("person"):
            if state.attributes.get("device_trackers") == []:
                continue
            here = presence.located(state.state, state.attributes, zone_id, zone.attributes if zone else {}, distance)
            if here is not None:
                self._last[state.entity_id] = here
            found[state.entity_id] = self._last.get(state.entity_id)
        return found

    @callback
    def _evaluate(self, _event: Any = None) -> None:
        if self._unsub_due:
            self._unsub_due()
            self._unsub_due = None
        if not self.settings or not self._running:
            return
        now = dt_util.utcnow()
        delay = timedelta(minutes=self.settings["delay"])
        before = self.departure
        there = presence.someone(self.people().values())
        self.departure, action = presence.step(before, there, self.shared.absence, now, delay)
        if action:
            self.hass.async_create_task(self.shared.async_set_absence(action == presence.START, auto=True))
            return
        if self.departure != before:
            self.hass.async_create_task(self.shared.async_save())
        if there is False and self.departure and not self.departure.used:
            due = self.departure.since + delay
            if due > now:
                self._unsub_due = async_track_point_in_time(self.hass, self._evaluate, due)

    def as_dict(self) -> dict[str, Any]:
        """For the shared settings of the panel."""
        people = self.people()
        return {
            "here": [entity_id for entity_id, here in people.items() if here],
            "unknown": [entity_id for entity_id, here in people.items() if here is None],
            "away": [entity_id for entity_id, here in people.items() if here is False],
        }
