"""Persistência de posição, tamanho, centralização e estado maximizado da janela (`window_state.json`).

Usa a API Win32 (`EnumDisplayMonitors`, `GetMonitorInfoW`, `GetWindowPlacement`) para:
- Centralizar no monitor principal na primeira abertura (quando `window_state.json` não existe).
- Proteger contra coordenadas fora da área visível caso um monitor secundário seja desconectado.
- Preservar `rcNormalPosition` mesmo quando a janela é fechada maximizada ou minimizada.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from typing import Any

if sys.platform == "win32":
    from ctypes import wintypes

from core.paths import get_app_dir

DEFAULT_WINDOW_WIDTH = 1160
DEFAULT_WINDOW_HEIGHT = 760
MIN_WINDOW_WIDTH = 920
MIN_WINDOW_HEIGHT = 620

DEFAULT_WINDOW_STATE_FILE = get_app_dir() / "window_state.json"


@dataclass
class WindowGeometry:
    x: int
    y: int
    width: int
    height: int
    maximized: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": int(self.x),
            "y": int(self.y),
            "width": int(self.width),
            "height": int(self.height),
            "maximized": bool(self.maximized),
        }


if sys.platform == "win32":
    MONITORINFOF_PRIMARY = 0x00000001
    SW_SHOWNORMAL = 1
    SW_SHOWMINIMIZED = 2
    SW_SHOWMAXIMIZED = 3
    WPF_RESTORETOMAXIMIZED = 0x0002

    class _RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    class _POINT(ctypes.Structure):
        _fields_ = [
            ("x", wintypes.LONG),
            ("y", wintypes.LONG),
        ]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", _RECT),
            ("rcWork", _RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    class _WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.UINT),
            ("flags", wintypes.UINT),
            ("showCmd", wintypes.UINT),
            ("ptMinPosition", _POINT),
            ("ptMaxPosition", _POINT),
            ("rcNormalPosition", _RECT),
        ]


def get_monitor_work_areas() -> list[tuple[int, int, int, int]]:
    """Retorna lista de áreas úteis `(left, top, right, bottom)` com o monitor principal primeiro."""
    if sys.platform != "win32":
        return [(0, 0, 1920, 1080)]

    primary: list[tuple[int, int, int, int]] = []
    others: list[tuple[int, int, int, int]] = []

    try:
        user32 = ctypes.windll.user32
        MonitorEnumProc = ctypes.WINFUNCTYPE(
            wintypes.BOOL,
            wintypes.HMONITOR,
            wintypes.HDC,
            ctypes.POINTER(_RECT),
            wintypes.LPARAM,
        )

        def _cb(hmon, _hdc, _lprect, _lparam):
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                wa = (
                    int(info.rcWork.left),
                    int(info.rcWork.top),
                    int(info.rcWork.right),
                    int(info.rcWork.bottom),
                )
                if info.dwFlags & MONITORINFOF_PRIMARY:
                    primary.append(wa)
                else:
                    others.append(wa)
            return True

        user32.EnumDisplayMonitors(0, 0, MonitorEnumProc(_cb), 0)
    except Exception:
        pass

    areas = primary + others
    if areas:
        return areas

    try:
        user32 = ctypes.windll.user32
        sw = int(user32.GetSystemMetrics(0)) or 1920
        sh = int(user32.GetSystemMetrics(1)) or 1080
        return [(0, 0, sw, sh)]
    except Exception:
        return [(0, 0, 1920, 1080)]


def compute_centered_geometry(
    width: int = DEFAULT_WINDOW_WIDTH,
    height: int = DEFAULT_WINDOW_HEIGHT,
    *,
    work_area: tuple[int, int, int, int] | None = None,
    maximized: bool = False,
) -> WindowGeometry:
    """Centraliza `(width, height)` dentro da área útil do monitor principal."""
    left, top, right, bottom = work_area or get_monitor_work_areas()[0]
    avail_w = max(320, right - left)
    avail_h = max(240, bottom - top)

    w = min(max(MIN_WINDOW_WIDTH, int(width)), avail_w)
    h = min(max(MIN_WINDOW_HEIGHT, int(height)), avail_h)
    x = left + max(0, (avail_w - w) // 2)
    y = top + max(0, (avail_h - h) // 2)
    return WindowGeometry(x=x, y=y, width=w, height=h, maximized=bool(maximized))


def is_geometry_visible(
    geom: WindowGeometry,
    monitors: list[tuple[int, int, int, int]] | None = None,
) -> bool:
    """Verifica se a barra de título / área útil da janela intersecta algum monitor ativo."""
    areas = monitors if monitors is not None else get_monitor_work_areas()
    win_l = geom.x
    win_t = geom.y
    win_r = geom.x + geom.width
    win_b = geom.y + min(geom.height, 120)

    for mon_l, mon_t, mon_r, mon_b in areas:
        inter_w = min(win_r, mon_r) - max(win_l, mon_l)
        inter_h = min(win_b, mon_b) - max(win_t, mon_t)
        if inter_w >= 160 and inter_h >= 40:
            return True
    return False


def load_window_state(
    state_file: Path | str | None = None,
    *,
    default_width: int = DEFAULT_WINDOW_WIDTH,
    default_height: int = DEFAULT_WINDOW_HEIGHT,
    monitors: list[tuple[int, int, int, int]] | None = None,
) -> WindowGeometry:
    """Carrega `window_state.json`, centralizando no monitor principal se ausente ou fora da tela."""
    path = Path(state_file) if state_file is not None else DEFAULT_WINDOW_STATE_FILE
    areas = monitors if monitors is not None else get_monitor_work_areas()
    primary_area = areas[0] if areas else (0, 0, 1920, 1080)

    if not path.exists():
        return compute_centered_geometry(default_width, default_height, work_area=primary_area, maximized=False)

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return compute_centered_geometry(default_width, default_height, work_area=primary_area, maximized=False)

        width = max(MIN_WINDOW_WIDTH, int(raw.get("width", default_width)))
        height = max(MIN_WINDOW_HEIGHT, int(raw.get("height", default_height)))
        maximized = bool(raw.get("maximized", False))

        if "x" not in raw or "y" not in raw or raw["x"] is None or raw["y"] is None:
            return compute_centered_geometry(width, height, work_area=primary_area, maximized=maximized)

        geom = WindowGeometry(
            x=int(raw["x"]),
            y=int(raw["y"]),
            width=width,
            height=height,
            maximized=maximized,
        )
        if not is_geometry_visible(geom, monitors=areas):
            return compute_centered_geometry(width, height, work_area=primary_area, maximized=maximized)
        return geom
    except Exception:
        return compute_centered_geometry(default_width, default_height, work_area=primary_area, maximized=False)


def save_window_state(
    geom: WindowGeometry,
    state_file: Path | str | None = None,
) -> bool:
    """Salva `window_state.json` de forma segura."""
    path = Path(state_file) if state_file is not None else DEFAULT_WINDOW_STATE_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(geom.to_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return True
    except Exception:
        return False


def get_win32_window_geometry(title: str) -> WindowGeometry | None:
    """Lê a geometria normal e o estado maximizado real da janela Win32 via `GetWindowPlacement`."""
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return None
        wp = _WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(_WINDOWPLACEMENT)
        if not user32.GetWindowPlacement(hwnd, ctypes.byref(wp)):
            return None

        rc = wp.rcNormalPosition
        width = max(MIN_WINDOW_WIDTH, int(rc.right - rc.left))
        height = max(MIN_WINDOW_HEIGHT, int(rc.bottom - rc.top))
        is_max = (
            wp.showCmd == SW_SHOWMAXIMIZED
            or (wp.showCmd == SW_SHOWMINIMIZED and bool(wp.flags & WPF_RESTORETOMAXIMIZED))
        )
        return WindowGeometry(
            x=int(rc.left),
            y=int(rc.top),
            width=width,
            height=height,
            maximized=is_max,
        )
    except Exception:
        return None


def maximize_win32_window(title: str) -> bool:
    """Maximiza explicitamente a janela Win32 pelo título (garantia extra para PyWebView/Edge)."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        user32.ShowWindow(hwnd, SW_SHOWMAXIMIZED)
        return True
    except Exception:
        return False
