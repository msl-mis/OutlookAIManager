param(
    [Parameter(Mandatory)][string]$Bin,     # llama.cpp 資料夾（含 llama-server.exe 與 DLL）
    [Parameter(Mandatory)][string]$Model,   # gemma-4-E4B-it-Q4_0.gguf
    [Parameter(Mandatory)][string]$Out      # 輸出的 AI Model資料夾，例如共用資料夾
)
# 做「AI Model」資料夾：bin\、models\、SHA256SUMS.txt。setup.ps1 會照 SHA256SUMS 複製並核對。
$ErrorActionPreference='Stop'
New-Item -ItemType Directory -Force -Path (Join-Path $Out 'bin'),(Join-Path $Out 'models')|Out-Null
Get-ChildItem -LiteralPath $Bin -File|Where-Object{$_.Extension -in '.exe','.dll' -or $_.Name -like 'LICENSE*'}|
    Copy-Item -Destination (Join-Path $Out 'bin') -Force
Copy-Item -LiteralPath $Model -Destination (Join-Path $Out 'models') -Force
$lines=foreach($f in Get-ChildItem -LiteralPath $Out -Recurse -File|Where-Object Name -ne 'SHA256SUMS.txt'){
    $rel=[IO.Path]::GetRelativePath($Out,$f.FullName)
    "$((Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash)  $rel"
}
[IO.File]::WriteAllLines((Join-Path $Out 'SHA256SUMS.txt'),[string[]]$lines,[Text.UTF8Encoding]::new($false))
"完成：$($lines.Count) 個檔案，已寫入 SHA256SUMS.txt"
