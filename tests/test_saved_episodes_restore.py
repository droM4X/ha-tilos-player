"""Regression: restoring saved episodes must re-publish the select states.

On a Home Assistant restart the saved episodes are loaded from the Store in
``TilosSavedEpisodesSensor.async_added_to_hass``. The show/episode selects cache
their ``options`` in their HA state, so they have to be told to write it again
once the restore has populated the runtime — otherwise the "Mentett epizódok"
entry stays out of the dropdown until the next unrelated state write.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path
from unittest.mock import MagicMock


def _install_ha_stubs() -> None:
    """Minimum fake HA surface needed to import the integration in plain pytest."""
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    if "custom_components.tilos_player" in sys.modules:
        return

    for name in (
        "homeassistant",
        "homeassistant.helpers",
        "homeassistant.components",
        "homeassistant.components.lovelace",
    ):
        module = types.ModuleType(name)
        module.__path__ = []
        sys.modules.setdefault(name, module)

    core = sys.modules.setdefault("homeassistant.core", MagicMock())

    def callback(func):
        return func

    core.callback = callback

    exceptions = sys.modules.setdefault("homeassistant.exceptions", MagicMock())

    class HomeAssistantError(Exception):
        pass

    exceptions.HomeAssistantError = HomeAssistantError

    for name in (
        "aiohttp",
        "voluptuous",
        "homeassistant.config_entries",
        "homeassistant.const",
        "homeassistant.loader",
        "homeassistant.helpers.config_validation",
        "homeassistant.helpers.aiohttp_client",
        "homeassistant.helpers.device_registry",
        "homeassistant.helpers.entity_platform",
        "homeassistant.helpers.event",
        "homeassistant.helpers.storage",
        "homeassistant.helpers.update_coordinator",
        "homeassistant.components.select",
        "homeassistant.components.frontend",
        "homeassistant.components.http",
        "homeassistant.components.lovelace.resources",
    ):
        sys.modules.setdefault(name, MagicMock())

    # Real base classes: the select entities subclass them at import time.
    sys.modules["homeassistant.components.select"].SelectEntity = type(
        "SelectEntity", (), {}
    )

    class CoordinatorEntity:
        def __init__(self, coordinator):
            self.coordinator = coordinator

        async def async_added_to_hass(self):
            pass

        async def async_will_remove_from_hass(self):
            pass

        def async_write_ha_state(self):
            pass

    sys.modules[
        "homeassistant.helpers.update_coordinator"
    ].CoordinatorEntity = CoordinatorEntity


_install_ha_stubs()

from custom_components.tilos_player import (  # noqa: E402
    TilosRuntimeData,
    episode_from_payload,
    mp3_url_from_m3u,
    restore_saved_episodes,
    saved_episode_key,
)
from custom_components.tilos_player.const import (  # noqa: E402
    SAVED_EPISODES_LABEL,
)


def _runtime() -> TilosRuntimeData:
    coordinator = MagicMock()
    coordinator.data = []
    return TilosRuntimeData(
        coordinator=coordinator,
        lookback_days=120,
        media_player_entity="media_player.test",
    )


def _payload(key: str) -> dict:
    return {
        "key": key,
        "title": "Egy műsor",
        "show_name": "Valamelyik műsor",
        "alias": "valamelyik",
        "url": f"https://tilos.hu/cache/{key}.mp3",
        "m3u_url": "",
        "timestamp": 1784282400000,
        "description": "",
        "image_url": "",
    }


def test_restore_announces_saved_episodes_to_listeners():
    runtime = _runtime()
    announcements: list[int] = []
    runtime.saved_episodes_listeners.add(
        lambda: announcements.append(len(runtime.saved_episodes))
    )

    restore_saved_episodes(runtime, [_payload("tilos-20260717-100000-120000")])

    assert len(runtime.saved_episodes) == 1
    assert announcements == [1], (
        "restore must notify the selects, otherwise the 'Mentett epizódok' "
        "entry is missing from the dropdown until the next state write"
    )


def test_restored_saved_episodes_make_the_show_option_available():
    from custom_components.tilos_player.select import TilosShowSelect

    runtime = _runtime()
    show_select = TilosShowSelect(MagicMock(), MagicMock(), runtime, MagicMock())
    published: list[list[str]] = []

    def write_state() -> None:
        published.append(list(show_select.options))

    show_select.async_write_ha_state = write_state
    # What async_added_to_hass does before the first state write.
    runtime.saved_episodes_listeners.add(
        show_select._handle_saved_episodes_changed
    )
    write_state()  # the initial, pre-restore state the card sees
    assert SAVED_EPISODES_LABEL not in published[-1]

    restore_saved_episodes(runtime, [_payload("tilos-20260717-100000-120000")])

    assert SAVED_EPISODES_LABEL in published[-1], (
        "the dropdown must show the saved entry on the first load, not only "
        "after the user picks another show"
    )
    assert saved_episode_key(next(iter(runtime.saved_episodes.values()))) == (
        "tilos-20260717-100000-120000"
    )


def test_mp3_url_keeps_archive_mp3_path():
    assert mp3_url_from_m3u(
        "https://archive.tilos.hu/mp3/tilos-20261230-100418-120000.m3u"
    ) == "https://archive.tilos.hu/mp3/tilos-20261230-100418-120000.mp3"


def test_saved_episode_migrates_legacy_cache_url():
    payload = _payload("tilos-20260717-100000-120000")
    payload["url"] = (
        "https://archive.tilos.hu/cache/tilos-20260717-100000-120000.mp3"
    )

    episode = episode_from_payload(payload)

    assert episode is not None
    assert episode.url == (
        "https://archive.tilos.hu/mp3/tilos-20260717-100000-120000.mp3"
    )
