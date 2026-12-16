[CmdletBinding()]
param([switch]$VerifyModel, [switch]$Minimal, [switch]$InstallEditorial, [switch]$ModelsOnly)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'file_integrity.ps1')
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$models = Join-Path $root 'models'
$assets = Get-StudioModelAssets
$selection = @{ Repair = $true; Minimal = $Minimal; InstallEditorial = $InstallEditorial }
$plan = Get-StudioInstallPlan $selection $models (Join-Path $root '.runtime\installation-components.txt')
$failed = $false
$cpuEngine = Join-Path $root '.runtime\llama-cpu\llama-server.exe'
$vulkanEngine = Join-Path $root '.runtime\llama-vulkan\llama-server.exe'

Write-Host 'Manga Translation Studio - Diagnostico local'
Write-Host ('Componentes esperados: ' + ($plan.Components -join ', '))
if (-not $ModelsOnly) {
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
}

Write-Host ''
$ocr = Join-Path $models 'ocr'
$ocrResources = [ordered]@{
    'korean_PP-OCRv5_rec_mobile.onnx' = 'cd6e2ea50f6943ca7271eb8c56a877a5a90720b7047fe9c41a2e541a25773c9b'
    'cyrillic_PP-OCRv5_rec_mobile.onnx' = '90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711'
    'STCharacters.txt' = 'ed1d268e0ad028511dcf5b0089faed0a980ad332449ec11d481ceefde6879f41'
    'TSCharacters.txt' = '6b5a0a799bea2bb22c001f635eaa3fc2904310f0c08addbff275477a80ecf09a'
}
foreach ($resource in $ocrResources.Keys) {
    $path = Join-Path $ocr $resource
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Write-Host "OCR $($resource): pendiente."
        if ($VerifyModel -and $plan.Editorial) { $failed = $true }
    } elseif ($VerifyModel -and (Get-Sha256 $path) -ne $ocrResources[$resource]) {
        Write-Host "OCR $($resource): el SHA-256 difiere de la version fijada." -ForegroundColor Red
        $failed = $true
    } else {
        Write-Host "OCR $($resource): instalado."
    }
}

Write-Host ''
$morphology = (Test-Path -LiteralPath (Join-Path $root '.runtime\linguistics\sudachipy') -PathType Container) -and
    (Test-Path -LiteralPath (Join-Path $root '.runtime\linguistics\sudachidict_small\resources\system.dic') -PathType Leaf)
if ($morphology) {
    Write-Host 'Sudachi y diccionario japones: presentes.'
} else {
    Write-Host 'Sudachi y diccionario japones: pendientes.'
    if ($VerifyModel -and $plan.Editorial) { $failed = $true }
}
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
    if ($VerifyModel -and $plan.Editorial) { $failed = $true }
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
} elseif ('ctd' -in $plan.Components) {
    Write-Host 'Detector de mascaras CTD: pendiente de instalar.'
    if ($VerifyModel) { $failed = $true }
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
} elseif ('lama' -in $plan.Components) {
    Write-Host 'Reconstruccion LaMa: pendiente de instalar.'
    if ($VerifyModel) { $failed = $true }
} else {
    Write-Host 'Reconstruccion LaMa: complemento opcional.'
}
foreach ($type in $assets.Keys) {
    $asset = $assets[$type]
    $label = switch ($type) {
        'reviewer' { 'Escenas y revision Qwen3.5 2B' }
        'lightprojector' { 'Proyector visual Qwen3.5 2B' }
        'director' { 'Escenas, revision y vision Qwen3.5 4B' }
        'projector' { 'Proyector visual Qwen3.5 4B' }
        'japanese' { 'Traductor japones PLaMo' }
        default { 'Modelo predeterminado' }
    }
    $path = Join-Path $models $asset.Name
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        if ($type -in $plan.Models) {
            Write-Host "$($label): pendiente de instalar."
            if ($VerifyModel) { $failed = $true }
        } else {
            Write-Host "$($label): opcional."
        }
        continue
    }
    Write-Host ("{0} ({1}): {2:N0} bytes" -f $label, $asset.Name, (Get-Item -LiteralPath $path).Length)
    if ((Get-Item -LiteralPath $path).Length -ne $asset.Bytes) {
        Write-Host "$($asset.Name) tiene un tamano inesperado." -ForegroundColor Red
        if ($VerifyModel) { $failed = $true }
    } elseif ($VerifyModel) {
        $hash = Get-Sha256 $path
        Write-Host "SHA-256: $hash"
        if ($hash -ne $asset.Hash) {
            Write-Host "$($asset.Name) difiere de la version fijada." -ForegroundColor Red
            $failed = $true
        }
    }
}
if ($failed) {
    $command = if ($plan.Editorial) { 'REPARAR.bat -InstallEditorial' } else { 'REPARAR.bat' }
    Write-Host "Ejecuta $command para recuperar los componentes pendientes." -ForegroundColor Red
    exit 1
}
