[CmdletBinding()]
param([switch]$VerifyModel)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'file_integrity.ps1')
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$models = Join-Path $root 'models'
$assets = Get-StudioModelAssets
$cpuEngine = Join-Path $root '.runtime\llama-cpu\llama-server.exe'
$vulkanEngine = Join-Path $root '.runtime\llama-vulkan\llama-server.exe'

Write-Host 'Manga Translation Studio - Diagnostico local'
Write-Host ''
$system = Get-CimInstance Win32_OperatingSystem
$processor = Get-CimInstance Win32_Processor | Select-Object -First 1
$drive = [System.IO.DriveInfo]::new([System.IO.Path]::GetPathRoot($root))
Write-Host "Windows: $($system.Caption) ($($system.Version), $($system.OSArchitecture))"
Write-Host "CPU: $($processor.Name) / $($processor.NumberOfCores) nucleos / $($processor.NumberOfLogicalProcessors) hilos"
Write-Host ('RAM libre / total: {0:F2} / {1:F2} GiB' -f ($system.FreePhysicalMemory / 1MB), ($system.TotalVisibleMemorySize / 1MB))
Write-Host ('Espacio libre: {0:F2} GiB' -f ($drive.AvailableFreeSpace / 1GB))

if (Get-Command nvidia-smi.exe -CommandType Application -ErrorAction SilentlyContinue) {
    Write-Host ''
    & nvidia-smi.exe --query-gpu=name,driver_version,driver_model.current,compute_cap,memory.total,memory.used,memory.free,temperature.gpu --format=csv
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'No se pudo consultar NVIDIA.'
    } else {
        $version = & nvidia-smi.exe -q | Select-String '^CUDA (UMD )?Version\s*:'
        foreach ($line in $version) {
            if ($line.Line -notlike '*Deprecated*') {
                Write-Host $line.Line.Trim()
            }
        }
    }
} else {
    Write-Host 'GPU NVIDIA: no se encontro nvidia-smi.'
}

Write-Host ''
foreach ($tool in @('nvcc.exe', 'cl.exe', 'cmake.exe', 'git.exe')) {
    $status = if (Get-Command $tool -CommandType Application -ErrorAction SilentlyContinue) { 'disponible' } else { 'fuera del PATH' }
    Write-Host "$($tool): $status"
}

if (Test-Path -LiteralPath $python -PathType Leaf) {
    Write-Host ''
    Write-Host 'Python del proyecto:'
    & $python -c "import struct, sys; print(sys.version.split()[0], struct.calcsize(chr(80))*8, 'bits')"
    Write-Host 'Versiones de Pillow, PySide6 Essentials, PDFium, RapidOCR y ONNX Runtime:'
    & $python -c "from importlib.metadata import version; print(*(version(name) for name in ('Pillow', 'PySide6-Essentials', 'pypdfium2', 'rapidocr', 'onnxruntime')), sep=chr(10))"
    & $python -c "from importlib.metadata import distributions; installed = {package.metadata.get('Name', '').lower(): package.version for package in distributions()}; print('Identificacion local de idiomas (py3langid):', installed.get('py3langid', 'pendiente'))"
} else {
    Write-Host 'Entorno del proyecto: pendiente de instalar.'
    if (Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue) {
        & py.exe -c "import struct, sys; print(sys.version.split()[0], struct.calcsize(chr(80))*8, 'bits en el Python del sistema')"
    }
}

if (Test-Path -LiteralPath $cpuEngine -PathType Leaf) {
    Write-Host ''
    Write-Host 'Motor llama.cpp CPU:'
    & $cpuEngine --version
}
if (Test-Path -LiteralPath $vulkanEngine -PathType Leaf) {
    Write-Host 'Dispositivos detectados por el motor Vulkan:'
    & $vulkanEngine --list-devices
}

Write-Host ''
$ocr = Join-Path $models 'ocr'
$ocrResources = [ordered]@{
    'Coreano (PP-OCRv5)' = @('korean_PP-OCRv5_rec_mobile.onnx')
    'Cirilico (PP-OCRv5)' = @('cyrillic_PP-OCRv5_rec_mobile.onnx')
    'Diccionarios chino simplificado y tradicional' = @('STCharacters.txt', 'TSCharacters.txt')
}
foreach ($resource in $ocrResources.Keys) {
    $missing = $ocrResources[$resource] | Where-Object {
        -not (Test-Path -LiteralPath (Join-Path $ocr $_) -PathType Leaf)
    }
    $status = if ($missing) { 'pendiente' } else { 'instalado' }
    Write-Host "OCR $($resource): $status"
}

Write-Host ''
$failed = $false
$inpaint = Join-Path $models 'inpaint\migan_pipeline_v2.onnx'
if (Test-Path -LiteralPath $inpaint -PathType Leaf) {
    Write-Host ("Reconstruccion MI-GAN: {0:N0} bytes" -f (Get-Item -LiteralPath $inpaint).Length)
    if ($VerifyModel) {
        $inpaintHash = Get-Sha256 $inpaint
        Write-Host "SHA-256: $inpaintHash"
        if ($inpaintHash -ne '6f1f3530a1a2324b19752018ce756088b07973cda8d7d890034ace5c8a48c40b') {
            Write-Host 'MI-GAN difiere de la version fijada.' -ForegroundColor Red
            $failed = $true
        }
    }
} else {
    Write-Host 'Reconstruccion MI-GAN: pendiente de instalar.'
}
$ctd = Join-Path $models 'inpaint\comictextdetector.pt.onnx'
if (Test-Path -LiteralPath $ctd -PathType Leaf) {
    Write-Host ("Detector de mascaras CTD: {0:N0} bytes" -f (Get-Item -LiteralPath $ctd).Length)
    if ($VerifyModel) {
        $ctdHash = Get-Sha256 $ctd
        Write-Host "SHA-256: $ctdHash"
        if ($ctdHash -ne '1a86ace74961413cbd650002e7bb4dcec4980ffa21b2f19b86933372071d718f') {
            Write-Host 'CTD difiere de la version fijada.' -ForegroundColor Red
            $failed = $true
        }
    }
} else {
    Write-Host 'Detector de mascaras CTD: opcional, sin instalar.'
}
$lama = Join-Path $models 'inpaint\lama_fp32.onnx'
if (Test-Path -LiteralPath $lama -PathType Leaf) {
    Write-Host ("Reconstruccion LaMa: {0:N0} bytes" -f (Get-Item -LiteralPath $lama).Length)
    if ($VerifyModel) {
        $lamaHash = Get-Sha256 $lama
        Write-Host "SHA-256: $lamaHash"
        if ($lamaHash -ne '1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6') {
            Write-Host 'LaMa difiere de la version fijada.' -ForegroundColor Red
            $failed = $true
        }
    }
} else {
    Write-Host 'Reconstruccion LaMa: complemento opcional.'
}
foreach ($type in $assets.Keys) {
    $asset = $assets[$type]
    $label = switch ($type) {
        'reviewer' { 'Revisor opcional' }
        'japanese' { 'Traductor japonés opcional' }
        default { 'Modelo predeterminado' }
    }
    $path = Join-Path $models $asset.Name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Write-Host "$($label): pendiente de instalar."
        continue
    }
    Write-Host ("{0} ({1}): {2:N0} bytes" -f $label, $asset.Name, (Get-Item -LiteralPath $path).Length)
    if ($VerifyModel) {
        $hash = Get-Sha256 $path
        Write-Host "SHA-256: $hash"
        if ($hash -ne $asset.Hash) {
            Write-Host "$($asset.Name) difiere de la version fijada." -ForegroundColor Red
            $failed = $true
        }
    }
}
if ($failed) {
    exit 1
}
