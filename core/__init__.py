"""Módulo core: configurações, debounce e orquestrador central do Setup Hub."""

from .config_manager import ConfigManager
from .debouncer import StateDebouncer
from .hub import SetupHubManager

__all__ = ["ConfigManager", "StateDebouncer", "SetupHubManager"]
