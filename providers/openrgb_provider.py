"""Alias de compatibilidade para o provider OpenRGB (`providers.rgb_universal`)."""

from .rgb_universal import (
    RGBUniversalConfig,
    RGBUniversalProvider,
    clamp_to_mode_bounds,
    match_openrgb_mode,
    pct_to_mode_bounds,
    serialize_openrgb_mode,
)

OpenRGBProvider = RGBUniversalProvider

__all__ = [
    "OpenRGBProvider",
    "RGBUniversalConfig",
    "RGBUniversalProvider",
    "clamp_to_mode_bounds",
    "match_openrgb_mode",
    "pct_to_mode_bounds",
    "serialize_openrgb_mode",
]
