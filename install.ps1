# Claude Code delete guard: one-line installer for Windows (PowerShell 5.1 or 7).
#
#   irm https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main/install.ps1 | iex
#   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main/install.ps1))) -Uninstall
#
# Finds a working Python 3 (py -3, python, python3; the Microsoft Store
# "python" stub fails the test run and is skipped), downloads guard_delete.py
# and install.py, and runs install.py with that Python.
# $env:GUARD_DELETE_SRC = <folder> uses local files instead of downloading.
# This file is ASCII only on purpose: PowerShell 5.1 may misread UTF-8 text.

param([switch]$Uninstall)

$ErrorActionPreference = 'Stop'

function Fail([string]$msg) {
    Write-Host "[delete-guard] ERROR: $msg" -ForegroundColor Red
    # throw instead of exit, so a pasted "irm | iex" does not close the window
    throw "[delete-guard] $msg"
}

# Returns the full path of a working Python >= 3.6 (its sys.executable), or $null.
function Find-Python {
    $candidates = @(
        @{ Exe = 'py'; Pre = @('-3') },
        @{ Exe = 'python'; Pre = @() },
        @{ Exe = 'python3'; Pre = @() }
    )
    foreach ($c in $candidates) {
        $cmd = Get-Command $c.Exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $cmd) { continue }
        $probe = 'import sys; assert sys.version_info >= (3, 6); print(sys.executable)'
        try {
            $out = & $cmd.Source @($c.Pre + @('-c', $probe)) 2>$null
        } catch {
            continue
        }
        if ($LASTEXITCODE -ne 0 -or -not $out) { continue }
        $exe = ([string]($out | Select-Object -Last 1)).Trim()
        if ($exe -and (Test-Path -LiteralPath $exe -PathType Leaf)) { return $exe }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Fail ("No working Python 3.6+ found (the Microsoft Store 'python' shortcut does not count). " +
          "Install Python from https://www.python.org/downloads/ (tick 'Add python.exe to PATH') " +
          "or run 'winget install Python.Python.3.12', open a new PowerShell window, and run this again.")
}
Write-Host "[delete-guard] Using Python: $py"

$baseUrl = if ($env:GUARD_DELETE_URL) { $env:GUARD_DELETE_URL } else { 'https://raw.githubusercontent.com/OrientLinden/claude-delete-guard/main' }
$tmp = $null
if ($env:GUARD_DELETE_SRC) {
    $src = $env:GUARD_DELETE_SRC
} else {
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ('guard_delete_' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    $src = $tmp
    foreach ($f in @('guard_delete.py', 'install.py')) {
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "$baseUrl/$f" -OutFile (Join-Path $src $f)
        } catch {
            Fail "Download failed: $baseUrl/$f ($($_.Exception.Message))"
        }
    }
}

$pyArgs = @((Join-Path $src 'install.py'), '--source', $src)
if ($Uninstall) { $pyArgs += '--uninstall' }
try {
    & $py @pyArgs
    $code = $LASTEXITCODE
} finally {
    if ($tmp) {
        foreach ($f in @('guard_delete.py', 'install.py')) {
            Remove-Item -LiteralPath (Join-Path $tmp $f) -Force -ErrorAction SilentlyContinue
        }
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
    }
}
if ($code -ne 0) { Fail "install.py failed (exit code $code), see the messages above." }
