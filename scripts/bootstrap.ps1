# Prepare a Windows terminal before running the Python installer.
param([switch]$DryRun)
$ErrorActionPreference = 'Stop'

function Find-Application($Name) {
    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) { return $command.Source }
}

function Add-SearchPath($Directory, [switch]$Persist) {
    if (-not $Directory) { return }
    $normalized = $Directory.TrimEnd('\')
    $entries = @($env:Path -split ';' | ForEach-Object { $_.TrimEnd('\') })
    if ($normalized -notin $entries) { $env:Path = "$env:Path;$Directory" }
    if ($Persist) {
        $existing = [Environment]::GetEnvironmentVariable('Path', 'User')
        $entries = @($existing -split ';' | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') })
        if ($normalized -notin $entries) {
            $new = if ($existing) { "$existing;$Directory" } else { $Directory }
            [Environment]::SetEnvironmentVariable('Path', $new, 'User')
        }
    }
}

function Refresh-SearchPath {
    foreach ($scope in @('Machine', 'User')) {
        foreach ($directory in ([Environment]::GetEnvironmentVariable('Path', $scope) -split ';')) {
            Add-SearchPath ([Environment]::ExpandEnvironmentVariables($directory))
        }
    }
}

function Find-Python {
    foreach ($name in @('python.exe', 'python3.exe', 'py.exe')) {
        $program = Find-Application $name
        if (-not $program -or $program -like '*\Microsoft\WindowsApps\python*.exe') { continue }
        $arguments = if ($name -eq 'py.exe') { @('-3') } else { @() }
        $python = & $program @arguments -c 'import sys; sys.exit(1) if sys.version_info < (3, 11) else print(sys.executable)' 2>$null
        if ($LASTEXITCODE -eq 0 -and $python -and (Test-Path -LiteralPath $python -PathType Leaf)) { return $python }
    }
}

function Invoke-Checked($Program, [string[]]$Arguments, $Failure) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw $Failure }
}

function Install-Package($Id) {
    $winget = Find-Application 'winget.exe'
    if (-not $winget) { throw 'WinGet indisponivel. Instale o App Installer oficial e execute novamente.' }
    Invoke-Checked $winget @('install', '--id', $Id, '--exact', '--scope', 'user', '--source', 'winget') "Instalacao de $Id falhou."
    Refresh-SearchPath
}

function Find-NodeRelease {
    $release = (Invoke-RestMethod 'https://nodejs.org/dist/index.json') |
        Where-Object { $_.lts -and 'win-x64-zip' -in $_.files } | Select-Object -First 1
    if (-not $release -or $release.version -notmatch '^v\d+\.\d+\.\d+$') { throw 'Release Node.js LTS x64 indisponivel.' }
    return $release
}

function Install-Node($InstallRoot) {
    # Node's official Windows ZIP supports a user-local installation without elevation.
    $release = Find-NodeRelease
    $name = "node-$($release.version)-win-x64"
    $url = "https://nodejs.org/dist/$($release.version)"
    $target = Join-Path $InstallRoot $name
    if (-not (Test-Path -LiteralPath (Join-Path $target 'node.exe') -PathType Leaf)) {
        New-Item -ItemType Directory -Path $InstallRoot -Force | Out-Null
        $temporary = Join-Path $InstallRoot ([Guid]::NewGuid().ToString())
        New-Item -ItemType Directory -Path $temporary | Out-Null
        try {
            $zip = Join-Path $temporary "$name.zip"
            Invoke-WebRequest -UseBasicParsing -Uri "$url/$name.zip" -OutFile $zip
            $checksums = (Invoke-WebRequest -UseBasicParsing -Uri "$url/SHASUMS256.txt").Content
            $expected = [regex]::Match($checksums, "(?m)^([a-fA-F0-9]{64})\s+" + [regex]::Escape("$name.zip") + '\s*$').Groups[1].Value
            if (-not $expected -or (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ne $expected) { throw 'Integridade do Node.js invalida.' }
            Expand-Archive -LiteralPath $zip -DestinationPath $temporary
            [IO.Directory]::Move((Join-Path $temporary $name), $target)
        } finally { Remove-Item -LiteralPath $temporary -Recurse -Force }
    }
    Add-SearchPath $target -Persist
}

function Confirm-Action($Prompt) {
    try { return ((Read-Host "$Prompt [s/N]") -eq 's') } catch { return $false }
}

function Confirm-Login($Program, $Label, [string[]]$Status, [string[]]$Login) {
    & $Program @Status *> $null
    if ($LASTEXITCODE -eq 0) { return }
    if (Confirm-Action "$Label`: deseja entrar agora? Sem conta, pode pular.") {
        & $Program @Login
        & $Program @Status *> $null
        if ($LASTEXITCODE -eq 0) { return }
        Write-Host "Aviso: Login de $Label nao foi confirmado. A instalacao continuara."
    }
    Write-Host "$Label`: autenticacao pendente. Para entrar depois, execute $Label $Login."
}

function Invoke-Bootstrap([switch]$Preview) {
    if ($env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitOperatingSystem -or $env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw 'Este assistente suporta Windows x64.' }
    $root = Split-Path -Parent $PSScriptRoot
    $bin = Join-Path $env:USERPROFILE '.local\bin'
    $nodeRoot = Join-Path $env:LOCALAPPDATA 'Programs\Cheapskate\Node'
    Refresh-SearchPath
    Add-SearchPath $bin
    Add-SearchPath (Join-Path $env:APPDATA 'npm')
    $python = Find-Python
    if ($python) {
        $pythonScripts = & $python -c "import sysconfig; print(sysconfig.get_path('scripts', scheme='nt_user'))"
        if ($LASTEXITCODE -eq 0) { Add-SearchPath $pythonScripts }
    }
    $node = Find-Application 'node.exe'
    $npm = Find-Application 'npm.cmd'
    $pipx = Find-Application 'pipx.exe'
    $codex = Find-Application 'codex.exe'
    if (-not $codex) { $codex = Find-Application 'codex.cmd' }
    $claude = Find-Application 'claude.exe'
    if (-not $claude) { $claude = Find-Application 'claude.cmd' }
    Write-Host 'Plano de preparacao do Cheapskate:'
    if ($python) { Write-Host '  Python 3.11+: presente' } else { Write-Host '  Instalar Python 3.12 via WinGet (por usuario)' }
    if ($node -and $npm) { Write-Host '  Node.js e npm: presentes' } else { Write-Host '  Instalar Node.js LTS x64 via ZIP oficial e checksum' }
    if ($pipx) { Write-Host '  pipx: presente' } else { Write-Host '  Instalar pipx via Python pip --user' }
    if ($codex) { Write-Host '  Codex CLI: presente' } else { Write-Host '  Instalar @openai/codex via npm' }
    if ($claude) { Write-Host '  Claude Code: presente' } else { Write-Host '  Instalar Anthropic.ClaudeCode via WinGet (por usuario)' }
    Write-Host '  Configurar PATH do usuario, oferecer login opcional e executar o instalador Cheapskate.'
    Write-Host 'Pacotes, PATH e logins persistem apos rollback/uninstall do Cheapskate.'
    if ($Preview) { return }
    if (-not (Confirm-Action 'Aplicar a preparacao?')) { Write-Host 'Preparacao cancelada.'; return }

    if (-not $python) {
        Install-Package 'Python.Python.3.12'
        $python = Find-Python
        if (-not $python) { throw 'Python 3.11+ nao encontrado apos a instalacao. Abra um novo terminal e execute novamente.' }
    }
    if (-not ($node -and $npm)) { Install-Node $nodeRoot }
    $node = Find-Application 'node.exe'
    $npm = Find-Application 'npm.cmd'
    if (-not ($node -and $npm)) { throw 'Node.js/npm nao encontrados apos a instalacao.' }
    $pythonScripts = & $python -c "import sysconfig; print(sysconfig.get_path('scripts', scheme='nt_user'))"
    if ($LASTEXITCODE -ne 0 -or -not $pythonScripts) { throw 'Nao foi possivel localizar os scripts Python do usuario.' }
    Add-SearchPath $pythonScripts -Persist
    if (-not (Find-Application 'pipx.exe')) {
        Invoke-Checked $python @('-m', 'pip', 'install', '--user', 'pipx') 'Instalacao do pipx falhou.'
        if (-not (Find-Application 'pipx.exe')) { throw 'pipx nao encontrado apos a instalacao.' }
    }
    $npmPrefix = & $npm prefix -g
    if ($LASTEXITCODE -ne 0 -or -not $npmPrefix) { throw 'Nao foi possivel localizar o prefixo global do npm.' }
    Add-SearchPath $npmPrefix -Persist
    if (-not $codex) { $codex = Find-Application 'codex.exe' }
    if (-not $codex) { $codex = Find-Application 'codex.cmd' }
    if (-not $codex) {
        Invoke-Checked $npm @('install', '-g', '@openai/codex') 'Instalacao do Codex CLI falhou.'
        $codex = Find-Application 'codex.exe'
        if (-not $codex) { $codex = Find-Application 'codex.cmd' }
        if (-not $codex) { throw 'Codex CLI nao encontrado apos a instalacao.' }
    }
    if (-not $claude) {
        Install-Package 'Anthropic.ClaudeCode'
        $claude = Find-Application 'claude.exe'
        if (-not $claude) { $claude = Find-Application 'claude.cmd' }
        if (-not $claude) { throw 'Claude Code nao encontrado apos a instalacao.' }
    }
    Add-SearchPath $bin -Persist
    Confirm-Login $codex 'codex' @('login', 'status') @('login')
    Confirm-Login $claude 'claude' @('auth', 'status') @('auth', 'login')
    $script = Join-Path $root 'scripts\cheapskate.py'
    Invoke-Checked $python @($script, 'install', '--dry-run') 'Previa do instalador Cheapskate falhou.'
    Invoke-Checked $python @($script, 'install') 'Instalacao do Cheapskate falhou.'
    Invoke-Checked $python @($script, 'check') 'Verificacao do Cheapskate falhou.'
    Write-Host 'Preparacao concluida. Abra um novo terminal para carregar o PATH.'
}

if ($MyInvocation.InvocationName -ne '.') {
    $previousPath = $env:Path
    try {
        if ($args.Count -eq 1 -and $args[0] -eq '--dry-run') { $DryRun = $true }
        elseif ($args.Count -gt 0) { throw 'Uso: .\scripts\bootstrap.ps1 [-DryRun]' }
        Invoke-Bootstrap -Preview:$DryRun
    } catch {
        [Console]::Error.WriteLine("Cheapskate: $_")
        [Console]::Error.WriteLine('Corrija a etapa e execute novamente: .\scripts\bootstrap.ps1')
        exit 1
    } finally { $env:Path = $previousPath }
}
