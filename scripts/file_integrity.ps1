function Get-Sha256 {
    param([string]$File)

    $algorithm = [System.Security.Cryptography.SHA256]::Create()
    try {
        $inputFile = [System.IO.File]::OpenRead($File)
        try {
            $digest = $algorithm.ComputeHash($inputFile)
            return [System.BitConverter]::ToString($digest).Replace('-', '').ToLowerInvariant()
        } finally {
            $inputFile.Dispose()
        }
    } finally {
        $algorithm.Dispose()
    }
}

function Get-StudioModelAssets {
    $lightBase = 'https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae'
    $visualBase = 'https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523'
    return [ordered]@{
        translation = @{
            Name = 'Hy-MT3-1.8B-Q4_K_M.gguf'
            Bytes = 1348432160
            BaseUrl = 'https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/02969629feae5b30a9c084179517a5de188f8862'
            Hash = 'bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942'
        }
        japanese = @{
            Name = 'plamo-3-translate-2b-Q4_K_M.gguf'
            Bytes = 1807203040
            BaseUrl = 'https://huggingface.co/pfnet/plamo-3-translate-2b-GGUF/resolve/784723518cc5a92bdca184a79b4b9934c9543b2d'
            Hash = '1ffd9073afcc70e35ccc942428aa2b73d7aa2b9ea779bf504b775369e0276c13'
        }
        reviewer = @{
            Name = 'Qwen3.5-2B-Q4_K_M.gguf'
            Bytes = 1280835840
            BaseUrl = $lightBase
            Hash = 'aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223'
        }
        lightprojector = @{
            Name = 'Qwen3.5-2B-mmproj-F16.gguf'
            RemoteName = 'mmproj-F16.gguf'
            Bytes = 668227264
            BaseUrl = $lightBase
            Hash = '7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7'
        }
        director = @{
            Name = 'Qwen3.5-4B-Q4_K_M.gguf'
            Bytes = 2740937888L
            BaseUrl = $visualBase
            Hash = '00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4'
        }
        projector = @{
            Name = 'Qwen3.5-4B-mmproj-F16.gguf'
            RemoteName = 'mmproj-F16.gguf'
            Bytes = 672423616
            BaseUrl = $visualBase
            Hash = 'cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864'
        }
    }
}

function Get-StudioModelUrl {
    param([hashtable]$Asset)

    $remote = if ($Asset.RemoteName) { $Asset.RemoteName } else { $Asset.Name }
    return "$($Asset.BaseUrl)/$remote"
}

function Get-StudioInstallPlan {
    param([System.Collections.IDictionary]$Options, [string]$ModelDirectory, [string]$ProfileFile)

    # Only fixed identifiers are read from the profile. All paths, URLs and hashes
    # come from the checked-in manifest, including the paired visual projector.
    $assets = Get-StudioModelAssets
    $components = [ordered]@{
        japanese = 'InstallJapaneseTranslator'
        reviewer = 'InstallReviewer'
        lightprojector = 'InstallEditorial'
        director = 'InstallVisualDirector'
        projector = 'InstallVisualDirector'
        ctd = 'InstallComicTextDetector'
        lama = 'InstallLama'
    }
    if ($Options['Minimal'] -and $Options['InstallEditorial']) {
        throw 'Elige -Minimal o -InstallEditorial.'
    }
    $requested = @($components.Keys | Where-Object { $Options[$components[$_]] })
    $selected = @('translation')
    $saved = @()
    if ($Options['Repair'] -and -not $Options['Minimal'] -and -not $Options['InstallEditorial'] -and
            (Test-Path -LiteralPath $ProfileFile -PathType Leaf)) {
        $saved = @(Get-Content -LiteralPath $ProfileFile -Encoding ASCII)
        if ($saved -notcontains 'translation' -or @($saved | Where-Object {
            $_ -ne 'translation' -and -not $components.Contains($_)
        }).Count) {
            throw 'Perfil de instalacion invalido. Usa INSTALAR.bat o INSTALAR.bat -Minimal para regenerarlo.'
        }
    }
    # A pre-profile installation may intentionally contain only Hy-MT3.
    # Repair existing resources without upgrading such an installation implicitly.
    $legacy = $Options['Repair'] -and (Test-Path -LiteralPath (Join-Path $ModelDirectory $assets.translation.Name) -PathType Leaf)
    $automatic = $Options['InstallEditorial'] -or (-not $legacy -and -not $Options['Minimal'] -and -not $requested.Count -and -not $saved.Count)
    foreach ($key in $components.Keys) {
        $installed = $false
        if ($Options['Repair'] -and -not $Options['Minimal']) {
            $relative = switch ($key) {
                'ctd' { 'inpaint\comictextdetector.pt.onnx' }
                'lama' { 'inpaint\lama_fp32.onnx' }
                default { $assets[$key].Name }
            }
            $installed = Test-Path -LiteralPath (Join-Path $ModelDirectory $relative) -PathType Leaf
        }
        if ($automatic -or $key -in $requested -or $key -in $saved -or $installed) {
            $selected += $key
        }
    }
    if ('director' -in $selected -or 'projector' -in $selected) {
        $selected = @($selected | Where-Object { $_ -notin @('director', 'projector') }) + @('director', 'projector')
    }
    if ('lightprojector' -in $selected -and 'reviewer' -notin $selected) {
        $selected += 'reviewer'
    }
    if ($Options['Repair'] -and 'reviewer' -in $selected -and 'director' -in $selected -and
            'lightprojector' -notin $selected) {
        $selected += 'lightprojector'
    }
    $models = @($assets.Keys | Where-Object { $_ -in $selected })
    $inpaint = @()
    if ('ctd' -in $selected) { $inpaint += '--comic-text-detector' }
    if ('lama' -in $selected) { $inpaint += '--lama' }
    return [pscustomobject]@{
        Editorial = ($selected.Count -eq $components.Count + 1)
        Components = $selected
        Models = $models
        ModelBytes = ($models | ForEach-Object { $assets[$_].Bytes } | Measure-Object -Sum).Sum
        Inpaint = $inpaint
    }
}
