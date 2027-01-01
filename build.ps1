<#
.SYNOPSIS
    Empacota o Setup Hub em dist\SetupHub.exe, cria o atalho no Menu Iniciar
    e atualiza o registro de Autostart do Windows para apontar para o .exe compilado.
#>
param(
    [switch]$EnableAutostart,
    [switch]$SkipCompile
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$PythonExe = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not $SkipCompile) {
    if (-not (Test-Path $PythonExe)) {
        throw "Ambiente virtual .venv nao encontrado em $PythonExe."
    }
    & $PythonExe -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller nao instalado no .venv. Execute: .venv\Scripts\python.exe -m pip install pyinstaller"
    }

    Write-Host "=== [1/4] Garantindo icones oficiais (assets\icon.ico e assets\icon.png) ===" -ForegroundColor Cyan
    & $PythonExe (Join-Path $ProjectRoot "scripts\generate_icon.py")
    if ($LASTEXITCODE -ne 0) { throw "Falha ao gerar icones." }

    $IconPath = Join-Path $ProjectRoot "assets\icon.ico"

    Write-Host "=== [2/4] Compilando dist\SetupHub.exe com PyInstaller ===" -ForegroundColor Cyan
    $PyInstallerArgs = @(
        "--noconfirm",
        "--clean",
        "--onefile",
        "--noconsole",
        "--name", "SetupHub",
        "--icon", $IconPath,
        "--add-data", "ui;ui",
        "--add-data", "assets;assets",
        "--add-data", "config\scenes.json;config",
        "--hidden-import", "uvicorn.logging",
        "--hidden-import", "uvicorn.loops",
        "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols",
        "--hidden-import", "uvicorn.protocols.http",
        "--hidden-import", "uvicorn.protocols.http.auto",
        "--hidden-import", "uvicorn.protocols.websockets",
        "--hidden-import", "uvicorn.protocols.websockets.auto",
        "--hidden-import", "uvicorn.lifespan",
        "--hidden-import", "uvicorn.lifespan.on",
        "--hidden-import", "pystray._win32",
        "--hidden-import", "webview.platforms.edgechromium",
        "--hidden-import", "tinytuya",
        "--hidden-import", "openrgb",
        "--hidden-import", "hid",
        "--hidden-import", "psutil",
        "--hidden-import", "bleak",
        "--hidden-import", "bleak.backends.winrt",
        "--hidden-import", "bleak.backends.winrt.scanner",
        "--hidden-import", "bleak.backends.winrt.client",
        "--hidden-import", "mido",
        "--hidden-import", "mido.backends.rtmidi",
        "--hidden-import", "rtmidi",
        "--hidden-import", "rtmidi._rtmidi",
        "--hidden-import", "winrt.windows.devices.midi",
        "--collect-submodules", "winrt",
        "main.py"
    )

    & $PythonExe -m PyInstaller @PyInstallerArgs
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller falhou com codigo $LASTEXITCODE." }
} else {
    Write-Host "=== [1-2/4] Pulando compilacao (-SkipCompile) ===" -ForegroundColor DarkGray
}

$DistDir = Join-Path $ProjectRoot "dist"
$ExePath = Join-Path $DistDir "SetupHub.exe"
if (-not (Test-Path $ExePath)) {
    throw "Executavel esperado nao encontrado: $ExePath"
}

# Copia arquivos de dados locais ao lado de dist\SetupHub.exe (sem sobrescrever configs existentes em dist\)
foreach ($DataFile in @("devices.json", "tinytuya.json", "scenes_config.json", "game_profiles.json", "dualsense_state.json", "midi_config.json", "window_state.json", ".env")) {
    $Src = Join-Path $ProjectRoot $DataFile
    $Dst = Join-Path $DistDir $DataFile
    if ((Test-Path $Src) -and (-not (Test-Path $Dst))) {
        Copy-Item $Src $Dst
        Write-Host "  -> Copiado $DataFile para dist\" -ForegroundColor DarkGray
    }
}

Write-Host "=== [3/4] Criando atalhos no Menu Iniciar e Area de Trabalho ===" -ForegroundColor Cyan
$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
$ShortcutPath = Join-Path $StartMenuDir "Setup Hub.lnk"
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = $ExePath
$Shortcut.WorkingDirectory = $DistDir
$Shortcut.IconLocation = "$ExePath,0"
$Shortcut.Description = "Setup Hub - Centralizador de Perifericos e Automacao"
$Shortcut.Save()
Write-Host "  -> Atalho Menu Iniciar: $ShortcutPath" -ForegroundColor Green

$DesktopDir = [Environment]::GetFolderPath("Desktop")
$DesktopShortcutPath = Join-Path $DesktopDir "Setup Hub.lnk"
$DesktopShortcut = $WshShell.CreateShortcut($DesktopShortcutPath)
$DesktopShortcut.TargetPath = $ExePath
$DesktopShortcut.WorkingDirectory = $DistDir
$DesktopShortcut.IconLocation = "$ExePath,0"
$DesktopShortcut.Description = "Setup Hub - Centralizador de Perifericos e Automacao"
$DesktopShortcut.Save()
Write-Host "  -> Atalho Area de Trabalho: $DesktopShortcutPath" -ForegroundColor Green

Write-Host "=== [4/4] Atualizando inicializacao automatica (Autostart) ===" -ForegroundColor Cyan
$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$CurrentAuto = Get-ItemProperty -Path $RunKey -Name "SetupHub" -ErrorAction SilentlyContinue
if ($EnableAutostart -or $null -ne $CurrentAuto) {
    $AutoCmd = "`"$ExePath`" --tray"
    Set-ItemProperty -Path $RunKey -Name "SetupHub" -Value $AutoCmd
    Write-Host "  -> Registro HKCU\...\Run\SetupHub atualizado para: $AutoCmd" -ForegroundColor Green
} else {
    Write-Host "  -> Autostart desativado (ative na aba Configuracoes do app ou rode .\build.ps1 -EnableAutostart)." -ForegroundColor Yellow
}

Write-Host "`n[OK] Build concluido com sucesso! Executavel pronto em: $ExePath" -ForegroundColor Green