#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Root = (Join-Path $env:LOCALAPPDATA 'SpoolSense Chroma'),
    [ValidatePattern('^[A-Za-z0-9._/-]+$')][string]$Ref = 'main',
    [ValidateRange(1024,65535)][int]$Port = 8000,
    [string]$Launcher = (Join-Path ([Environment]::GetFolderPath('Desktop')) 'SpoolSense Chroma.lnk'),
    [string]$Source,
    [ValidatePattern('^[a-f0-9]{32}$')][string]$ExpectedRelease,
    [switch]$NoStart,
    [switch]$NoOpen
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$work = $null
try {
    if ([Environment]::OSVersion.Platform -ne 'Win32NT' -or -not [Environment]::Is64BitProcess) {
        throw 'Use 64-bit Windows PowerShell on Windows 11 x64.'
    }
    if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw 'This installer currently supports Windows x64.' }
    $Root = [IO.Path]::GetFullPath($Root)
    $Launcher = [IO.Path]::GetFullPath($Launcher)
    if ([IO.Path]::GetExtension($Launcher) -ne '.lnk') { throw 'The desktop launcher must end in .lnk.' }
    if (Test-Path -LiteralPath $Root) {
        $item = Get-Item -LiteralPath $Root -Force
        if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'The installation root must be a real directory.'
        }
        $marker = Join-Path $Root '.chroma-managed'
        if (-not ((Test-Path -LiteralPath $marker) -and
                (Get-Content -LiteralPath $marker -Raw).Trim() -eq 'spoolsense-chroma-windows-v1')) {
            if (@(Get-ChildItem -LiteralPath $Root -Force).Count -gt 0) {
                throw 'Choose an empty folder or a managed Chroma installation.'
            }
        }
    }
    New-Item -ItemType Directory -Force -Path $Root | Out-Null
    Set-Content -LiteralPath (Join-Path $Root '.chroma-managed') -Value 'spoolsense-chroma-windows-v1' -Encoding ASCII
    foreach ($name in @('tools','logs','python','cache','data','releases')) {
        $path = Join-Path $Root $name
        if ((Test-Path -LiteralPath $path) -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Refusing to use a linked installation folder: $name"
        }
        New-Item -ItemType Directory -Force -Path $path | Out-Null
    }
    $log = Join-Path $Root 'logs/install.log'
    Write-Host "Installing Chroma. Detailed output: $log"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $work = Join-Path ([IO.Path]::GetTempPath()) ('chroma-windows-' + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $work | Out-Null
    $version = '0.12.3'
    $asset = 'uv-x86_64-pc-windows-msvc.zip'
    $url = "https://github.com/astral-sh/uv/releases/download/$version/$asset"
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile "$work/uv.zip"
    Invoke-WebRequest -UseBasicParsing -Uri "$url.sha256" -OutFile "$work/checksum"
    $expected = ((Get-Content -LiteralPath "$work/checksum" -Raw).Trim() -split '\s+')[0]
    if ($expected -notmatch '^[a-fA-F0-9]{64}$' -or (Get-FileHash "$work/uv.zip" -Algorithm SHA256).Hash -ne $expected) {
        throw 'uv checksum did not match; installation stopped.'
    }
    Expand-Archive -LiteralPath "$work/uv.zip" -DestinationPath "$work/uv"
    $binary = @(Get-ChildItem -LiteralPath "$work/uv" -Filter uv.exe -Recurse)
    if ($binary.Count -ne 1) { throw 'The uv archive did not contain one executable.' }
    $uv = Join-Path $Root 'tools/uv.exe'
    if (-not (Test-Path -LiteralPath $uv) -or
        (Get-FileHash -LiteralPath $uv).Hash -ne (Get-FileHash -LiteralPath $binary[0].FullName).Hash) {
        Copy-Item -LiteralPath $binary[0].FullName -Destination "$uv.new"
        Move-Item -LiteralPath "$uv.new" -Destination $uv -Force
    }
    if (-not $Source) {
        Invoke-WebRequest -UseBasicParsing -Uri "https://codeload.github.com/SpoolSense/spoolsense-chroma/zip/$Ref" -OutFile "$work/source.zip"
        Expand-Archive -LiteralPath "$work/source.zip" -DestinationPath "$work/source"
        $folders = @(Get-ChildItem -LiteralPath "$work/source" -Directory)
        if ($folders.Count -ne 1) { throw 'Unexpected source archive layout.' }
        $Source = $folders[0].FullName
    }
    $Source = (Resolve-Path -LiteralPath $Source).Path
    if (-not (Test-Path -LiteralPath "$Source/scripts/windows-manager.py")) {
        throw 'This source does not include the Windows installer. Use the Windows installer branch.'
    }
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Root 'python'
    $env:UV_CACHE_DIR = Join-Path $Root 'cache'
    $env:UV_PYTHON_PREFERENCE = 'only-managed'
    $ErrorActionPreference = 'Continue'
    & $uv python install --no-bin 3.12 >> $log 2>&1
    $result = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($result -ne 0) { throw "Python installation failed. See $log" }
    $arguments = @('run','--no-project','--python','3.12',"$Source/scripts/windows-manager.py",
        '--root',$Root,'install','--source',$Source,'--ref',$Ref,'--port',"$Port",'--launcher',$Launcher)
    if ($ExpectedRelease) { $arguments += @('--expected-release', $ExpectedRelease) }
    if ($NoStart) { $arguments += '--no-start' }
    if ($NoOpen) { $arguments += '--no-open' }
    & $uv @arguments
    if ($LASTEXITCODE -ne 0) { throw "Installation failed. See $log" }
} catch {
    Write-Host "Error: $_" -ForegroundColor Red
    exit 1
} finally {
    if ($work -and (Test-Path -LiteralPath $work)) { Remove-Item -LiteralPath $work -Recurse -Force }
}
