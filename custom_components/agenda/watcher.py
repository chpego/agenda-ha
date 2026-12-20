"""The absence that starts when everyone has left and ends when someone is back.

The house has one, and so has each agenda with a zone, a delay or people of its own.
"""

from __future__ import annotations

from collections.abc import Mapping
import copy
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import TrackStates, async_track_point_in_time, async_track_state_change_filtered
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

from . import presence, rename

if TYPE_CHECKING:
    from .manager import Agenda
    from .shared import Shared


class Watcher:
    """Who is in a zone, and what it starts and ends."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        # {"zone": "zone.home", "delay": minutes, "people": ["person.alex"]}, without people for
        # everyone; None while nothing starts on its own
        self.settings: dict[str, Any] | None = None
        self.departure: presence.Departure | None = None
        # where each person was last known to be
        self._last: dict[str, bool] = {}
        self._running = False
        self._unsub_start: CALLBACK_TYPE | None = None
        self._unsub_people: CALLBACK_TYPE | None = None
        self._unsub_due: CALLBACK_TYPE | None = None

    def absence(self) -> Mapping[str, Any] | None:
        """The absence under way, with "auto" when it started here."""
        raise NotImplementedError

    async def async_set(self, active: bool) -> None:
        raise NotImplementedError

    def save(self) -> None:
        raise NotImplementedError

    def _restore(self, stored: dict[str, Any] | None) -> None:
        since = dt_util.parse_datetime(stored["since"]) if stored else None
        if self.settings and since:
            self.departure = presence.Departure(since, bool(stored.get("used")))

    def _stored(self) -> dict[str, Any] | None:
        away = self.departure
        return {"since": away.since.isoformat(), "used": away.used} if away else None

    @callback
    def attach(self) -> None:
        """Watch once Home Assistant is up: people are then where they say."""
        self._unsub_start = async_at_started(self.hass, self._start)

    @callback
    def _start(self, _hass: HomeAssistant) -> None:
        self._running = True
        self._track()

    @callback
    def detach(self) -> None:
        self._running = False
        if self._unsub_start:
            self._unsub_start()
            self._unsub_start = None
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
        self._track()

    @callback
    def spend(self) -> None:
        """The absence of the house was started or ended by hand, or came to its date."""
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
        wanted = self.settings.get("people")
        found: dict[str, bool | None] = {}
        for state in self.hass.states.async_all("person"):
            if wanted and state.entity_id not in wanted or state.attributes.get("device_trackers") == []:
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
        self.departure, action = presence.step(before, there, self.absence(), now, delay)
        if action:
            self.hass.async_create_task(self.async_set(action == presence.START))
            return
        if self.departure != before:
            self.save()
        if there is False and self.departure and not self.departure.used:
            due = self.departure.since + delay
            if due > now:
                self._unsub_due = async_track_point_in_time(self.hass, self._evaluate, due)

    def as_dict(self) -> dict[str, Any]:
        """For the settings of the panel."""
        people = self.people()
        return {
            "here": [entity_id for entity_id, here in people.items() if here],
            "unknown": [entity_id for entity_id, here in people.items() if here is None],
            "away": [entity_id for entity_id, here in people.items() if here is False],
        }


class HouseWatcher(Watcher):
    """The absence mode of the whole house."""

    def __init__(self, hass: HomeAssistant, shared: Shared) -> None:
        super().__init__(hass)
        self.shared = shared

    def load(self, data: dict[str, Any]) -> None:
        self.settings = data.get("auto_absence")
        self._restore(data.get("departure"))

    def storage(self) -> dict[str, Any]:
        """Nothing while it is off."""
        return {"auto_absence": self.settings, "departure": self._stored()} if self.settings else {}

    def absence(self) -> Mapping[str, Any] | None:
        return self.shared.absence

    async def async_set(self, active: bool) -> None:
        await self.shared.async_set_absence(active, auto=True)

    def save(self) -> None:
        self.hass.async_create_task(self.shared.async_save())

    @callback
    def configure(self, settings: dict[str, Any] | None) -> None:
        if settings is None and self.shared.absence:
            # nothing ends it any more: as if started by hand
            self.shared.absence.pop("auto", None)
        super().configure(settings)

    @callback
    def rename(self, old: str, new: str) -> bool:
        settings = copy.deepcopy(self.settings)
        if not rename.in_presence(settings, old, new):
            return False
        self.configure(settings)
        return True


class AgendaWatcher(Watcher):
    """The absence of one agenda, when it does not go by the zone and the people of the house."""

    def __init__(self, agenda: Agenda) -> None:
        super().__init__(agenda.hass)
        self.agenda = agenda
        self.away = False

    def _own(self) -> dict[str, Any] | None:
        settings = self.agenda.settings
        return copy.deepcopy(settings.get("auto_absence") or None) if settings.get("follow_absence", True) else None

    def load(self, runtime: dict[str, Any]) -> None:
        self.settings = self._own()
        self._restore(runtime.get("departure"))
        self.away = bool(self.settings and runtime.get("away"))

    def storage(self) -> dict[str, Any]:
        return {"departure": self._stored(), "away": self.away} if self.settings else {}

    @callback
    def sync(self) -> None:
        """The settings of the agenda changed."""
        self.configure(self._own())

    def absence(self) -> Mapping[str, Any] | None:
        if self.away:
            return {"until": None, "auto": True}
        house = self.agenda.shared.absence
        return None if house and house.get("auto") else house

    async def async_set(self, active: bool) -> None:
        self.away = active and self.settings is not None
        self.save()
        await self.agenda.async_absence_changed()

    def save(self) -> None:
        self.agenda.save_runtime()

    @callback
    def configure(self, settings: dict[str, Any] | None) -> None:
        if settings is None:
            self.away = False
        super().configure(settings)

    @callback
    def spend(self) -> None:
        super().spend()
        self.away = False
        if self.settings:
            self.save()
