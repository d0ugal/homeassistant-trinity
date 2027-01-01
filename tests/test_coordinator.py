"""Tests for the coordinator, with Home Assistant and the stream reader faked."""

import asyncio
import importlib
import sys
import types
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from PIL import Image

COMPONENT = Path(__file__).parent.parent / "custom_components" / "trinity"


def _load_coordinator():
    """Import coordinator.py without Home Assistant installed."""
    for name in (
        "homeassistant",
        "homeassistant.components",
        "homeassistant.components.mqtt",
        "homeassistant.config_entries",
        "homeassistant.core",
        "homeassistant.helpers",
        "homeassistant.helpers.aiohttp_client",
        "homeassistant.helpers.event",
        "homeassistant.helpers.storage",
    ):
        sys.modules.setdefault(name, MagicMock())
    package = types.ModuleType("trinity")
    package.__path__ = [str(COMPONENT)]
    sys.modules["trinity"] = package
    return importlib.import_module("trinity.coordinator")


module = _load_coordinator()


def _coordinator(stored=None):
    hass = MagicMock()
    hass.states.get.return_value = None
    hass.services.async_call = AsyncMock()
    hass.async_create_task = asyncio.get_running_loop().create_task

    async def run_job(func, *args):
        return func(*args)

    hass.async_add_executor_job = run_job
    entry = MagicMock()
    entry.data = {module.CONF_TOPIC: "matrix/image"}
    coordinator = module.TrinityCoordinator(hass, entry)
    coordinator._store = MagicMock(
        async_load=AsyncMock(return_value=stored), async_save=AsyncMock()
    )
    coordinator.published = []

    async def publish(payload):
        coordinator.published.append(payload)

    coordinator._publish = publish
    return coordinator


def test_reverting_keeps_position_and_fit(tmp_path):
    """The default image must come back as it was first shown."""
    path = tmp_path / "wide.png"
    image = Image.new("RGB", (128, 64), (200, 0, 0))
    image.paste((0, 200, 0), (0, 0, 32, 64))
    image.save(path)

    async def run():
        coordinator = _coordinator()
        await coordinator.do_display_image(
            path=str(path), line1="HELLO", position="bottom", fit="contain"
        )
        await coordinator._replay_default()
        first, replayed = coordinator.published
        assert replayed == first

    asyncio.run(run())


def test_missing_default_image_does_not_stop_loading(tmp_path):
    async def run():
        stored = {"mode": module.DISPLAY_MODE_IMAGE, "attrs": {"path": str(tmp_path / "gone.png")}}
        await _coordinator(stored).async_load_and_replay()

    asyncio.run(run())


def test_replaced_stream_stops_when_the_new_one_fails(monkeypatch):
    """The old stream runs on until the new one has a frame, which may never come."""

    def refuse(*args, **kwargs):
        raise OSError("connection refused")

    monkeypatch.setitem(sys.modules, "av", MagicMock(open=refuse))

    async def run():
        coordinator = _coordinator()
        old = asyncio.create_task(asyncio.sleep(60))
        coordinator._stream_task = old
        await coordinator.do_display_url("http://camera.invalid/stream")
        await asyncio.wait([old], timeout=2)
        assert old.cancelled(), "the old stream is still running and can no longer be stopped"

    asyncio.run(run())
