# Setup Hub

Aplicação desktop nativa para **Windows** (Dark Mode estilo Geist) que centraliza iluminação inteligente, teclado RGB, periféricos OpenRGB e gatilhos adaptáveis do **Sony DualSense** em um único app leve na bandeja do sistema — sem emuladores Android nem múltiplos softwares proprietários em segundo plano.

---

## Recursos

- **Cenas Rápidas (1 clique):** *Trabalho / Foco*, *Conforto / Noturno*, *Modo Slide / RGB*, *Modo Jogo (DualSense)* e botão Master **Apagar Tudo**, editáveis em `config/scenes.json`.
- **Lâmpadas Smart (Tuya / Smart Life / Ekaza / Esys via LAN):**
  - Suporte nativo a **múltiplas lâmpadas** lidas dinamicamente de `devices.json` (gerado pelo `tinytuya wizard`) e/ou `config/devices.json`.
  - **Descoberta automática de IP na LAN** (UDP scan por `device_id` e `mac`), evitando quebra quando o roteador muda o IP via DHCP.
  - Controle de Power, **Modo Branco** (brilho `10–1000` e temperatura quente ↔ fria), **Modo Cor RGB**, **Cenas Nativas Tuya (`Slide`, `Oceano`, `Pôr do Sol`, `Neon`)** e **Slide por software**.
- **Teclado T-Dagger Bora RGB (`VID 0x258A`, `PID 0x0049`):**
  - Driver HID nativo SinoWealth na interface `MI_01` (`Col05` 6B + `Col06` 1032B, protocolo oficial de 5 pacotes, paleta **RGB padrão** no offset 29).
  - Suporte completo às **9 cores predefinidas**, seletor RGB livre, toggle **Colorido (Arco-íris)**, brilho, velocidade e todos os **19 modos oficiais** (*O caminho da luz* até *Modo de jogo*).
- **Sony DualSense / DualSense Edge (Bluetooth e USB):**
  - Comunicação Win32 HID **não exclusiva** (`FILE_SHARE_READ | FILE_SHARE_WRITE`), sem conflitar com Windows, Steam Input ou jogos.
  - Presets de gatilhos adaptáveis (*Rígido*, *Tiro/Arma*, *Tiro Pesado*, *Metralhadora*, *Corrida*, *Arco*), personalização L2/R2 com visualizador de zonas de resistência, controle da **Lightbar**, leitura de bateria e botão **Desligar Controle** via Bluetooth (`IOCTL_BTH_DISCONNECT_DEVICE`).
- **Periféricos RGB Universal (OpenRGB SDK + Contingência HID):**
  - Conecta automaticamente ao servidor local OpenRGB (`127.0.0.1:6742`) com fallback totalmente seguro se o OpenRGB estiver fechado.
- **Integração Nativa Windows:**
  - Interface desktop via **Edge WebView2 (`pywebview`)** conectada por **FastAPI + WebSockets** com debounce inteligente nos sliders.
  - **System Tray (`pystray`):** fechar a janela (`X`) minimiza para a bandeja; menu de clique direito com Cenas Rápidas, *Apagar Tudo*, *Iniciar com o Windows* (`HKCU\...\Run`) e *Sair*.

---

## Instalação

### Requisitos
- **Windows 10/11 (64 bits)** com **Microsoft Edge WebView2** (já presente no Windows 10/11)
- **Python 3.12+**

### Passo a passo (Windows)
```powershell
# 1. Criar e ativar o ambiente virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Instalar as dependências
pip install -r requirements.txt
```

### Executando no Arch Linux (Perfil Laptop / Enxuto)

O Setup Hub detecta automaticamente o sistema operacional (`Windows` vs. `Arch Linux`), ocultando na barra lateral os módulos exclusivos do PC Windows (`T-Dagger Bora`, `M-Vave Chocolate / loopMIDI` e `OpenRGB` quando inativo). Você também pode alternar manualmente entre **Automático**, **Windows (Completo)** e **Laptop (Arch Linux / Enxuto)** na aba **Configurações**, além de verificar e aplicar atualizações diretamente pela seção **Atualizações**.

```bash
# 1. Pacotes de sistema necessários para janela nativa (GTK3 + WebKit2) e bandeja (AppIndicator)
sudo pacman -S python python-gobject webkit2gtk-4.1 libappindicator

# 2. Executar pelo script (cria o .venv com --system-site-packages e instala requirements.txt)
./scripts/run_arch.sh

# Opcional: forçar reinstalação de dependências ou abrir apenas o servidor web
./scripts/run_arch.sh --install
./scripts/run_arch.sh --web
```

---

## Configuração dos Dispositivos

### 1. Lâmpadas Smart (Tuya / Smart Life / Ekaza)
O Setup Hub lê credenciais locais de forma segura e **nunca versiona chaves no Git** (`devices.json`, `tinytuya.json`, `snapshot.json`, `tuya-raw.json`, `config/devices.json` e `.env` estão protegidos no `.gitignore`).

**Opção A — Recomendada (`tinytuya wizard`, suporta múltiplas lâmpadas):**
```powershell
.venv\Scripts\python.exe -m tinytuya wizard
```
O assistente cria o arquivo `devices.json` na raiz do projeto com todas as lâmpadas da sua conta (incluindo `id`, `key`, `version`, `mac` e `ip`). Quando você parear novas lâmpadas (ex.: uma luminária de mesa), basta rodar o wizard novamente ou adicionar o dispositivo ao `devices.json` e clicar em **Recarregar `devices.json`** na interface.

**Opção B — Pela interface ou CLI do Setup Hub:**
- Abra a aba **Configurações** → clique em **Escanear LAN** → preencha a `Local Key` e salve em `config/devices.json`.
- Ou execute via terminal:
  ```powershell
  .venv\Scripts\python.exe tests\test_smart_lamp.py --wizard
  ```

### 2. Teclado T-Dagger Bora RGB (`258A:0049`)
1. No software oficial da T-Dagger, deixe o perfil do teclado no modo **"Normalmente ligado"** (sem a opção *Colorido* marcada) uma única vez.
2. Feche completamente o software oficial da T-Dagger para liberar a interface HID `MI_01` ao Setup Hub.

### 3. OpenRGB (Opcional — Mouse, Mousepad, Placa-mãe, RAM)
Abra o OpenRGB com o SDK Server ativo:
```powershell
openrgb --server --startminimized
```
Se o OpenRGB não estiver aberto, o Setup Hub continua funcionando normalmente sem travamentos.

---

## Como Executar

```powershell
# Modo Desktop completo (Janela nativa WebView2 + System Tray)
.venv\Scripts\python.exe main.py

# Iniciar minimizado diretamente na bandeja do Windows (modo usado pelo Autostart)
.venv\Scripts\python.exe main.py --tray

# Modo servidor web apenas (abre em http://127.0.0.1:8765 no navegador)
.venv\Scripts\python.exe main.py --web
```

---

## Scripts CLI de Teste e Diagnóstico

```powershell
# Lâmpadas Smart
.venv\Scripts\python.exe tests\test_smart_lamp.py --status
.venv\Scripts\python.exe tests\test_smart_lamp.py --demo

# Teclado T-Dagger Bora RGB (258A:0049 / BGR)
.venv\Scripts\python.exe tests\test_tdagger_bora.py --demo
.venv\Scripts\python.exe tests\test_tdagger_bora.py --color "#3291ff" --brightness 100

# Sony DualSense (Bluetooth / USB)
.venv\Scripts\python.exe tests\test_dualsense.py --status
.venv\Scripts\python.exe tests\test_dualsense.py --preset shooter --lightbar "#3291ff" --hold 5

# Periféricos RGB (OpenRGB)
.venv\Scripts\python.exe tests\test_rgb_universal.py --status

# Testes integrados do Backend, UI e Integração Windows
.venv\Scripts\python.exe tests\test_phase3_backend.py
.venv\Scripts\python.exe tests\test_phase4_desktop.py
```

---

## Estrutura do Projeto

```text
setup-hub/
├── main.py                     # Launcher Desktop (PyWebView + System Tray + FastAPI)
├── api/server.py               # API REST local + WebSocket (/ws) + arquivos estáticos da UI
├── core/
│   ├── config_manager.py       # Gerenciador seguro de config/devices.json e config/scenes.json
│   ├── debouncer.py            # Debouncer coalescente para sliders sem flood
│   └── hub.py                  # Orquestrador central SetupHubManager
├── providers/
│   ├── base.py                 # Interface padronizada BaseProvider
│   ├── smart_lamp.py           # Multi-lâmpada Tuya LAN + auto-descoberta de IP
│   ├── tdagger_bora.py         # Driver HID SinoWealth 258A:0049 (MI_01, 2 estágios, BGR)
│   ├── dualsense_provider.py   # Driver Win32 HID não exclusivo (BT 0x31 + USB 0x02 + Lightbar)
│   └── rgb_universal.py        # OpenRGB SDK + contingência HID
├── scenes/engine.py            # Motor de Cenas e botão Master Apagar Tudo
├── ui/                         # Interface Geist Dark (HTML/CSS/ES Modules)
├── windows/
│   ├── tray.py                 # Ícone e menu System Tray (pystray + Pillow)
│   └── autostart.py            # Inicialização automática via Registro do Windows
├── config/scenes.json          # Presets de cenas padrão
└── tests/                      # Scripts CLI e suítes de validação
```
