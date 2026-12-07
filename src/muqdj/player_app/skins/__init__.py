"""One skin per theme. theme.skin() returns the active one."""

from __future__ import annotations

from importlib import import_module

_MODULES = {
    "standard_dark": ("standard", "StandardSkin"),
    "standard_light": ("standard", "StandardSkin"),
    "liquid_metal": ("liquid", "LiquidSkin"),
    "apple": ("apple", "AppleSkin"),
    "tuner": ("tuner", "TunerSkin"),
    "pink": ("pink", "PinkSkin"),
    "aero": ("aero", "AeroSkin"),
    "modern": ("modern", "ModernSkin"),
}

_cache: dict[str, object] = {}


def get(theme_id: str):
    mod, cls = _MODULES.get(theme_id, _MODULES["tuner"])
    key = f"{mod}.{cls}"
    if key not in _cache:
        _cache[key] = getattr(import_module(f".{mod}", __name__), cls)()
    return _cache[key]
