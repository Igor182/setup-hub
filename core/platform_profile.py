"""Detecção de plataforma (Windows vs. Linux/Arch) e perfil de módulos visíveis do Setup Hub."""

from __future__ import annotations

from pathlib import Path
import platform
from typing import Any

from core.paths import is_frozen

VALID_PROFILE_MODES = ("auto", "windows", "linux")

ALL_PROVIDERS_ORDER = (
    "smart_lamp",
    "tdagger_bora",
    "dualsense",
    "rgb_universal",
    "mvave_chocolate",
)

ALL_TABS_ORDER = (
    "scenes",
    "smart_lamp",
    "tdagger_bora",
    "dualsense",
    "rgb_universal",
    "mvave_chocolate",
    "settings",
)

# Módulos exclusivos do setup desktop Windows (ocultos no perfil Linux/laptop)
WINDOWS_ONLY_PROVIDERS = frozenset({"tdagger_bora", "mvave_chocolate"})


def detect_os_profile(system_name: str | None = None) -> str:
    """Detecta automaticamente o perfil base (`windows` ou `linux`) via `platform.system()`."""
    raw = (system_name if system_name is not None else platform.system()).strip().lower()
    if raw.startswith("win"):
        return "windows"
    return "linux"


def detect_os_label(system_name: str | None = None) -> str:
    """Retorna rótulo legível do sistema operacional (ex.: `Windows`, `Arch Linux`, `Linux`)."""
    detected = detect_os_profile(system_name)
    if detected == "windows":
        return "Windows"

    if system_name is None:
        os_release = Path("/etc/os-release")
        if os_release.exists():
            try:
                for line in os_release.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if line.startswith("NAME="):
                        val = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if val:
                            return val
            except Exception:
                pass
    return "Linux"


def normalize_profile_mode(mode: str | None) -> str:
    cleaned = str(mode or "auto").strip().lower()
    return cleaned if cleaned in VALID_PROFILE_MODES else "auto"


def is_provider_visible_in_profile(
    provider_id: str,
    active_profile: str,
    provider_status: dict[str, Any] | None = None,
) -> bool:
    """Define se um provider deve aparecer na barra lateral e no contador de status do perfil ativo."""
    if active_profile != "linux":
        return True

    if provider_id == "smart_lamp":
        return True

    if provider_id in WINDOWS_ONLY_PROVIDERS:
        return False

    st = provider_status or {}
    connected = bool(st.get("connected", False))
    state = st.get("state") if isinstance(st.get("state"), dict) else {}

    if provider_id == "dualsense":
        # Exibe DualSense no perfil Linux quando conectado ou marcado como suportado
        return connected or bool(state.get("linux_supported", False))

    if provider_id == "rgb_universal":
        # Exibe OpenRGB no perfil Linux apenas se o servidor OpenRGB estiver ativo/conectado
        return connected

    return connected


def build_platform_info(
    configured_mode: str | None = "auto",
    *,
    providers_status: dict[str, dict[str, Any]] | None = None,
    system_name: str | None = None,
) -> dict[str, Any]:
    """Monta metadados completos da plataforma ativa e lista de abas/providers visíveis."""
    mode = normalize_profile_mode(configured_mode)
    detected = detect_os_profile(system_name)
    active = detected if mode == "auto" else mode
    os_label = detect_os_label(system_name)

    statuses = providers_status or {}
    visible_providers: list[str] = []
    hidden_providers: list[str] = []

    for pid in ALL_PROVIDERS_ORDER:
        if pid not in statuses and statuses:
            continue
        if is_provider_visible_in_profile(pid, active, statuses.get(pid)):
            visible_providers.append(pid)
        else:
            hidden_providers.append(pid)

    visible_tabs = [
        tab
        for tab in ALL_TABS_ORDER
        if tab in ("scenes", "settings") or tab in visible_providers
    ]

    if active == "windows":
        badge = "Windows"
        profile_label = "Windows (Completo)"
    else:
        badge = os_label if detected == "linux" else "Linux (Enxuto)"
        profile_label = "Laptop (Arch Linux / Enxuto)"

    return {
        "mode": mode,
        "detected": detected,
        "active": active,
        "os_label": os_label,
        "badge": badge,
        "profile_label": profile_label,
        "is_frozen": is_frozen(),
        "visible_providers": visible_providers,
        "hidden_providers": hidden_providers,
        "visible_tabs": visible_tabs,
    }
