[CmdletBinding()]
param([switch]$Repair, [switch]$InstallReviewer, [switch]$InstallJapaneseTranslator, [switch]$InstallComicTextDetector, [switch]$InstallLama)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
. (Join-Path $PSScriptRoot 'file_integrity.ps1')
$root = Split-Path -Parent $PSScriptRoot
$runtime = Join-Path $root '.runtime'
$downloads = Join-Path $runtime 'downloads'
$venv = Join-Path $root '.venv'
$models = Join-Path $root 'models'
$python = Join-Path $venv 'Scripts\python.exe'
$uv = Join-Path $runtime 'uv\uv.exe'
$pythonVersion = '3.12.16'
$assets = Get-StudioModelAssets
$llamaBuild = 'b13079'

function Test-Hash {
    param([string]$File, [string]$Expected)

    return (Test-Path -LiteralPath $File -PathType Leaf) -and ((Get-Sha256 $File) -eq $Expected)
}

function Assert-ExitCode {
    param([int]$Code, [string]$Action)

    if ($Code -ne 0) {
        throw "$Action (codigo $Code)."
    }
}

function Get-VerifiedDownload {
    param([string]$Name, [string]$Url, [string]$Hash)

    $cached = Join-Path $downloads $Name
    if (Test-Hash $cached $Hash) {
        return $cached
    }

    $partial = "$cached.partial"
    Write-Host "Descargando $Name ..."
    $curl = (Get-Command curl.exe -CommandType Application -ErrorAction Stop).Source
    $arguments = @('--fail', '--location', '--retry', '2', '--connect-timeout', '15',
        '--speed-limit', '1024', '--speed-time', '120', '--silent', '--show-error', '--output', $partial)

    if (-not (Test-Hash $partial $Hash)) {
        if ((Test-Path -LiteralPath $partial -PathType Leaf) -and (Get-Item -LiteralPath $partial).Length) {
            & $curl @arguments --continue-at - $Url
            if ($LASTEXITCODE -eq 33 -or $LASTEXITCODE -eq 36 -or $LASTEXITCODE -eq 22) {
                # Some providers stop accepting an older partial transfer or its Range request.
                & $curl @arguments $Url
            }
        } else {
            & $curl @arguments $Url
        }
        Assert-ExitCode $LASTEXITCODE "No se pudo descargar $Name"
    }

    if (-not (Test-Hash $partial $Hash)) {
        $rejected = "$partial.rechazado-$(Get-Date -Format 'yyyyMMddHHmmssfff')"
        Move-Item -LiteralPath $partial -Destination $rejected
        throw "SHA-256 incorrecto para $Name. Ejecuta el instalador para descargarlo de nuevo."
    }

    Move-Item -LiteralPath $partial -Destination $cached -Force
    return $cached
}

function Install-Archive {
    param([string]$Name, [string]$Url, [string]$Hash, [string]$Destination, [string]$Entry)

    if ($Repair -or -not (Test-Path -LiteralPath (Join-Path $Destination $Entry) -PathType Leaf)) {
        $archive = Get-VerifiedDownload $Name $Url $Hash
        $tar = (Get-Command tar.exe -CommandType Application -ErrorAction Stop).Source
        New-Item -ItemType Directory -Path $Destination -Force | Out-Null
        & $tar -xf $archive -C $Destination
        Assert-ExitCode $LASTEXITCODE "No se pudo extraer $Name"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $Destination $Entry) -PathType Leaf)) {
        throw "No se encontro $Entry en el archivo $Name."
    }
}

function Install-Model {
    param([hashtable]$Asset)

    $name = $Asset.Name
    $path = Join-Path $models $name
    Write-Host "Verificando $name ..."
    if (Test-Hash $path $Asset.Hash) {
        return
    }

    if ($drive.AvailableFreeSpace -lt 2GB -and
        -not (Test-Hash (Join-Path $downloads $name) $Asset.Hash)) {
        throw "Se requieren 2 GiB libres para descargar $name."
    }
    $source = Get-VerifiedDownload $name "$($Asset.BaseUrl)/$name" $Asset.Hash
    if (Test-Path -LiteralPath $path -PathType Leaf) {
        $backup = Join-Path $downloads "$name.anterior-$(Get-Date -Format 'yyyyMMddHHmmssfff')"
        [System.IO.File]::Replace($source, $path, $backup)
    } else {
        Move-Item -LiteralPath $source -Destination $path
    }
}

function Install-Complement {
    param([string]$Script, [string]$FailureNotice, [string[]]$Options = @())

    $command = @('-X', 'utf8', (Join-Path $PSScriptRoot $Script))
    if ($Repair) {
        $command += '--repair'
    }
    & $python @command @Options
    if ($LASTEXITCODE -ne 0) {
        Write-Warning $FailureNotice
    }
}

function Test-Python {
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        return $false
    }
    & $python -c 'import struct, sys; sys.exit(not (struct.calcsize(chr(80)) == 8 and sys.version_info[:3] == (3, 12, 16)))' 2>$null
    return $LASTEXITCODE -eq 0
}

$lock = $null
try {
    if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64') {
        throw 'Esta instalacion requiere Windows x64 (AMD64).'
    }

    [System.Diagnostics.Process]::GetCurrentProcess().PriorityClass = 'BelowNormal'
    New-Item -ItemType Directory -Force -Path $runtime, $downloads, $models | Out-Null
    $lockPath = Join-Path $runtime 'install.lock'
    try {
        $lock = [System.IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [System.IO.IOException] {
        throw 'Ya hay una instalacion o reparacion en curso.'
    }

    $drive = [System.IO.DriveInfo]::new([System.IO.Path]::GetPathRoot($root))
    if (-not (Test-Path -LiteralPath (Join-Path $models $assets.translation.Name) -PathType Leaf) -and $drive.AvailableFreeSpace -lt 5GB) {
        throw 'Se requieren 5 GiB libres para la descarga inicial y la instalacion.'
    }

    $uvFile = 'uv-x86_64-pc-windows-msvc.zip'
    Install-Archive $uvFile "https://github.com/astral-sh/uv/releases/download/0.13.13/$uvFile" `
        'b656d0fee47bfac6d2656743c74131b248aaadcfa7359fa0b0c05b07d8ed576a' (Join-Path $runtime 'uv') 'uv.exe'

    $env:UV_PYTHON_INSTALL_DIR = Join-Path $runtime 'python'
    $env:UV_CACHE_DIR = Join-Path $runtime 'cache'
    $env:UV_PYTHON_INSTALL_REGISTRY = '0'
    $env:UV_PYTHON_INSTALL_BIN = '0'
    $env:UV_NO_PROGRESS = '1'
    $env:UV_LINK_MODE = 'copy'
    $env:PYTHONNOUSERSITE = '1'

    if (-not (Test-Python)) {
        Write-Host "Preparando Python $pythonVersion x64 ..."
        & $uv python install $pythonVersion
        Assert-ExitCode $LASTEXITCODE 'No se pudo instalar Python'
        if (-not (Test-Python)) {
            # Preserve any previous venv files while rebuilding only this project's interpreter and packages.
            & $uv venv --allow-existing --managed-python --python $pythonVersion $venv
            Assert-ExitCode $LASTEXITCODE 'No se pudo preparar el entorno virtual'
        }
        if (-not (Test-Python)) {
            throw 'El entorno virtual no contiene el Python x64 esperado.'
        }
    }

    Write-Host 'Comprobando las dependencias del entorno virtual ...'
    $lockFile = Join-Path $root 'requirements.txt'
    # Preserve the verified wheels installed separately by the OCR and light translation hooks.
    $syncArgs = @('pip', 'install', '--requirements', $lockFile, '--python', $python, '--no-deps', '--only-binary', ':all:', '--require-hashes')
    if ($Repair) {
        $syncArgs += '--reinstall'
    }
    & $uv @syncArgs
    Assert-ExitCode $LASTEXITCODE 'No se pudieron instalar las dependencias'

    $variants = [ordered]@{
        cpu = 'a34830c6a18f9a3409eebf5ad83d64d06acb74e252612a26b9e10cf4f0f36451'
        vulkan = '25a2dab9aefb5b46b4585479b9e8683fd0ff68f43ad06ba41639383a6fc1ec2e'
    }
    foreach ($variant in $variants.Keys) {
        $file = "llama-$llamaBuild-bin-win-$variant-x64.zip"
        Install-Archive $file "https://github.com/ggml-org/llama.cpp/releases/download/$llamaBuild/$file" `
            $variants[$variant] (Join-Path $runtime "llama-$variant") 'llama-server.exe'
    }

    Install-Model $assets.translation

    & $python -c "from PySide6.QtWidgets import QApplication; import cv2, onnxruntime, PIL, psutil, pypdfium2, pynvml, rapidocr; assert 'CPUExecutionProvider' in onnxruntime.get_available_providers()"
    Assert-ExitCode $LASTEXITCODE 'Fallo la comprobacion de los modulos instalados'
    Install-Complement 'install_ocr.py' 'El OCR adicional no se completo. RapidOCR base sigue disponible. Puedes volver a ejecutar REPARAR.bat.'
    Install-Complement 'install_light.py' 'No se pudo preparar la traduccion ligera. Hy-MT3 sigue disponible. Puedes volver a ejecutar REPARAR.bat.'
    $inpaintOptions = @()
    if ($InstallComicTextDetector) {
        $inpaintOptions += '--comic-text-detector'
    }
    if ($InstallLama) {
        $inpaintOptions += '--lama'
    }
    Install-Complement 'install_inpaint.py' 'No se pudo preparar la reconstruccion local. La composicion basica sigue disponible.' $inpaintOptions
    $linguistics = Join-Path $runtime 'linguistics'
    & $uv pip install --python $python --target $linguistics --only-binary ':all:' --require-hashes -r (Join-Path $PSScriptRoot 'requirements-japanese.txt')
    if ($LASTEXITCODE -ne 0) {
        Write-Warning 'Sudachi no se pudo instalar. El análisis japonés integrado sigue disponible.'
    }
    $japaneseModel = Join-Path $models $assets.japanese.Name
    if ($InstallJapaneseTranslator -or ($Repair -and (Test-Path -LiteralPath $japaneseModel -PathType Leaf))) {
        Install-Model $assets.japanese
    }
    $reviewerPath = Join-Path $models $assets.reviewer.Name
    if ($InstallReviewer -or ($Repair -and (Test-Path -LiteralPath $reviewerPath -PathType Leaf))) {
        Install-Model $assets.reviewer
    }
    & (Join-Path $runtime 'llama-cpu\llama-server.exe') --version
    Assert-ExitCode $LASTEXITCODE 'Fallo la comprobacion del motor local'
    Write-Host 'Entorno base listo. Abre INICIAR.bat para ejecutar la aplicacion.'
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
} finally {
    if ($null -ne $lock) {
        $lock.Dispose()
    }
}
