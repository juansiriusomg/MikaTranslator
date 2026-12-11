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
    return [ordered]@{
        translation = @{
            Name = 'Hy-MT3-1.8B-Q4_K_M.gguf'
            BaseUrl = 'https://huggingface.co/tencent/Hy-MT3-1.8B-GGUF/resolve/02969629feae5b30a9c084179517a5de188f8862'
            Hash = 'bae6e591103654ff43ef0de7d1492f6e6df1f955505f6bb2cc52e86fc399a942'
        }
        japanese = @{
            Name = 'plamo-3-translate-2b-Q4_K_M.gguf'
            BaseUrl = 'https://huggingface.co/pfnet/plamo-3-translate-2b-GGUF/resolve/784723518cc5a92bdca184a79b4b9934c9543b2d'
            Hash = '1ffd9073afcc70e35ccc942428aa2b73d7aa2b9ea779bf504b775369e0276c13'
        }
        reviewer = @{
            Name = 'Qwen3.5-2B-Q4_K_M.gguf'
            BaseUrl = 'https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae'
            Hash = 'aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223'
        }
    }
}
