#Requires -Version 5.1
# Run on an isolated Windows CI runner or disposable VM. No physical scanner is opened.
$ErrorActionPreference = 'Stop'
$source = Split-Path $PSScriptRoot -Parent
$root = Join-Path ([IO.Path]::GetTempPath()) ('Chroma smoke ' + [Guid]::NewGuid().ToString('N'))
$launcher = "$root-test.lnk"
$installer = Join-Path $source 'scripts/install-windows.ps1'
$port = 18993
try {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Source $source -Root $root -Launcher $launcher -Port $port -NoOpen
    if ($LASTEXITCODE -ne 0) { throw 'Fresh install failed' }
    if (-not (Test-Path -LiteralPath $launcher)) { throw 'Desktop shortcut missing' }
    $config = Invoke-RestMethod "http://127.0.0.1:$port/api/config"
    if (-not $config.nix_available -or -not $config.scanner_available) { throw 'Scanner dependencies missing' }
    $first = Get-Content -LiteralPath "$root/install.json" -Raw | ConvertFrom-Json
    if ($first.ref -ne 'main') { throw 'Fresh installs must follow stable main' }
    $runtime = Join-Path $root "releases/$($first.release)/.venv/Scripts/python.exe"
    & $runtime -c 'import td1s, serial, paho.mqtt.client'
    if ($LASTEXITCODE -ne 0) { throw 'Scanner or MQTT dependencies are not installed' }
    $sentinel = Join-Path $root 'data/preserved.txt'
    Set-Content -LiteralPath $sentinel -Value 'keep my measurements'
    # Reinstall from the checkout exercises the same activation path as an update.
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Source $source -Root $root -Launcher $launcher -Port $port -NoOpen
    if ($LASTEXITCODE -ne 0) { throw 'Update activation failed' }
    $second = Get-Content -LiteralPath "$root/install.json" -Raw | ConvertFrom-Json
    if ($first.release -eq $second.release) { throw 'Update did not activate a new release' }
    if ((Get-Content -LiteralPath $sentinel -Raw).Trim() -ne 'keep my measurements') { throw 'Data changed' }
    & "$root/chroma.cmd" stop
    if ($LASTEXITCODE -ne 0) { throw 'Stop failed' }
    if ((& "$root/chroma.cmd" status) -notcontains 'Stopped') { throw 'Status should be stopped' }
    # Exercise the actual shortcut target without opening a browser on CI.
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($launcher)
    if ($link.Description -notlike 'spoolsense-chroma-windows-v1-*') { throw 'Shortcut ownership missing' }
    $release = Join-Path $root "releases/$($second.release)"
    & "$release/.venv/Scripts/python.exe" "$release/scripts/windows-manager.py" --root $root start --no-open
    if ($LASTEXITCODE -ne 0) { throw 'Restart failed' }
    & "$root/chroma.cmd" uninstall
    if ($LASTEXITCODE -ne 0 -or (Test-Path -LiteralPath $launcher)) { throw 'Uninstall failed' }
    if (-not (Test-Path -LiteralPath $sentinel)) { throw 'Uninstall removed data' }
    Write-Host 'Windows install, start, update activation, stop, restart and data retention passed.'
} finally {
    if ((Test-Path -LiteralPath "$root/install.json") -and (Test-Path -LiteralPath "$root/chroma.cmd")) {
        & "$root/chroma.cmd" stop
    }
    if (Test-Path -LiteralPath $launcher) { Remove-Item -LiteralPath $launcher }
    # Remove only the unique temporary installation created by this smoke test.
    if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
}
