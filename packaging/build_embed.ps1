param(
    [string]$PythonVersion = "3.13.3",
    [string]$OutputDir = "dist",
    [string]$AppVersion = ""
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
python -m pip install --no-warn-script-location --upgrade --python-version 3.13 --only-binary=:all: --platform win_amd64 -r (Join-Path $RepoRoot "requirements.txt") --target $SitePackages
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

# Stamp version from -AppVersion or latest git tag so About dialog works without .git
if (-not $AppVersion) {
    $gitTag = (& git -C $RepoRoot describe --tags --abbrev=0 2>$null)
    if ($LASTEXITCODE -eq 0 -and $gitTag) {
        $AppVersion = $gitTag.Trim()
    }
}
if ($AppVersion) {
    $AppVersion = $AppVersion -replace '^v', ''
    [System.IO.File]::WriteAllText((Join-Path $StageDir "set_builder\VERSION"), $AppVersion, [System.Text.UTF8Encoding]::new($false))
}

# Create ASCII portable launcher that starts pythonw.exe without keeping a console open
@"
@echo off
start "" "%~dp0python\pythonw.exe" "%~dp0set_builder_mvp.py"
"@ | Set-Content -Path (Join-Path $StageDir "Launch_Korg_Set_Builder.bat") -Encoding ASCII

$DistChannelFile = Join-Path $StageDir "set_builder\DIST_CHANNEL"

# 1) Create Zstandard portable archive (.tar.zst) using Python zstandard
[System.IO.File]::WriteAllText($DistChannelFile, "portable", [System.Text.UTF8Encoding]::new($false))
$TarZstPath = Join-Path $DistRoot "KorgSetBuilder-Portable.tar.zst"
if (Test-Path $TarZstPath) {
    Remove-Item -Force $TarZstPath
}
Write-Host "Creating Zstandard portable archive: $TarZstPath"
python -c @"
import pathlib, sys, tarfile, zstandard
stage = pathlib.Path(sys.argv[1])
out = pathlib.Path(sys.argv[2])
cctx = zstandard.ZstdCompressor(level=19, threads=-1)
with out.open('wb') as f:
    with cctx.stream_writer(f) as zf:
        with tarfile.open(fileobj=zf, mode='w|') as tf:
            tf.add(stage, arcname='KorgSetBuilder')
"@ $StageDir $TarZstPath
if ($LASTEXITCODE -ne 0) {
    throw "Failed to create $TarZstPath"
}

# 2) Create Zstandard self-extracting Portable EXE (extracts to Temp, runs app, deletes Temp on exit)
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
    [System.IO.File]::WriteAllText($DistChannelFile, "portable-sfx", [System.Text.UTF8Encoding]::new($false))
    Push-Location $StageDir
    & $SevenZipExe a -t7z -m0=zstd -mx19 $Portable7z * | Out-Host
    $rc = $LASTEXITCODE
    Pop-Location
    if ($rc -ne 0) {
        throw "7z zstd compression failed with exit code $rc"
    }

    # Require a Zstd-enabled installer SFX stub (7zS.sfx preferred: static CRT, no VCRUNTIME dependency).
    # Never fall back to plain 7z.sfx (which only extracts without running or cleaning up Temp).
    $SfxModule = $null
    foreach ($sfxName in @("7zS.sfx", "7zSD.sfx")) {
        $sfxCand = Join-Path $SevenZipDir $sfxName
        if (Test-Path $sfxCand) {
            $SfxModule = $sfxCand
            break
        }
    }

    if (-not $SfxModule) {
        $SfxSetupUrl = "https://github.com/mcmilk/7-Zip-zstd/releases/download/v25.01-v1.5.7-R3/Sfx-Setup-x64.7z"
        $SfxSetupSha256 = "B3A748D6863D5F34A927D1A2BC562AFC916780498CC8CBE559848B8BD1087E28"
        $SfxSetupArchive = Join-Path $DistRoot "Sfx-Setup-x64.7z"
        $SfxExtractDir = Join-Path $DistRoot "sfx-setup"
        if (-not (Test-Path $SfxSetupArchive)) {
            Write-Host "Downloading Zstd installer SFX stub from $SfxSetupUrl ..."
            Invoke-WebRequest -Uri $SfxSetupUrl -OutFile $SfxSetupArchive
        }
        $actualHash = (Get-FileHash -Path $SfxSetupArchive -Algorithm SHA256).Hash
        if ($actualHash -ne $SfxSetupSha256) {
            throw "SHA256 mismatch for $SfxSetupArchive (expected $SfxSetupSha256, got $actualHash)"
        }
        if (Test-Path $SfxExtractDir) { Remove-Item -Recurse -Force $SfxExtractDir }
        & $SevenZipExe x $SfxSetupArchive "-o$SfxExtractDir" -y | Out-Host
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to extract $SfxSetupArchive"
        }
        foreach ($sfxName in @("7zS.sfx", "7zSD.sfx")) {
            $sfxCand = Join-Path $SfxExtractDir $sfxName
            if (Test-Path $sfxCand) {
                $SfxModule = $sfxCand
                break
            }
        }
    }

    if (-not $SfxModule) {
        throw "No Zstd-enabled installer SFX module (7zS.sfx / 7zSD.sfx) available; cannot build Portable EXE."
    }

    # Patch icon and version metadata on a copy of the SFX stub BEFORE appending the archive.
    $AppIconPath = Join-Path $RepoRoot "set_builder\assets\app_icon.ico"
    $PatchedSfx = Join-Path $DistRoot "sfx_patched.sfx"
    Copy-Item -Path $SfxModule -Destination $PatchedSfx -Force
    if (Test-Path $AppIconPath) {
        $RceditUrl = "https://github.com/electron/rcedit/releases/download/v2.0.0/rcedit-x64.exe"
        $RceditSha256 = "3E7801DB1A5EDBEC91B49A24A094AAD776CB4515488EA5A4CA2289C400EADE2A"
        $RceditExe = Join-Path $DistRoot "rcedit-x64.exe"
        if (-not (Test-Path $RceditExe)) {
            Write-Host "Downloading rcedit-x64.exe from $RceditUrl ..."
            Invoke-WebRequest -Uri $RceditUrl -OutFile $RceditExe
        }
        $rceditHash = (Get-FileHash -Path $RceditExe -Algorithm SHA256).Hash
        if ($rceditHash -ne $RceditSha256) {
            throw "SHA256 mismatch for $RceditExe (expected $RceditSha256, got $rceditHash)"
        }
        $rcArgs = @(
            $PatchedSfx,
            "--set-icon", $AppIconPath,
            "--set-version-string", "ProductName", "Korg Pa600 Set Builder",
            "--set-version-string", "FileDescription", "Korg Pa600 Set Builder (Portable)"
        )
        if ($AppVersion -match '^\d+(\.\d+){1,3}$') {
            $rcArgs += @("--set-file-version", $AppVersion, "--set-product-version", $AppVersion)
        }
        Write-Host "Embedding app icon into SFX stub ($PatchedSfx)..."
        & $RceditExe @rcArgs
        if ($LASTEXITCODE -ne 0) {
            throw "rcedit failed with exit code $LASTEXITCODE"
        }
    }

    Write-Host "Building Portable SFX EXE using $PatchedSfx ..."
    $SfxConfig = Join-Path $DistRoot "sfx_config.txt"
    $SfxConfigText = ";!@Install@!UTF-8!`r`nTitle=`"Korg Set Builder`"`r`nRunProgram=`"python\\pythonw.exe set_builder_mvp.py`"`r`n;!@InstallEnd@!`r`n"
    [System.IO.File]::WriteAllText($SfxConfig, $SfxConfigText, [System.Text.UTF8Encoding]::new($false))

    $outStream = [System.IO.File]::Create($PortableExe)
    try {
        foreach ($part in @($PatchedSfx, $SfxConfig, $Portable7z)) {
            $inStream = [System.IO.File]::OpenRead($part)
            try { $inStream.CopyTo($outStream) } finally { $inStream.Dispose() }
        }
    } finally {
        $outStream.Dispose()
    }

    if (Test-Path $PatchedSfx) { Remove-Item -Force $PatchedSfx }
    if (Test-Path $SfxConfig) { Remove-Item -Force $SfxConfig }
    if (-not (Test-Path $PortableExe)) {
        throw "Failed to assemble $PortableExe"
    }
    Remove-Item -Force $Portable7z
} else {
    throw "7-Zip-Zstandard not found; cannot build Portable EXE."
}

Write-Host "Packaging staging complete: $DistRoot"
[System.IO.File]::WriteAllText($DistChannelFile, "portable", [System.Text.UTF8Encoding]::new($false))
