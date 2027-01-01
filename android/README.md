# Setup Hub Luzes (Android Nativo)

Aplicativo Android nativo (Kotlin + Jetpack Compose, `minSdk 26`) focado **exclusivamente no controle local das lâmpadas Tuya** via TCP `6668` (protocolos `3.3`, `3.4` e `3.5`) e descoberta opcional via broadcast UDP (`6666`/`6667`) — sem Termux e sem servidor HTTP intermediário.

## 1. Como baixar o APK pelo GitHub Actions

1. Faça push do repositório para o GitHub (ou acesse a aba **Actions** no repositório).
2. Selecione o workflow **Build Android APK (Setup Hub Luzes)** e clique na execução mais recente (ou em **Run workflow** para compilar manualmente).
3. Na seção **Artifacts**, baixe **`setup-hub-luzes-debug-apk`** e extraia o arquivo `app-debug.apk`.
4. Transfira o `app-debug.apk` para o celular e instale (habilite *Instalar apps desconhecidos* se o Android solicitar).

## 2. Primeira abertura: importar `devices.json`

Por segurança, nenhuma `local_key` fica embutida no APK. Na primeira abertura:

1. Conecte o celular à **mesma rede Wi-Fi** das lâmpadas.
2. Copie o seu arquivo `devices.json` (gerado pelo `tinytuya wizard` ou `config/devices.json` do Setup Hub) para o celular.
3. No app, toque no ícone de **engrenagem (Configurações)** no canto superior direito.
4. Toque em **`devices.json`** e selecione o arquivo pelo seletor do Android — as lâmpadas serão importadas e salvas apenas no armazenamento interno privado do app.
5. *(Opcional)* Toque em **`scenes.json`** para importar suas cenas de iluminação (`scenes_config.json` ou `config/scenes.json`); o app importa apenas o bloco `smart_lamp` e ignora periféricos do PC.
6. *(Opcional)* Use **Descobrir IPs na LAN** se o roteador tiver alterado os IPs via DHCP, e **Testar conexão TCP (6668)** para validar cada lâmpada.

## 3. Sincronizar Chaves automaticamente após reset (Tuya Cloud)

Se alguma lâmpada entrar em modo de pareamento e rotacionar a `local_key`, você não precisa mais copiar um novo `devices.json` pelo PC:

1. Em **Configurações → Sincronizar Chaves (Tuya Cloud)**, importe o seu `tinytuya.json` **uma única vez** (ou insira `apiRegion`, `apiKey` e `apiSecret` manualmente). As credenciais ficam salvas apenas no armazenamento interno privado do app.
2. Sempre que precisar no futuro, toque no botão **Sincronizar** (em Configurações ou no ícone de nuvem na barra superior da tela inicial): o app consulta a Tuya Cloud via HTTPS, faz o scan UDP local e atualiza chaves e IPs automaticamente.
