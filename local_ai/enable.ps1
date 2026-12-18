param([switch]$Probe,[string]$Job,[switch]$Rebuild)
# 安裝程式的「AI 語氣回信」那一頁在背後呼叫這支（沒有視窗）。只讀 Outlook，不寄信、不改信。
#   -Probe        讀 Outlook，回報建議的名字、簽名、記憶體與磁碟
#   -Rebuild      已啟用時重新整理語氣範例（更新版本後用），不改名字與簽名
#   -Job <json>   依安裝頁面填的資料：複製並核對 AI 模型 → 建立語氣範例 → 啟用
# 每行輸出一則「種類|數值|上限|文字」給安裝程式顯示：PROBE、PROG、DONE、FAIL。
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
function Say($kind,$text,$value=0,$max=0){[Console]::Out.WriteLine("$kind|$value|$max|$text");[Console]::Out.Flush()}
$base=Split-Path $PSScriptRoot -Parent
$python=Join-Path $base 'runtime\python\python.exe'
$env:TMP=$env:TEMP=Join-Path $base 'work'
try{
    . (Join-Path $PSScriptRoot 'tone\tone.ps1')
    $cfg=Get-ToneConfig
    $serverPath=if([IO.Path]::IsPathRooted($cfg.server)){$cfg.server}else{Join-Path $base $cfg.server}
    $modelPath=if([IO.Path]::IsPathRooted($cfg.model)){$cfg.model}else{Join-Path $base $cfg.model}
    $hasPack=(Test-Path -LiteralPath $serverPath) -and (Test-Path -LiteralPath $modelPath)
    try{
        $app=New-Object -ComObject Outlook.Application
        $ns=$app.Session
        $sent=$ns.GetDefaultFolder(5)
        $inbox=$ns.GetDefaultFolder(6)
        $script:own=@(foreach($a in $ns.Accounts){if($a.DeliveryStore.StoreID -eq $inbox.StoreID -and $a.SmtpAddress -match '@'){([string]$a.SmtpAddress).ToLowerInvariant()}})
    }catch{throw '讀不到 Outlook。請先開啟並登入 Classic Outlook，再按一次。'}

    if($Probe){
        # 名字：Exchange 顯示名稱 → 簽名檔裡的名字 → Windows 帳戶全名 → Outlook 目前使用者；含 @ 的不用。
        $exName='';$winName='';$curName='';$sigName='';$guess=@()
        try{$exName=[string]$ns.CurrentUser.AddressEntry.GetExchangeUser().Name}catch{}
        try{$winName=[string](Get-CimInstance Win32_UserAccount -Filter "Name='$env:USERNAME' AND Domain='$env:USERDOMAIN'").FullName}catch{}
        try{$curName=[string]$ns.CurrentUser.Name}catch{}
        try{
            $bodies=@();$list=$sent.Items;$list.Sort('[SentOn]',$true)
            foreach($m in $list){
                if($bodies.Count -ge 30){break}
                try{if($m.Class -eq 43 -and $m.MessageClass -eq 'IPM.Note' -and $m.Sensitivity -eq 0 -and $m.Permission -eq 0){$bodies+=[string]$m.Body}}catch{}
            }
            $sg=Invoke-TonePython 'signature' $bodies
            $guess=@($sg.markers);$sigName=[string]$sg.name
        }catch{}
        $name=@(@($exName,$sigName,$winName,$curName)|Where-Object{$_ -and $_ -notmatch '@'})[0]
        $old=if(Test-Path -LiteralPath $script:toneUser){Get-Content -LiteralPath $script:toneUser -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable}else{@{}}
        if($old.ownerName){$name=$old.ownerName}
        $markers=if($old.signatureMarkers){@($old.signatureMarkers)}else{@(@($guess)+@($name)|Where-Object{$_}|Select-Object -Unique)}
        $info=@{name=[string]$name;markers=@($markers);
            ram=[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1);
            free=[math]::Round((Get-PSDrive -Name ($base.Substring(0,1))).Free/1GB,1);
            hasPack=$hasPack;months=[int]$cfg.poolMonths;scanMax=[int]$cfg.poolScanMax;minFree=[int]$cfg.minFreeGB}
        Say 'PROBE' (ConvertTo-Json -InputObject $info -Compress)
        exit 0
    }

    # 找了多少信：寄件備份幾封、其他資料夾幾封，整理出幾則範例
    function Get-Summary($pool){
        $n=@($pool.items).Count
        $where=if($null -ne $pool.fromOther){"（寄件備份 $($pool.fromSent) 封，其他資料夾 $($pool.fromOther) 封）"}else{''}
        return "讀了你寄出的 $($pool.read) 封信$where，整理出 $n 則語氣範例。"
    }
    if($Rebuild){
        $u=if(Test-Path -LiteralPath $script:toneUser){Get-Content -LiteralPath $script:toneUser -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable}else{@{}}
        if(!$u.enabled){Say 'DONE' 'AI 語氣回信沒有啟用，不需要重新整理。';exit 0}
        $c=Get-ToneConfig;$max=[int]$c.poolKeep
        $pool=Update-TonePool $c -Force -Progress {param($read,$kept)Say 'PROG' "正在重新整理語氣範例：已讀 $read 封，收到 $kept 則" ([math]::Min($kept,$max)) $max}
        Say 'DONE' ("語氣範例已重新整理：" + (Get-Summary $pool)) @($pool.items).Count @($pool.items).Count
        exit 0
    }

    $j=Get-Content -LiteralPath $Job -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable
    $name=([string]$j.name).Trim()
    if(!$name){throw '請填你的名字。'}
    $sig=@($j.markers|ForEach-Object{([string]$_).Trim()}|Where-Object{$_})

    # 1. AI 模型：照 SHA256SUMS.txt 複製到 local_ai，邊複製邊回報；雜湊不符就不啟用。
    if(!$hasPack){
        $source=[string]$j.pack
        $sums=Join-Path $source 'SHA256SUMS.txt'
        if(!$source -or !(Test-Path -LiteralPath $sums)){throw '找不到 AI Model 資料夾（裡面要有 SHA256SUMS.txt）。'}
        $lines=@(Get-Content -LiteralPath $sums -Encoding utf8|Where-Object{$_ -match '^[0-9a-fA-F]{64}\s+\S'})
        $files=foreach($l in $lines){$h,$rel=$l -split '\s+',2;@{hash=$h.ToUpperInvariant();rel=$rel;len=(Get-Item -LiteralPath (Join-Path $source $rel)).Length}}
        $need=($files|Measure-Object -Property len -Sum).Sum
        $free=(Get-PSDrive -Name ($base.Substring(0,1))).Free
        if($free -lt $need+1GB){throw "磁碟空間不足，需要約 $([math]::Ceiling($need/1GB)+1) GB。"}
        $done=0L;$mb=[math]::Max(1,[int]($need/1MB));$buf=New-Object byte[] (4MB)
        foreach($f in $files){
            $to=Join-Path $PSScriptRoot $f.rel
            New-Item -ItemType Directory -Force -Path (Split-Path $to -Parent)|Out-Null
            $in=[IO.File]::OpenRead((Join-Path $source $f.rel));$out=[IO.File]::Create("$to.part")
            try{
                $last=0L
                while(($n=$in.Read($buf,0,$buf.Length)) -gt 0){
                    $out.Write($buf,0,$n);$done+=$n
                    if($done-$last -ge 64MB){$last=$done;Say 'PROG' ("正在複製 AI 模型…{0:N1} / {1:N1} GB" -f ($done/1GB),($need/1GB)) ([int]($done/1MB)) $mb}
                }
            }finally{$in.Dispose();$out.Dispose()}
            if((Get-FileHash -LiteralPath "$to.part" -Algorithm SHA256).Hash -ne $f.hash){Remove-Item -LiteralPath "$to.part" -Force;throw "AI 模型檔案不完整：$($f.rel)"}
            Move-Item -LiteralPath "$to.part" -Destination $to -Force
        }
        Say 'PROG' '已複製並核對 AI 模型。' $mb $mb
    }

    # 2. 先存名字與簽名（未啟用），建好範例才啟用；背景的秘書在這之前一律用範本。
    $user=@{enabled=$false;ownerName=$name;signatureMarkers=$sig;consent=(Get-Date).ToString('s');lowMemoryAck=[bool]$j.lowRamAck}
    function Save-User($u){[IO.File]::WriteAllText("$($script:toneUser).tmp",(ConvertTo-Json -InputObject $u -Depth 4),[Text.UTF8Encoding]::new($false));[IO.File]::Move("$($script:toneUser).tmp",$script:toneUser,$true)}
    Save-User $user
    try{
        $c=Get-ToneConfig
        $max=[int]$c.poolKeep
        $pool=Update-TonePool $c -Force -Progress {param($read,$kept)Say 'PROG' "正在讀寄件備份：已讀 $read 封，收到 $kept 則語氣範例" ([math]::Min($kept,$max)) $max}
        $n=@($pool.items).Count
        if($n -lt 10){throw "只找到 $n 則可用的語氣範例，太少了，AI 寫不像你。功能先不啟用。"}
        $user.enabled=$true
        Save-User $user
    }catch{
        Remove-Item -LiteralPath $script:toneUser -Force -ErrorAction SilentlyContinue
        Remove-TonePool
        throw
    }
    [IO.File]::WriteAllText((Join-Path $script:toneDir 'asked.txt'),(Get-Date).ToString('s'))
    Say 'DONE' ("完成：" + (Get-Summary $pool) + "之後每天只補新寄出的信。") $n $n
    exit 0
}catch{
    try{"$(Get-Date -Format s)`n$($_|Out-String)"|Out-File -LiteralPath (Join-Path $base 'work\AI語氣回信設定-錯誤.txt') -Append -Encoding utf8}catch{}
    Say 'FAIL' ($_.Exception.Message -replace '[\r\n|]+',' ')
    exit 1
}
