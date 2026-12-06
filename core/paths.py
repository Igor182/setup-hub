"""Resolução de caminhos compatível tanto com execução via Python quanto empacotada via PyInstaller."""

from __future__ import annotations

from pathlib import Path
import sys


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_app_dir() -> Path:
    """Diretório persistente do usuário (raiz do projeto em dev, ou pasta do SetupHub.exe compilado)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_resource_dir() -> Path:
    """Diretório de assets empacotados somente-leitura (`sys._MEIPASS` no PyInstaller ou raiz em dev)."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent
