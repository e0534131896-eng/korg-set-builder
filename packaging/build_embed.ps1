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

# 1) Create Zstandard portable archive (.tar.zst) using Python zstandard
$TarZstPath = Join-Path $DistRoot "KorgSetBuilder-Portable.tar.zst"
if (Test-Path $TarZstPath) {
    Remove-Item -Force $TarZstPath
}
Write-Host "Creating Zstandard portable archive: $TarZstPath"
python -c @"
import pathlib, tarfile, zstandard
stage = pathlib.Path(r'$StageDir')
out = pathlib.Path(r'$TarZstPath')
cctx = zstandard.ZstdCompressor(level=19, threads=-1)
with out.open('wb') as f:
    with cctx.stream_writer(f) as zf:
        with tarfile.open(fileobj=zf, mode='w|') as tf:
            tf.add(stage, arcname='KorgSetBuilder')
"@
if ($LASTEXITCODE -ne 0) {
    throw "Failed to create $TarZstPath"
}

# 2) Create Zstandard self-extracting Portable EXE using 7-Zip-Zstandard if available
$SevenZipDirs = @(
    "C:\Program Files\7-Zip-Zstandard",
    "C:\Program Files (x86)\7-Zip-Zstandard",
    "C:\Program Files\7-Zip"
)
$SevenZipExe = $null
$SevenZipDir = $null
foreach ($d in $SevenZipDirs) {
    $cand = Join-Path $d "7z.exe"
    if (Test-Path $cand) {
        $SevenZipExe = $cand
        $SevenZipDir = $d
        break
    }
}

if ($SevenZipExe) {
    $Portable7z = Join-Path $DistRoot "KorgSetBuilder-Portable.7z"
    $PortableExe = Join-Path $DistRoot "KorgSetBuilder-Portable.exe"
    if (Test-Path $Portable7z) { Remove-Item -Force $Portable7z }
    if (Test-Path $PortableExe) { Remove-Item -Force $PortableExe }

    Write-Host "Compressing Portable 7z with Zstandard ($SevenZipExe)..."
    Push-Location $StageDir
    & $SevenZipExe a -t7z -m0=zstd -mx19 $Portable7z * | Out-Host
    $rc = $LASTEXITCODE
    Pop-Location
    if ($rc -ne 0) {
        throw "7z zstd compression failed with exit code $rc"
    }

    $SfxModule = $null
    $IsInstallerSfx = $false
    foreach ($sfxName in @("7zSD.sfx", "7zS2.sfx", "7zS.sfx", "7z.sfx")) {
        $sfxCand = Join-Path $SevenZipDir $sfxName
        if (Test-Path $sfxCand) {
            $SfxModule = $sfxCand
            $IsInstallerSfx = ($sfxName -ne "7z.sfx")
            break
        }
    }

    if ($SfxModule) {
        Write-Host "Building Portable SFX EXE using $SfxModule ..."
        $Parts = @($SfxModule)
        $SfxConfig = $null
        if ($IsInstallerSfx) {
            $SfxConfig = Join-Path $DistRoot "sfx_config.txt"
            @"
;!@Install@!UTF-8!
Title="Korg Set Builder"
RunProgram="python\\pythonw.exe set_builder_mvp.py"
;!@InstallEnd@!
"@ | Set-Content -Path $SfxConfig -Encoding UTF8
            $Parts += $SfxConfig
        }
        $Parts += $Portable7z

        $outStream = [System.IO.File]::Create($PortableExe)
        try {
            foreach ($part in $Parts) {
                $inStream = [System.IO.File]::OpenRead($part)
                try { $inStream.CopyTo($outStream) } finally { $inStream.Dispose() }
            }
        } finally {
            $outStream.Dispose()
        }

        if ($SfxConfig -and (Test-Path $SfxConfig)) { Remove-Item -Force $SfxConfig }
        if (-not (Test-Path $PortableExe)) {
            throw "Failed to assemble $PortableExe"
        }
        Remove-Item -Force $Portable7z
    } else {
        throw "No .sfx module found in $SevenZipDir; cannot build Portable EXE."
    }
} else {
    throw "7-Zip-Zstandard not found; cannot build Portable EXE."
}

Write-Host "Packaging staging complete: $DistRoot"
