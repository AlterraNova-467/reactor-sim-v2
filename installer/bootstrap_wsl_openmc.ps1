#Requires -Version 5.1
<#
.SYNOPSIS
  Single-click WSL2, OpenMC, and nuclear-data bootstrapper for Reactor Sim v2.

.DESCRIPTION
  Checks or enables WSL2, creates the isolated reactor_sim_v2 conda environment
  pinned by docs/ENVIRONMENT_LOCK.md, and checksum-verifies official OpenMC
  nuclear data from data/nuclear_data_manifest.json. Child processes run hidden.
  The end user is not required to type terminal commands.

  Install-time network use is limited to:
    1. Enabling WSL2 / installing the WSL Ubuntu distribution when missing
    2. Creating the conda environment from the committed conda-lock URLs
    3. Downloading official OpenMC nuclear data archives listed in the manifest

  Miniforge is installed only from a local installer whose SHA-256 is supplied
  after Astra records the official URL and checksum. This script never invents
  a Miniforge download URL.
#>
[CmdletBinding()]
param(
    [string]$InstallRoot = "",
    [string]$RepoRoot = "",
    [switch]$DryRun,
    [switch]$SkipNuclearData
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Write-BootstrapLog {
    param([string]$Message)
    $stamp = [DateTime]::UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ")
    $line = "$stamp $Message"
    Write-Output $line
    if ($script:LogFile) {
        Add-Content -Path $script:LogFile -Value $line -Encoding UTF8
    }
}

function Fail-Bootstrap {
    param([string]$Message)
    Write-BootstrapLog "ERROR: $Message"
    exit 1
}

function Resolve-ExistingPath {
    param([string[]]$Candidates)
    foreach ($candidate in $Candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate)) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }
    return $null
}

function Convert-ToWslPath {
    param([string]$WindowsPath)
    $full = [System.IO.Path]::GetFullPath($WindowsPath)
    if ($full -match "^([A-Za-z]):\\(.*)$") {
        $drive = $Matches[1].ToLowerInvariant()
        $rest = $Matches[2] -replace "\\", "/"
        return "/mnt/$drive/$rest"
    }
    Fail-Bootstrap "Cannot convert path to WSL: $WindowsPath"
}

function Invoke-HiddenProcess {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [int]$TimeoutSec = 0
    )
    $start = @{
        FilePath               = $FilePath
        ArgumentList           = $ArgumentList
        Wait                   = $true
        PassThru               = $true
        WindowStyle            = "Hidden"
        NoNewWindow            = $false
    }
    $proc = Start-Process @start
    if ($TimeoutSec -gt 0 -and -not $proc.HasExited) {
        Fail-Bootstrap "$FilePath exceeded timeout"
    }
    return $proc.ExitCode
}

function Test-WslAvailable {
    $wsl = Join-Path $env:SystemRoot "System32\wsl.exe"
    if (-not (Test-Path -LiteralPath $wsl)) {
        return $false
    }
    $code = Invoke-HiddenProcess -FilePath $wsl -ArgumentList @("--status")
    return ($code -eq 0)
}

function Enable-Wsl2 {
    $wsl = Join-Path $env:SystemRoot "System32\wsl.exe"
    $dism = Join-Path $env:SystemRoot "System32\dism.exe"
    Write-BootstrapLog "Enabling WSL2 Windows optional features"
    if ($DryRun) {
        Write-BootstrapLog "DRY-RUN: would enable Microsoft-Windows-Subsystem-Linux and VirtualMachinePlatform"
        return
    }
    $null = Invoke-HiddenProcess -FilePath $dism -ArgumentList @(
        "/online", "/enable-feature", "/featurename:Microsoft-Windows-Subsystem-Linux", "/all", "/norestart"
    )
    $null = Invoke-HiddenProcess -FilePath $dism -ArgumentList @(
        "/online", "/enable-feature", "/featurename:VirtualMachinePlatform", "/all", "/norestart"
    )
    $code = Invoke-HiddenProcess -FilePath $wsl -ArgumentList @("--install", "--no-launch")
    if ($code -ne 0 -and $code -ne 3010) {
        Fail-Bootstrap "wsl --install failed with exit code $code"
    }
    if ($code -eq 3010) {
        Write-BootstrapLog "WSL2 enablement requires a reboot (exit 3010). Re-run the bootstrapper after restart."
        exit 3010
    }
}

function Get-WslDistroName {
    $wsl = Join-Path $env:SystemRoot "System32\wsl.exe"
    $output = & $wsl --list --quiet 2>$null
    if (-not $output) {
        return $null
    }
    $names = @()
    foreach ($line in $output) {
        $clean = ($line -replace "\x00", "").Trim()
        if ($clean) {
            $names += $clean
        }
    }
    if ($names.Count -eq 0) {
        return $null
    }
    foreach ($preferred in @("Ubuntu", "Ubuntu-24.04", "Ubuntu-22.04")) {
        if ($names -contains $preferred) {
            return $preferred
        }
    }
    return $names[0]
}

function Invoke-WslBash {
    param(
        [Parameter(Mandatory = $true)][string]$Distro,
        [Parameter(Mandatory = $true)][string]$BashCommand
    )
    $wsl = Join-Path $env:SystemRoot "System32\wsl.exe"
    if ($DryRun) {
        Write-BootstrapLog "DRY-RUN: wsl -d $Distro -e bash -lc <hidden command>"
        return 0
    }
    return Invoke-HiddenProcess -FilePath $wsl -ArgumentList @(
        "-d", $Distro, "-e", "bash", "-lc", $BashCommand
    )
}

# --- resolve roots ---
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $InstallRoot) {
    $InstallRoot = $scriptDir
}
if (-not $RepoRoot) {
    $parent = Split-Path -Parent $scriptDir
    $RepoRoot = $parent
}

$lockPath = Resolve-ExistingPath @(
    (Join-Path $RepoRoot "docs\ENVIRONMENT_LOCK.md"),
    (Join-Path $InstallRoot "docs\ENVIRONMENT_LOCK.md"),
    (Join-Path $InstallRoot "resources\docs\ENVIRONMENT_LOCK.md")
)
$manifestPath = Resolve-ExistingPath @(
    (Join-Path $RepoRoot "data\nuclear_data_manifest.json"),
    (Join-Path $InstallRoot "data\nuclear_data_manifest.json"),
    (Join-Path $InstallRoot "resources\data\nuclear_data_manifest.json")
)
$setupSh = Resolve-ExistingPath @(
    (Join-Path $scriptDir "setup_wsl_env.sh"),
    (Join-Path $InstallRoot "installer\setup_wsl_env.sh"),
    (Join-Path $InstallRoot "resources\installer\setup_wsl_env.sh")
)
$fetchPy = Resolve-ExistingPath @(
    (Join-Path $scriptDir "fetch_nuclear_data.py"),
    (Join-Path $InstallRoot "installer\fetch_nuclear_data.py"),
    (Join-Path $InstallRoot "resources\installer\fetch_nuclear_data.py")
)
$condaLock = Resolve-ExistingPath @(
    (Join-Path $RepoRoot "physics\conda-lock-linux-64.txt"),
    (Join-Path $InstallRoot "physics\conda-lock-linux-64.txt"),
    (Join-Path $InstallRoot "resources\physics\conda-lock-linux-64.txt")
)

$logDir = Join-Path $env:LOCALAPPDATA "ReactorSimV2"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$script:LogFile = Join-Path $logDir "bootstrap_wsl_openmc.log"

Write-BootstrapLog "Reactor Sim v2 WSL/OpenMC bootstrap starting"
Write-BootstrapLog "InstallRoot=$InstallRoot RepoRoot=$RepoRoot DryRun=$DryRun"

if (-not $lockPath) { Fail-Bootstrap "docs/ENVIRONMENT_LOCK.md not found next to the installer payload" }
if (-not $manifestPath) { Fail-Bootstrap "data/nuclear_data_manifest.json not found next to the installer payload" }
if (-not $setupSh) { Fail-Bootstrap "installer/setup_wsl_env.sh not found" }
if (-not $fetchPy) { Fail-Bootstrap "installer/fetch_nuclear_data.py not found" }
if (-not $condaLock) { Fail-Bootstrap "physics/conda-lock-linux-64.txt not found" }

$lockText = Get-Content -LiteralPath $lockPath -Raw -Encoding UTF8
if ($lockText -notmatch "OpenMC \| 0\.16\.0") {
    Fail-Bootstrap "ENVIRONMENT_LOCK.md does not pin OpenMC 0.16.0"
}
if ($lockText -notmatch "CoolProp \| 8\.1\.0") {
    Fail-Bootstrap "ENVIRONMENT_LOCK.md does not pin CoolProp 8.1.0"
}
if ($lockText -notmatch "Python \| 3\.13\.18") {
    Fail-Bootstrap "ENVIRONMENT_LOCK.md does not pin Python 3.13.18"
}
Write-BootstrapLog "Read pins from $lockPath"

if (-not (Test-WslAvailable)) {
    Write-BootstrapLog "WSL2 is missing or not ready"
    Enable-Wsl2
}

$distro = $null
if (-not $DryRun) {
    $distro = Get-WslDistroName
    if (-not $distro) {
        Write-BootstrapLog "No WSL distribution is registered; installing Ubuntu via wsl --install"
        $wsl = Join-Path $env:SystemRoot "System32\wsl.exe"
        $code = Invoke-HiddenProcess -FilePath $wsl -ArgumentList @("--install", "-d", "Ubuntu", "--no-launch")
        if ($code -eq 3010) {
            Write-BootstrapLog "Ubuntu WSL install requires a reboot (exit 3010). Re-run the bootstrapper after restart."
            exit 3010
        }
        if ($code -ne 0) {
            Fail-Bootstrap "wsl --install -d Ubuntu failed with exit code $code"
        }
        $distro = Get-WslDistroName
        if (-not $distro) {
            Fail-Bootstrap "WSL Ubuntu installation finished but no distribution is registered"
        }
    }
    Write-BootstrapLog "Using WSL distribution $distro"
} else {
    Write-BootstrapLog "DRY-RUN: would select a WSL Ubuntu distribution"
    $distro = "Ubuntu"
}

$setupWsl = Convert-ToWslPath $setupSh
# When scripts live in installer/, repo root is the parent. When bundled under
# resources/installer/, the payload root holds docs/ and physics/.
$payloadRootWin = Split-Path -Parent $setupSh
if ((Split-Path -Leaf $payloadRootWin) -eq "installer") {
    $payloadRootWin = Split-Path -Parent $payloadRootWin
}
if ((Split-Path -Leaf $payloadRootWin) -eq "resources") {
    $payloadRootWin = Split-Path -Parent $payloadRootWin
}
$payloadRootWsl = Convert-ToWslPath $payloadRootWin

# Normalize CRLF to LF before bash runs the script. A Windows checkout with
# core.autocrlf=true can rewrite installer/setup_wsl_env.sh even when Git
# attributes request LF. Copy through tr -d '\r' into a WSL temp file so an
# end-user install never fails on pipefail\r or $'{\r' syntax errors.
$setupArgs = "--repo-root '$payloadRootWsl'"
if ($DryRun) {
    $setupArgs = "--dry-run $setupArgs"
}
$setupCmd = "export REACTOR_SIM_V2_BOOTSTRAP_LOG=`$HOME/reactor_sim_v2_bootstrap.log; "
$setupCmd += "tmp=`$(mktemp); "
$setupCmd += "tr -d '\r' < '$setupWsl' > `"`$tmp`"; "
$setupCmd += "chmod +x `"`$tmp`"; "
$setupCmd += "bash `"`$tmp`" $setupArgs; "
$setupCmd += "status=`$?; rm -f `"`$tmp`"; exit `$status"
$setupCode = Invoke-WslBash -Distro $distro -BashCommand $setupCmd
if ($setupCode -ne 0) {
    Fail-Bootstrap "setup_wsl_env.sh failed with exit code $setupCode"
}

if (-not $SkipNuclearData) {
    $fetchWsl = Convert-ToWslPath $fetchPy
    $manifestWsl = Convert-ToWslPath $manifestPath
    $fetchCmd = "python3 '$fetchWsl' --manifest '$manifestWsl' --dest `$HOME/reactor_sim_v2_data/nuclear_data"
    if ($DryRun) {
        $fetchCmd += " --dry-run"
    } else {
        $fetchCmd += " --download --extract"
    }
    $fetchCode = Invoke-WslBash -Distro $distro -BashCommand $fetchCmd
    if ($fetchCode -ne 0) {
        Fail-Bootstrap "fetch_nuclear_data.py failed with exit code $fetchCode"
    }
}

Write-BootstrapLog "Reactor Sim v2 WSL/OpenMC bootstrap complete"
exit 0
