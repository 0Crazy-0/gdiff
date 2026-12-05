# ==============================================================================
#  gdiff installer (Windows PowerShell)
#
#  Usage (from any PowerShell on Windows 10/11):
#    irm https://raw.githubusercontent.com/0Crazy-0/gdiff/main/windows-setup.ps1 | iex
#
#  Installs gdiff-cli from PyPI as an isolated tool, using the first of these
#  that is available:
#    1. uv
#    2. pipx
#    3. uv, installed on the fly with Astral's official installer
#
#  Re-running this script updates gdiff. Your rule file
#  (%APPDATA%\gdiff\rule.txt) is never touched.
#
#  Linux and macOS: use install.sh instead.
# ==============================================================================

$Package = 'gdiff-cli'
$UvInstallerUrl = 'https://astral.sh/uv/install.ps1'
$UnixInstallerUrl = 'https://raw.githubusercontent.com/0Crazy-0/gdiff/main/install.sh'

function Abort {
    param(
        [string]$Message,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Details = @()
    )
    # Thrown, not `exit`: under `irm | iex` an exit would close the user's terminal
    throw ((@($Message) + $Details) -join "`n")
}

function Show-Line {
    param([string]$Message = '')
    Write-Host $Message
}

function Show-Step {
    param([string]$Message)
    Write-Host "==> $Message"
}

function Show-Warning {
    param([string]$Message)
    Write-Host "Warning: $Message" -ForegroundColor Yellow
}

function Show-Error {
    param([string]$Message)
    Write-Host "Error: $Message" -ForegroundColor Red
}

function Test-Command {
    param([string]$Name)
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Test-Windows {
    # $IsWindows only exists in PowerShell 6+, and Windows PowerShell 5.1 only runs on Windows
    return ($PSVersionTable.PSVersion.Major -lt 6) -or $IsWindows
}

# PATH as a NEW terminal will see it (this process may have been extended)
function Get-PersistedPath {
    $user = [Environment]::GetEnvironmentVariable('Path', 'User')
    $machine = [Environment]::GetEnvironmentVariable('Path', 'Machine')
    return "$user;$machine"
}

function Test-OnPath {
    param([string]$Dir, [string]$PathValue)
    $target = $Dir.TrimEnd('\')
    foreach ($entry in ($PathValue -split ';')) {
        if ($entry.TrimEnd('\') -eq $target) {
            return $true
        }
    }
    return $false
}

function Get-DefaultBinDir {
    if ($env:XDG_BIN_HOME) {
        return $env:XDG_BIN_HOME
    }
    return Join-Path $env:USERPROFILE '.local\bin'
}

function Install-Uv {
    $tmpDir = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
    New-Item -ItemType Directory -Path $tmpDir -Force | Out-Null
    try {
        $installer = Join-Path $tmpDir 'uv-install.ps1'

        Show-Step "Installing uv with its official installer ($UvInstallerUrl)"
        try {
            Invoke-WebRequest -Uri $UvInstallerUrl -OutFile $installer -UseBasicParsing
        } catch {
            Abort 'could not download the uv installer.' $_.Exception.Message
        }

        $psHost = (Get-Process -Id $PID).Path
        & $psHost -NoProfile -ExecutionPolicy Bypass -File $installer
        if ($LASTEXITCODE -ne 0) {
            Abort 'the uv installer failed.'
        }
    } finally {
        Remove-Item -Recurse -Force $tmpDir -ErrorAction SilentlyContinue
    }

    # The uv installer updates your user PATH, but that does not reach this process
    $env:Path = "$(Get-DefaultBinDir);$env:Path;$(Get-PersistedPath)"
    if (-not (Test-Command 'uv')) {
        Abort 'uv was installed but it is not on PATH.' 'Open a new terminal and re-run this script.'
    }
}

function Install-WithUv {
    Show-Step "Installing $Package with uv"
    # --reinstall also makes a re-run pick up the latest release
    & uv tool install --reinstall --no-build $Package
    if ($LASTEXITCODE -ne 0) {
        Abort "uv could not install $Package."
    }

    $binDir = $null
    try {
        $binDir = (& uv tool dir --bin 2>$null | Out-String).Trim()
    } catch {
        $binDir = $null
    }
    if ($LASTEXITCODE -ne 0 -or -not $binDir) {
        $binDir = Get-DefaultBinDir
    }

    $script:BinDir = $binDir
    $script:PathHint = 'uv tool update-shell'
}

function Install-WithPipx {
    Show-Step "Installing $Package with pipx"
    # One single argument, so PowerShell cannot split or reinterpret it
    $pipArgs = '--pip-args=--only-binary=:all:'
    & pipx install --force $pipArgs $Package
    if ($LASTEXITCODE -ne 0) {
        Abort "pipx could not install $Package." `
            'gdiff needs Python 3.10 or newer. If yours is older, install uv and re-run this script.'
    }

    if ($env:PIPX_BIN_DIR) {
        $script:BinDir = $env:PIPX_BIN_DIR
    } else {
        $script:BinDir = Join-Path $env:USERPROFILE '.local\bin'
    }
    $script:PathHint = 'pipx ensurepath'
}

function Confirm-Install {
    if (-not (Test-OnPath $script:BinDir (Get-PersistedPath))) {
        Show-Line
        Show-Warning "$($script:BinDir) is not on your PATH."
        Show-Line 'Open a new terminal. If "gdiff" is still not found, run:'
        Show-Line "  $($script:PathHint)"
    }

    $found = Get-Command gdiff -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    $expected = Join-Path $script:BinDir 'gdiff.exe'
    if ($found -and $found.Source -ne $expected) {
        Show-Line
        Show-Warning "another gdiff at $($found.Source) takes precedence over the one just installed ($expected)."
        if ($found.Source.StartsWith($script:LegacyDir, [StringComparison]::OrdinalIgnoreCase)) {
            Show-Line 'It comes from the old installer. Remove it with:'
            Show-Line "  Remove-Item -Recurse -Force '$($script:LegacyDir)'"
        }
    }

    Show-Line
    Show-Step 'gdiff installed successfully!'
    Show-Line 'Run "gdiff --help" to get started, or "gdiff rule init" to create an editable rule.'
}

function Main {
    # Local to this function: it must not change the user's own session settings
    $ErrorActionPreference = 'Stop'

    if (-not (Test-Windows)) {
        Abort 'this installer is for Windows.' `
            'Run this in your terminal instead:' `
            "  curl -fsSL $UnixInstallerUrl | sh"
    }

    $script:LegacyDir = Join-Path $env:USERPROFILE '.gdiff'

    # Older Windows PowerShell does not enable TLS 1.2 by default
    [Net.ServicePointManager]::SecurityProtocol =
        [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    if (Test-Command 'uv') {
        $installer = 'uv'
    } elseif (Test-Command 'pipx') {
        $installer = 'pipx'
    } else {
        Install-Uv
        $installer = 'uv'
    }

    if ($installer -eq 'uv') {
        Install-WithUv
    } else {
        Install-WithPipx
    }

    Confirm-Install
}

# Everything runs from here, so a truncated download executes nothing
try {
    Main
} catch {
    $lines = $_.Exception.Message -split "`n"
    Show-Error $lines[0]
    $lines | Select-Object -Skip 1 | ForEach-Object { Show-Line $_ }
    throw
}