param(
    [string]$PythonVersion = "3.13.3",
    [string]$OutputDir = "dist"
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$DistRoot = Join-Path $RepoRoot $OutputDir
$StageDir = Join-Path $DistRoot "KorgSetBuilder"
$PythonDir = Join-Path $StageDir "python"
$SitePackages = Join-Path $PythonDir "Lib\site-packages"
$EmbedZipName = "python-$PythonVersion-embed-amd64.zip"
$EmbedZipUrl = "https://www.python.org/ftp/python/$PythonVersion/$EmbedZipName"
$EmbedZipPath = Join-Path $DistRoot $EmbedZipName

if (Test-Path $StageDir) {
    Remove-Item -Recurse -Force $StageDir
}
New-Item -ItemType Directory -Force -Path $DistRoot, $StageDir, $PythonDir, $SitePackages | Out-Null

if (-not (Test-Path $EmbedZipPath)) {
    Write-Host "Downloading $EmbedZipUrl ..."
    Invoke-WebRequest -Uri $EmbedZipUrl -OutFile $EmbedZipPath
}

Write-Host "Extracting embeddable Python..."
Expand-Archive -Path $EmbedZipPath -DestinationPath $PythonDir -Force

# Configure python313._pth so embeddable Python finds site-packages and the app root (..)
$PthFile = Get-ChildItem -Path $PythonDir -Filter "python*._pth" | Select-Object -First 1
if (-not $PthFile) {
    throw "Could not find python*._pth in $PythonDir"
}
$PythonZip = (Get-ChildItem -Path $PythonDir -Filter "python*.zip" | Select-Object -First 1).Name
@"
$PythonZip
.
..
Lib\site-packages
import site
"@ | Set-Content -Path $PthFile.FullName -Encoding ASCII

Write-Host "Installing runtime dependencies into embeddable site-packages..."
python -m pip install --no-warn-script-location --upgrade -r (Join-Path $RepoRoot "requirements.txt") --target $SitePackages
if ($LASTEXITCODE -ne 0) {
    throw "pip install failed with exit code $LASTEXITCODE"
}

# Copy application source without __pycache__
foreach ($pkg in @("korg_pa", "set_builder")) {
    $src = Join-Path $RepoRoot $pkg
    $dst = Join-Path $StageDir $pkg
    Copy-Item -Path $src -Destination $dst -Recurse -Force
    Get-ChildItem -Path $dst -Recurse -Directory -Filter "__pycache__" | Remove-Item -Recurse -Force
}
Copy-Item -Path (Join-Path $RepoRoot "set_builder_mvp.py") -Destination $StageDir -Force

# Create ASCII portable launcher that starts pythonw.exe without keeping a console open
@"
@echo off
start "" "%~dp0python\pythonw.exe" "%~dp0set_builder_mvp.py"
"@ | Set-Content -Path (Join-Path $StageDir "Launch_Korg_Set_Builder.bat") -Encoding ASCII

$PortableZip = Join-Path $DistRoot "KorgSetBuilder-Portable.zip"
if (Test-Path $PortableZip) {
    Remove-Item -Force $PortableZip
}
Write-Host "Creating portable archive: $PortableZip"
Compress-Archive -Path $StageDir -DestinationPath $PortableZip -CompressionLevel Optimal

Write-Host "Embeddable staging complete: $StageDir"
