param(
    # 任一舊版安裝檔：只取它內嵌 team.zip 裡不進版控的檔案（runtime、ACadSharp.dll、預設 local.json、THIRD-PARTY.txt）
    [string]$BaseSetup=$(@(Get-Item -LiteralPath 'D:\Claude\OutlookAI-base\OutlookAI-Setup-1.2.exe' -ErrorAction SilentlyContinue)+@(Get-ChildItem -LiteralPath 'D:\Claude\Outlook AI 秘書' -Filter *.exe -ErrorAction SilentlyContinue|Sort-Object LastWriteTime -Descending)|Select-Object -First 1 -ExpandProperty FullName),
    [string]$Out='D:\Claude\Outlook AI 秘書',
    [string]$Version=(Get-Content (Join-Path $PSScriptRoot 'version.txt') -Raw).Trim(),
    # 正式發行：把這次產生的 RUN_5.exe／start.ps1 雜湊記進 releases.txt，之後的版本才能從這版就地升級（記完請提交）。
    [switch]$Release
)
# 每次修改都當升級版：先改 installer\version.txt（例如 1.3.1），提交後執行 build.ps1 -Release，提交 releases.txt，打標籤 v<版本> 推上 GitHub。
# 產生安裝檔「Outlook AI 秘書 安裝.exe」（內含 Uninstall.exe）。使用者電腦只放最新版，不留舊版說明或開發用檔案。只用 Windows 內建的 C# 編譯器。
# 程式檔取自這個 git 庫目前的版本（工作目錄需乾淨）。AI 模型不包進安裝檔，請另外放在安裝檔旁的「AI Model」。
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
$repo=Split-Path $PSScriptRoot -Parent
$csc=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$work=Join-Path $repo "work\build-$Version"
Push-Location $repo
try{
    if(git status --porcelain){throw '工作目錄有未提交的變更，請先提交。'}
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
    $stage=Join-Path $work 'stage'
    New-Item -ItemType Directory -Force $stage|Out-Null
    Add-Type -AssemblyName System.IO.Compression,System.IO.Compression.FileSystem

    # 1. 1.2 的 team.zip 當底
    $asm=[Reflection.Assembly]::Load([IO.File]::ReadAllBytes($BaseSetup))
    $base=Join-Path $work 'base.zip'
    $s=$asm.GetManifestResourceStream('team.zip');$f=[IO.File]::Create($base);$s.CopyTo($f);$f.Close();$s.Close()
    [IO.Compression.ZipFile]::ExtractToDirectory($base,$stage)
    # 只留不在版控的檔案，搬到 1.4 的位置；其餘（舊程式檔、舊主程式、舊說明）一律不要。
    $keep=Join-Path $work 'keep'
    New-Item -ItemType Directory -Force $keep,(Join-Path $keep 'app\habits'),(Join-Path $keep 'app\drawings')|Out-Null
    foreach($m in @(@('runtime','runtime'),@('THIRD-PARTY.txt','THIRD-PARTY.txt'),@('phase3\local.json','app\habits\local.json'),@('app\habits\local.json','app\habits\local.json'),@('phase6g\lib','app\drawings\lib'),@('app\drawings\lib','app\drawings\lib'))){
        $from=Join-Path $stage $m[0]
        if(Test-Path -LiteralPath $from){Move-Item -LiteralPath $from (Join-Path $keep $m[1]) -Force}
    }
    foreach($need in 'runtime','THIRD-PARTY.txt','app\habits\local.json','app\drawings\lib\ACadSharp.dll'){if(!(Test-Path -LiteralPath (Join-Path $keep $need))){throw "底版缺少 $need"}}
    Remove-Item $stage -Recurse -Force
    Move-Item $keep $stage
    # 1.2 的 RUN_5.exe 雜湊（1.1／1.2 升級核對用）
    $oldRun5='8D5BACC4B4E9C908993D409C6B5CF1590AAC4BBC24AA104377AE54E0B84FD04B'

    # 2. 蓋上這個庫的程式檔（安裝程式原始碼、說明文件與另行內嵌的檔案除外）
    $skip='^(README\.md|\.gitignore|installer/.*|tests/.*|FolderInit\.ps1|使用說明.*)$'
    foreach($rel in (git -c core.quotepath=false ls-files)){
        if($rel -match $skip){continue}
        $to=Join-Path $stage $rel
        New-Item -ItemType Directory -Force (Split-Path $to)|Out-Null
        Copy-Item -LiteralPath (Join-Path $repo $rel) $to -Force
    }
    Get-ChildItem $stage -Recurse -Directory -Filter __pycache__|Remove-Item -Recurse -Force
    # 舊版說明、更新說明與開發用檔案不放到使用者電腦
    foreach($junk in '使用說明.txt','使用說明-1.*.txt','*版更新說明.txt','run_5.cmd','local_ai\make-pack.ps1','assets\icons\*.png','assets\icons\secretary-tray.ico'){
        Remove-Item (Join-Path $stage $junk) -Force -ErrorAction SilentlyContinue
    }

    # 3. 重新編譯 RUN_5.exe（畫面顯示本版版號）。舊的 RUN_5.exe 雜湊留給升級核對用。
    $sha={param($p)(Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash}
    $csc=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
    $icon=Join-Path $repo 'assets\icons\secretary.ico'
    $nums=($Version.Split('.')+@('0','0','0'))[0..3] -join '.'
    @"
// 由 installer\build.ps1 產生，請勿手改。
using System.Reflection;
[assembly: AssemblyTitle("Outlook AI 秘書")]
[assembly: AssemblyProduct("Outlook AI 秘書")]
[assembly: AssemblyInformationalVersion("$Version")]
[assembly: AssemblyFileVersion("$nums")]
[assembly: AssemblyVersion("$nums")]
internal static class RunVer
{
	public const string Version = "$Version";
}
"@|Set-Content (Join-Path $work 'RunVer.cs') -Encoding utf8
    & $csc /nologo /target:winexe /platform:x64 /codepage:65001 /optimize+ "/win32icon:$icon" "/out:$(Join-Path $stage 'OutlookAISecretary.exe')" /r:System.dll /r:System.Core.dll /r:Microsoft.CSharp.dll /r:System.Windows.Forms.dll /r:System.Drawing.dll /r:System.Web.Extensions.dll `
        (Join-Path $PSScriptRoot 'run5\Tray.cs') (Join-Path $PSScriptRoot 'run5\Desk.cs') (Join-Path $PSScriptRoot 'run5\Rules.cs') (Join-Path $work 'RunVer.cs')
    if($LASTEXITCODE){throw 'RUN_5.exe 編譯失敗'}

    # 4. 版本核對用的雜湊
    $run5=& $sha (Join-Path $stage 'OutlookAISecretary.exe')
    $start=& $sha (Join-Path $stage 'app\core\start.ps1')
    # 之前發行過的版本（releases.txt：每行「版本 RUN_5雜湊 start雜湊」）都可以就地升級
    $relFile=Join-Path $PSScriptRoot 'releases.txt'
    $released=foreach($l in Get-Content $relFile -Encoding utf8|Where-Object{$_ -match '^\S+\s+[0-9A-F]{64}\s+[0-9A-F]{64}'}){$v=$l -split '\s+';"`t`tnew string[] { `"$($v[1])`", `"$($v[2])`" },`n"}
    $released=-join $released
    $changes='新增　AI 語氣回信（選用）：用本人寄出的信學語氣，改寫一般回覆草稿。\n保留　1.2 的案件追蹤、追問與回覆草稿、提醒及早報。\n保留　人工寄出、附件核對及原有設定。'
    @"
// 由 installer\build.ps1 產生，請勿手改。
internal static class Ver
{
	public const string Version = "$Version";
	public const string Changes = "$changes";
	public const string Run5Sha = "$run5";
	public const string StartSha = "$start";
	// 可升級的舊版（RUN_5.exe 與 phase5\start.ps1 的雜湊）：1.1、1.2、沿用舊 RUN_5 的同版、本版
	public static readonly string[][] Upgradable = {
		new string[] { "1B8E53114534D720F233330807F3475CD9FD3133CECA821A31BAFA691CB38178", "0D920BB3BCB59630CDFE5674543B2265D35F5D6914AE0541C4DAECFA46FB7B23" },
		new string[] { "8D5BACC4B4E9C908993D409C6B5CF1590AAC4BBC24AA104377AE54E0B84FD04B", "4B8FE14B1AB21BD4E97B89F936F629014B32E8784520CBF9E6D13AE61AE7B792" },
		new string[] { "$oldRun5", "$start" },
$released		new string[] { "$run5", "$start" }
	};
}
"@|Set-Content (Join-Path $work 'Ver.cs') -Encoding utf8

    # 5. 解除安裝用的程式清單（雜湊相符才刪），含另行內嵌的 FolderInit.ps1 與使用說明
    $guide=Join-Path $repo '使用說明.html'
    $extra=@{'FolderInit.ps1'=(Join-Path $repo 'FolderInit.ps1');'使用說明.html'=$guide}
    $lines=foreach($file in Get-ChildItem $stage -Recurse -File){
        "$((& $sha $file.FullName).ToLowerInvariant()) $([IO.Path]::GetRelativePath($stage,$file.FullName).Replace('\','/'))"
    }
    $lines+=foreach($k in $extra.Keys){"$((& $sha $extra[$k]).ToLowerInvariant()) $k"}
    [IO.File]::WriteAllLines((Join-Path $work 'program.lst'),[string[]]$lines,[Text.UTF8Encoding]::new($false))

    # 6. team.zip
    $zip=Join-Path $work 'team.zip'
    [IO.Compression.ZipFile]::CreateFromDirectory($stage,$zip,[IO.Compression.CompressionLevel]::Optimal,$false)

    # 7. 編譯 Uninstall.exe 與安裝檔
    $refs='/r:System.dll','/r:System.Core.dll','/r:Microsoft.CSharp.dll','/r:System.Windows.Forms.dll','/r:System.Drawing.dll'
    $icon=Join-Path $repo 'assets\icons\secretary.ico'
    & $csc /nologo /target:winexe /platform:x64 /codepage:65001 /optimize+ "/win32icon:$icon" "/out:$work\Uninstall.exe" $refs "/resource:$work\program.lst,program.lst" (Join-Path $PSScriptRoot 'Remove.cs')
    if($LASTEXITCODE){throw 'Uninstall.exe 編譯失敗'}
    New-Item -ItemType Directory -Force $Out|Out-Null
    $exe=Join-Path $Out 'Outlook AI 秘書 安裝.exe'
    & $csc /nologo /target:winexe /platform:x64 /codepage:65001 /optimize+ "/win32icon:$icon" "/out:$exe" $refs '/r:System.Web.Extensions.dll' '/r:System.IO.Compression.dll' '/r:System.IO.Compression.FileSystem.dll' '/r:Microsoft.VisualBasic.dll' `
        "/resource:$zip,team.zip" "/resource:$work\Uninstall.exe,remove" "/resource:$(Join-Path $repo 'FolderInit.ps1'),folder" "/resource:$guide,guide" "/resource:$(Join-Path $PSScriptRoot 'changes.txt'),changes" `
        (Join-Path $PSScriptRoot 'Setup.cs') (Join-Path $PSScriptRoot 'Desk.cs') (Join-Path $work 'Ver.cs')
    if($LASTEXITCODE){throw '安裝檔編譯失敗'}
    "完成：$exe（$([math]::Round((Get-Item $exe).Length/1MB)) MB）"
    "start.ps1 $start"
    if($Release){
        Add-Content -LiteralPath $relFile -Value "$Version $run5 $start" -Encoding utf8
        "已記錄發行版 $Version 的雜湊到 installer\releases.txt，請提交。"
    }else{
        # 測試版也記下來：裝了測試版的電腦，之後的測試版或正式版才能就地更新
        Add-Content -LiteralPath $relFile -Value "$Version-test-$(git rev-parse --short HEAD) $run5 $start" -Encoding utf8
        "已記錄測試版雜湊到 installer\releases.txt，請提交。"
    }
}finally{Pop-Location}
