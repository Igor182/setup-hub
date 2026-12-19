"""Camada de providers isolados de hardware do Setup Hub."""

from .base import BaseProvider, ProviderStatus
from .dualsense_provider import DualSenseProvider
from .mvave_chocolate import MVaveChocolateProvider
from .rgb_universal import RGBUniversalProvider
from .smart_lamp import SmartLampProvider
from .tdagger_bora import TDaggerBoraProvider

__all__ = [
    "BaseProvider",
    "ProviderStatus",
    "DualSenseProvider",
    "MVaveChocolateProvider",
    "SmartLampProvider",
    "RGBUniversalProvider",
    "TDaggerBoraProvider",
]
