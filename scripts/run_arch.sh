#!/usr/bin/env bash
set -euo pipefail

# Launcher do Setup Hub para Arch Linux (usa --system-site-packages para GTK3/WebKit2/AppIndicator3)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
VENV_DIR="$PROJECT_DIR/.venv"

FORCE_INSTALL=0
APP_ARGS=()
for arg in "$@"; do
  if [[ "$arg" == "--install" ]]; then
    FORCE_INSTALL=1
  else
    APP_ARGS+=("$arg")
  fi
done

if ! command -v python3 >/dev/null 2>&1; then
  echo "[erro] python3 não encontrado. Instale com: sudo pacman -S python" >&2
  exit 1
fi

if ! python3 -c "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('WebKit2', '4.1')" >/dev/null 2>&1; then
  echo "[aviso] Bindings GTK3/WebKit2 não encontrados no Python do sistema."
  echo "        Para abrir a janela desktop nativa no Arch Linux, instale:"
  echo "        sudo pacman -S python-gobject webkit2gtk-4.1 libappindicator"
  echo "        (Você também pode executar em modo web com: ./scripts/run_arch.sh --web)"
fi

if [[ ! -d "$VENV_DIR" ]]; then
  echo "=== Criando ambiente virtual (.venv com --system-site-packages) ==="
  python3 -m venv --system-site-packages "$VENV_DIR"
  FORCE_INSTALL=1
fi

if [[ "$FORCE_INSTALL" -eq 1 ]]; then
  echo "=== Instalando dependências de requirements.txt (perfil Linux) ==="
  "$VENV_DIR/bin/pip" install -r "$PROJECT_DIR/requirements.txt"
fi

cd "$PROJECT_DIR"
exec "$VENV_DIR/bin/python" "$PROJECT_DIR/main.py" "${APP_ARGS[@]}"
