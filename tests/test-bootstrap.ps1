# Offline bootstrap coordination checks. Run with powershell -NoProfile -File tests/test-bootstrap.ps1.
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../scripts/bootstrap.ps1')

function Assert($Condition, $Message) { if (-not $Condition) { throw $Message } }
function Invoke-RestMethod {
    Write-Output -NoEnumerate @(
        @{ version = 'v99.0.0'; lts = $false; files = @('win-x64-zip') },
        @{ version = 'v26.1.0'; lts = 'LTS'; files = @('win-x64-zip') },
        @{ version = 'v24.0.0'; lts = 'Older'; files = @('win-x64-zip') }
    )
}
Assert ((Find-NodeRelease).version -eq 'v26.1.0') 'Node LTS release selection did not enumerate the API array.'
if ([Environment]::OSVersion.Platform -eq 'Win32NT') {
    $engine = (Get-Process -Id $PID).Path
    foreach ($flag in @('-DryRun', '--dry-run')) {
        $preview = & $engine -NoProfile -NonInteractive -File (Join-Path $PSScriptRoot '../scripts/bootstrap.ps1') $flag 2>&1
        Assert ($LASTEXITCODE -eq 0 -and "$preview" -match 'Plano de preparacao' -and "$preview" -notmatch 'Preparacao cancelada') "Entry point did not preview for $flag."
    }
}

function Reset-Fixture {
    $script:actions = [System.Collections.Generic.List[string]]::new()
    $script:tools = @{ 'node.exe' = $false; 'npm.cmd' = $false; 'pipx.exe' = $false; 'codex.exe' = $false; 'claude.exe' = $false }
    $script:hasPython = $false
    $script:confirmations = [System.Collections.Generic.Queue[bool]]::new()
    $script:failPython = $false
    $global:LASTEXITCODE = 0
}
function Refresh-SearchPath { }
function Add-SearchPath($Directory, [switch]$Persist) { if ($Persist) { $script:actions.Add("path:$Directory") } }
function Find-Python { if ($script:hasPython) { return 'FakePython' } }
function Find-Application($Name) {
    if ($script:tools[$Name]) {
        switch ($Name) {
            'npm.cmd' { return 'FakeNpm' }
            'codex.exe' { return 'FakeCodex' }
            'claude.exe' { return 'FakeClaude' }
            default { return $Name }
        }
    }
}
function Install-Package($Id) {
    $script:actions.Add("package:$Id")
    if ($Id -eq 'Python.Python.3.12') {
        if ($script:failPython) { throw 'simulated install failure' }
        $script:hasPython = $true
    } elseif ($Id -eq 'Anthropic.ClaudeCode') { $script:tools['claude.exe'] = $true }
}
function Install-Node($InstallRoot) { $script:actions.Add('node'); $script:tools['node.exe'] = $true; $script:tools['npm.cmd'] = $true }
function Confirm-Action($Prompt) {
    if ($script:confirmations.Count) { return $script:confirmations.Dequeue() }
    return $false
}
function FakePython {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq '-c') { return 'C:\Users\User Space\Scripts' }
    if ($args[0] -eq '-m') { $script:actions.Add('pipx'); $script:tools['pipx.exe'] = $true; return }
    $script:actions.Add("python:$($args[1..($args.Count-1)] -join ' ')")
}
function FakeNpm {
    $global:LASTEXITCODE = 0
    if ($args[0] -eq 'prefix') { return 'C:\Users\User Space\npm' }
    $script:actions.Add('codex'); $script:tools['codex.exe'] = $true
}
function FakeCodex { $script:actions.Add("codex:$($args -join ' ')"); $global:LASTEXITCODE = 1 }
function FakeClaude { $script:actions.Add("claude:$($args -join ' ')"); $global:LASTEXITCODE = 1 }

Reset-Fixture
Invoke-Bootstrap -Preview
Assert ($script:actions.Count -eq 0) 'Dry run performed a mutation or authentication check.'
Invoke-Bootstrap
Assert ($script:actions.Count -eq 0) 'Refused preparation performed a mutation.'

$script:confirmations.Enqueue($true)
$script:failPython = $true
try { Invoke-Bootstrap; throw 'Expected preparation to fail.' } catch {
    Assert ($_.Exception.Message -eq 'simulated install failure') 'Unexpected failure result.'
}
Assert ($script:actions.Count -eq 1) 'Preparation continued after prerequisite failed.'

Reset-Fixture
$script:confirmations.Enqueue($true)
$script:confirmations.Enqueue($true)
$script:confirmations.Enqueue($false)
Invoke-Bootstrap
foreach ($action in @('package:Python.Python.3.12','node','pipx','codex','package:Anthropic.ClaudeCode','codex:login','python:install --dry-run','python:install','python:check')) {
    Assert ($script:actions.Contains($action)) "Missing action: $action"
}
Assert (-not $script:actions.Contains('claude:auth login')) 'Declined login was invoked.'
$script:actions.Clear()
$script:confirmations.Enqueue($true)
Invoke-Bootstrap
Assert (-not ($script:actions | Where-Object { $_ -in @('package:Python.Python.3.12','node','pipx','codex','package:Anthropic.ClaudeCode') })) 'Existing prerequisites were reinstalled.'
Write-Host 'Windows bootstrap coordination passed offline.'
