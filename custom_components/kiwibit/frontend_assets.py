"""Expose only the packaged JavaScript resources, with browser caching disabled."""
from pathlib import Path

from homeassistant.components.http import StaticPathConfig


async def register_frontend(hass):
    folder = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths([
        StaticPathConfig(
            "/kiwibit/frontend/kiwibit-live-card.js",
            str(folder / "kiwibit-live-card.js"),
            False,
        ),
        StaticPathConfig(
            "/kiwibit/frontend/kiwibit-recordings-card.js",
            str(folder / "kiwibit-recordings-card.js"),
            False,
        ),
    ])
