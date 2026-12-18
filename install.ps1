[CmdletBinding()]
param(
    [ValidateSet('windows','sign','android','ios','models','research','experiments','rb3','all','r4')]
    [string]$ProfileName='windows',
    [switch]$OnlyDownload,
    [switch]$Check,
    [string]$Source
)
$ErrorActionPreference='Stop'
Import-Module Microsoft.PowerShell.Utility -ErrorAction Stop
Set-Location -LiteralPath $PSScriptRoot
$cache = Join-Path $PSScriptRoot '.download'
$env:PYTHONHOME=$null
$env:PYTHONPATH=$null
$env:PYTHONNOUSERSITE='1'
$env:PYTHONUTF8='1'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PIP_NO_CACHE_DIR='1'
$env:PIP_DISABLE_PIP_VERSION_CHECK='1'
$env:MEDIVOICE_LOG_TEXT='0'
$python=Join-Path $PSScriptRoot 'runtime\python\python.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    if ($Check) { throw 'Bootstrap Python is missing. Run the installer first.' }
    $archive=Join-Path $cache 'python-01.zip'
    $hash='c98dfe5ba57b2ce975ee60b01b135df876c50b966441ea93c09db3aebfd7ed36'
    $url='https://github.com/quocbao271207/MediVoice/releases/download/v2.1.2/python-01.zip'
    New-Item -Path $cache -ItemType Directory -Force | Out-Null
    if ((Get-Item -LiteralPath $cache -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Use an ordinary folder for downloads.' }
    if (!(Test-Path -LiteralPath $archive) -or (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $hash) {
        Write-Host 'Downloading the Windows x64 Python runtime...'
        & curl.exe --retry 4 --fail --location --proto '=https' --output $archive $url
        if ($LASTEXITCODE) { throw 'Python download failed. Check the connection and try again.' }
    }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $hash) { throw 'Incorrect Python SHA-256.' }
    if (Test-Path -LiteralPath 'runtime\python') { throw 'Please move the incomplete runtime\python directory aside and retry.' }
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $temp=Join-Path $cache ([guid]::NewGuid().ToString())
    [IO.Compression.ZipFile]::ExtractToDirectory($archive,$temp)
    New-Item -ItemType Directory -Force -Path 'runtime' | Out-Null
    Move-Item -LiteralPath (Join-Path $temp 'runtime\python') -Destination (Split-Path -Parent $python)
    Remove-Item -LiteralPath (Join-Path $temp 'runtime')
    Remove-Item -LiteralPath $temp
    Remove-Item -LiteralPath $archive
}
New-Item -Path $cache -ItemType Directory -Force | Out-Null
$env:TEMP=$env:TMP=$cache
$parameters=@('-I','-B','-X','utf8','scripts\restore.py',$ProfileName)
if ($Check) { $parameters+='--check' }
if ($Source) { $parameters+=@('--source',$Source) }
& $python @parameters
if ($LASTEXITCODE) { throw 'Restore failed. You can rerun the same command.' }
if (!$Check -and !$OnlyDownload -and $ProfileName -in @('windows','all')) {
    & (Join-Path $PSScriptRoot 'setup_windows.ps1') -Offline
    if ($LASTEXITCODE) { throw 'Windows setup failed.' }
    Write-Host 'Ready. Open Run_MediVoice.bat'
}
