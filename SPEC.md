# Especificação Técnica do Projeto: Setup Hub (Centralizador de Periféricos & Automação)

## 1. Visão Geral e Objetivo
Desenvolver uma aplicação desktop nativa para **Windows** com interface gráfica moderna (Dark Mode) que centralize o controle de iluminação, hardware e cenas do setup em um único software leve, eliminando a necessidade de emuladores Android ou múltiplos programas proprietários em segundo plano.

### Repositórios de Referência (Inspeção Obrigatória)
Antes de iniciar a arquitetura, clone/inspecione localmente os seguintes repositórios para absorver padrões visuais e lógicas já validadas:
1. **Referência de UI e Estrutura de Periféricos:** `https://github.com/arthur-ba1/periph`
   - *Objetivo:* Reaproveitar a identidade visual, layout de cards/controles, estrutura de pastas e abordagem de comunicação com teclado/mouse.
2. **Módulo Nativo DualSense (Bluetooth/USB):** `https://github.com/Igor182/DualSenseBT-Triggers`
   - *Objetivo:* Absorver a lógica de detecção do Sony DualSense e ativação dos gatilhos adaptáveis (Adaptive Triggers) para integrá-la como um módulo nativo dentro deste hub.

---

## 2. Arquitetura do Sistema (Modular & Universal)
O sistema deve ser desacoplado em **Backend (Core + Providers)** e **Frontend (UI)** para garantir que a falha ou desconexão de um dispositivo nunca trave a aplicação.

### 2.1. Camada de Providers (`providers/`)
Cada categoria de hardware deve ser isolada em um provedor independente com interface padronizada (`connect()`, `get_status()`, `set_state()`, `disconnect()`):

1. **Provider Universal de Periféricos RGB (`rgb_universal.py`)**
   - **Abordagem Principal:** Conectar-se ao SDK local do **OpenRGB** (`openrgb-python`) rodando em modo servidor (`--server --gui` minimizado ou headless). Isso garante reconhecimento automático de qualquer teclado, mouse, mousepad ou componente compatível ao trocar de hardware.
   - **Abordagem de Contingência (HID):** Suporte a dispositivos genéricos via `hidapi` para periféricos que não possuam suporte no OpenRGB, mapeados via arquivos de configuração JSON.
   - **Controles:** Ligar/Desligar LEDs, cor estática (HEX/RGB), brilho, velocidade e modos de efeito (Respiração, Onda/Rainbow, Estático).

2. **Provider de Lâmpada Smart (`smart_lamp.py`)**
   - **Protocolo:** Controle direto via rede local (LAN) utilizando a biblioteca **`tinytuya`** (compatível com lâmpadas padrão Tuya / Smart Life / Ekaza / Esys), eliminando o uso de emuladores Android.
   - **Configuração:** Ler credenciais (`DEVICE_ID`, `LOCAL_KEY`, `IP_ADDRESS`, `VERSION`) a partir de um arquivo `.env` ou `config/devices.json` editável pela própria interface.
   - **Controles:**
     - Power (Ligar / Desligar).
     - Modo Branco: Controle de brilho (10–1000) e temperatura de cor (Quente/Amarela até Fria/Branca).
     - Modo Cor (RGB/HSV): Seletor de cor livre e saturação.
     - Modos Dinâmicos / Cenas Nativas: Suporte ao modo **"Slide" (transição suave de cores)** e outros modos de cena do protocolo Tuya (`scene`), além de um loop opcional via software caso o firmware da lâmpada exija transição controlada pelo PC.

3. **Provider DualSense (`dualsense_provider.py`)**
   - **Integração:** Importar e refatorar o código de `Igor182/DualSenseBT-Triggers` para rodar sob demanda ou em thread dedicada não bloqueante.
   - **Controles na UI:**
     - Status de conexão (Conectado via Bluetooth / USB / Desconectado) e nível de bateria (se disponível no pacote HID).
     - Seletor de perfis dos Gatilhos Adaptáveis (ex: *Desligado/Normal*, *Rígido/Resistência*, *Gatilho de Arma/Feedback*, *Personalizado* com sliders de força/posição).
     - Controle da Lightbar (LED do controle) sincronizável com o restante do setup.

---

## 3. Sistema de Cenas e Perfis (`scenes/`)
O software deve possuir um motor de **Cenas (Presets)** salvo em `config/scenes.json`, permitindo aplicar múltiplos estados simultaneamente com 1 clique (ou via atalho global de teclado):

- **Cena 1 — "Trabalho / Foco":** Lâmpada em Branco Frio (brilho 80%), LEDs de teclado/mouse em branco neutro ou cor única discreta, DualSense em standby.
- **Cena 2 — "Conforto / Noturno":** Lâmpada em Amarelo Quente (brilho 40%), LEDs dos periféricos em âmbar/laranja suave ou desligados.
- **Cena 3 — "Modo Slide / RGB":** Lâmpada ativada no modo dinâmico *Slide* (transição contínua de cores), teclado e mouse sincronizados em efeito *Wave/Spectrum*.
- **Cena 4 — "Modo Jogo (DualSense)":** Lâmpada em iluminação ambiente reduzida, periféricos em modo reativo/cor temática, ativação automática do perfil de gatilhos adaptáveis selecionado no DualSense.
- **Botão Master ("Apagar Tudo"):** Desliga a lâmpada smart e apaga os LEDs de todos os periféricos conectados.

---

## 4. Requisitos de Interface (UI) e Experiência no Windows
- **Visual:** Seguir fielmente o estilo visual do repositório `arthur-ba1/periph` (layout limpo, cards por dispositivo, paleta escura, transições suaves).
- **Tecnologia Sugerida:** Replicar a stack usada no `arthur-ba1/periph` (ex: Electron/React, Tauri, PySide6/CustomTkinter ou FastAPI + Webview2/PyWebView) para manter total compatibilidade com o código de referência.
- **System Tray (Bandeja do Sistema):**
  - Ao fechar a janela principal (`X`), o programa deve minimizar para a bandeja do Windows sem encerrar os processos de background.
  - Menu de clique direito no ícone da bandeja contendo acesso rápido às **Cenas** e botão **Sair**.
  - Opção na aba de configurações para *"Iniciar junto com o Windows"*.

---

## 5. Plano de Execução em Fases (Para o Agente)

### Fase 1: Análise e Estruturação Base
1. Clonar temporariamente `https://github.com/arthur-ba1/periph` e `https://github.com/Igor182/DualSenseBT-Triggers` em uma pasta `_refs/` (adicionar ao `.gitignore`).
2. Analisar a stack, componentes de UI e dependências de ambos os projetos.
3. Apresentar um resumo curto da arquitetura escolhida e criar a estrutura de diretórios do novo projeto.

### Fase 2: Implementação e Teste Isolado dos Providers (CLI)
1. Implementar `providers/dualsense_provider.py` adaptando a lógica do `DualSenseBT-Triggers` e validar via script de teste.
2. Implementar `providers/smart_lamp.py` com `tinytuya` (incluindo um utilitário de scan/wizard para ajudar a configurar o `DEVICE_ID`, `IP` e `LOCAL_KEY` da lâmpada, além do modo Branco/Amarelo, RGB e Slide).
3. Implementar `providers/rgb_universal.py` conectando ao OpenRGB SDK com fallback seguro caso o servidor OpenRGB não esteja aberto.

### Fase 3: Motor de Cenas e Backend Local
1. Criar o gerenciador de configurações e cenas (`config/scenes.json` e `config/devices.json`).
2. Implementar a camada de comunicação entre Backend e Frontend (IPC ou API Local/WebSockets) com atualização instantânea de sliders (debounce adequado para não inundar o Wi-Fi da lâmpada ou o barramento USB/BT).

### Fase 4: Interface Gráfica (UI) e Integração Windows
1. Construir a interface replicando o visual do `periph`, adicionando os cards da **Lâmpada Smart**, **DualSense (Triggers)** e **Cenas Rápidas**.
2. Implementar o ícone na bandeja do Windows (*System Tray*) com troca rápida de cenas e opção de inicialização automática com o sistema.
3. Remover a pasta `_refs/` após concluir a migração e gerar um `README.md` com instruções de instalação e configuração das chaves da lâmpada.