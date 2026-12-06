#!/data/data/com.termux/files/usr/bin/bash
set -e

APP_DIR="$(cd "$(dirname "$0")" && pwd)"
SHORTCUT_DIR="$HOME/.shortcuts"
SHORTCUT_FILE="$SHORTCUT_DIR/Setup_Hub_Luzes.sh"

echo "=========================================="
echo "  Setup Hub Mobile (Luzes Tuya LAN)"
echo "=========================================="

echo "[1/3] Instalando Python no Termux..."
pkg update -y
pkg install -y python

echo "[2/3] Instalando tinytuya..."
python -m pip install --upgrade pip
python -m pip install --upgrade tinytuya

echo "[3/3] Criando atalho em $SHORTCUT_FILE ..."
mkdir -p "$SHORTCUT_DIR"

cat > "$SHORTCUT_FILE" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
APP_DIR="$APP_DIR"
PORT=8766
LOG_FILE="\$APP_DIR/mobile.log"

# Encerra instância anterior caso já esteja rodando
pkill -f "server_mobile.py" 2>/dev/null || true
sleep 0.3

# Mantém CPU ativa em segundo plano se o Termux permitir
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock || true

cd "\$APP_DIR"
nohup python "\$APP_DIR/server_mobile.py" --host 127.0.0.1 --port "\$PORT" > "\$LOG_FILE" 2>&1 &
sleep 1

URL="http://127.0.0.1:\$PORT"
echo "Setup Hub Luzes iniciado em \$URL"

if command -v termux-open-url >/dev/null 2>&1; then
  termux-open-url "\$URL"
elif command -v am >/dev/null 2>&1; then
  am start -a android.intent.action.VIEW -d "\$URL" >/dev/null 2>&1 || true
fi
EOF

chmod +x "$SHORTCUT_FILE"
chmod +x "$APP_DIR/server_mobile.py"

echo ""
echo "[OK] Instalação concluída!"
echo " -> Para iniciar agora:  bash \"$SHORTCUT_FILE\""
echo " -> Depois abra no Chrome: http://127.0.0.1:8766"
echo " -> No menu do Chrome, toque em 'Adicionar à tela inicial' para instalar como app (PWA)."
