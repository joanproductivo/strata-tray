# Installs Strata Tray for the current user: the two Python packages it needs and a Start menu shortcut.
#   install.cmd              install (Start menu shortcut)
#   install.cmd -Desktop     also a desktop shortcut
#   install.cmd -Uninstall   remove the shortcuts (the app's folder and its data\ folder stay)
param([switch]$Desktop, [switch]$Uninstall)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$app = Join-Path $here 'app.py'

function Find-Python {
    # Python 3.10+ with tkinter, from python.org. The Microsoft Store Python keeps a private copy of AppData,
    # so its shortcuts and files would not be where Windows and Strata look: it is skipped.
    # No double quotes inside: Windows PowerShell 5.1 drops them when it passes the argument to python.
    # The path comes in base64: python and PowerShell use different code pages, and accents would change.
    $probe = 'import sys, tkinter, base64; sys.version_info >= (3, 10) and print(base64.b64encode(sys.executable.encode(''utf-16-le'')).decode())'
    $ErrorActionPreference = 'Continue'      # a warning python writes to stderr must not count as a failure
    foreach ($c in @(@('py', '-3'), @('python'))) {
        if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
        $rest = @($c | Select-Object -Skip 1)
        $out = & $c[0] @rest -c $probe 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $out) { continue }
        $path = [Text.Encoding]::Unicode.GetString([Convert]::FromBase64String("$out".Trim()))
        if ($path -notlike '*\WindowsApps\*') { return $path }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host 'Python 3.10 or newer (with tkinter) was not found.' -ForegroundColor Red
    Write-Host 'Install it from https://www.python.org/downloads/windows/ (tick "Add python.exe to PATH") and run this again.'
    exit 1
}
Write-Host "Python: $py"

if ($Uninstall) {
    & $py $app --shortcuts remove
    if ($LASTEXITCODE -ne 0) { exit 1 }
    Write-Host 'Quit the app from its tray icon if it is open, then delete this folder (data\ holds its settings and API key).'
    exit 0
}

& $py -m pip install --user --disable-pip-version-check -r (Join-Path $here 'requirements.txt')
if ($LASTEXITCODE -ne 0) { Write-Host 'pip could not install the packages.' -ForegroundColor Red; exit 1 }

$args2 = @($app, '--shortcuts', 'install')
if ($Desktop) { $args2 += '--desktop' }
& $py @args2
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host ''
Write-Host 'Done. Open "Strata Tray" from the Start menu; the first time it asks where Strata is.' -ForegroundColor Green
