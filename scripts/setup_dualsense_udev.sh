#!/usr/bin/env bash
set -euo pipefail

# Instala regra udev para dar acesso de leitura/escrita (uaccess) aos controles Sony DualSense
# (USB e Bluetooth) em /dev/hidraw* no Arch Linux, permitindo gatilhos adaptáveis e LEDs sem root.

RULE_FILE="/etc/udev/rules.d/70-dualsense.rules"

echo "Instalando regra udev em $RULE_FILE (pode pedir senha sudo)..."
sudo tee "$RULE_FILE" >/dev/null <<'EOF'
# Sony DualSense & DualSense Edge (USB)
KERNEL=="hidraw*", ATTRS{idVendor}=="054c", ATTRS{idProduct}=="0ce6", MODE="0660", TAG+="uaccess"
KERNEL=="hidraw*", ATTRS{idVendor}=="054c", ATTRS{idProduct}=="0df2", MODE="0660", TAG+="uaccess"

# Sony DualSense & DualSense Edge (Bluetooth)
KERNEL=="hidraw*", KERNELS=="0005:054C:0CE6.*", MODE="0660", TAG+="uaccess"
KERNEL=="hidraw*", KERNELS=="0005:054C:0DF2.*", MODE="0660", TAG+="uaccess"
EOF

sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=hidraw

echo "[OK] Regra udev aplicada! Verifique as permissões:"
ls -la /dev/hidraw* 2>/dev/null || true
