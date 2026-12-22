param([switch]$Remove,[string]$PackSource)  # PackSource：安裝程式找到的 AI 模型
# AI 語氣回信（選用）的第一次設定、重建範例與關閉。只讀 Outlook，不寄信、不改信。
# 寫入：local_ai\tone\user.json（名字、簽名、啟用）、local_ai\tone\pool.bin（加密範例）、local_ai\bin 與 local_ai\models（AI 模型）。
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
# 啟動檔用的黑色主控台視窗：一開始就藏起來；出錯時再叫出來，讓錯誤看得到。
Add-Type -Namespace ToneUi -Name Console -MemberDefinition '[DllImport("kernel32.dll")] public static extern System.IntPtr GetConsoleWindow(); [DllImport("user32.dll")] public static extern bool ShowWindow(System.IntPtr h,int c);'
$null=[ToneUi.Console]::ShowWindow([ToneUi.Console]::GetConsoleWindow(),0)
# 任何沒接住的錯誤：寫進 work\AI語氣回信設定-錯誤.txt，並跳出訊息，不會一閃就消失。
trap{
    try{$null=[ToneUi.Console]::ShowWindow([ToneUi.Console]::GetConsoleWindow(),5)}catch{}
    $log=Join-Path (Split-Path $PSScriptRoot -Parent) 'work\AI語氣回信設定-錯誤.txt'
    try{if($splash){$splash.Close()}}catch{}
    try{"$(Get-Date -Format s)`n$($_|Out-String)`n$($_.ScriptStackTrace)"|Out-File -LiteralPath $log -Append -Encoding utf8}catch{}
    [Windows.Forms.MessageBox]::Show("設定畫面發生錯誤：`n$($_.Exception.Message)`n`n詳細內容已存到：`n$log",'AI 語氣回信')|Out-Null
    exit 1
}
$base=Split-Path $PSScriptRoot -Parent
$launchLog=Join-Path $base 'work\AI語氣回信設定-紀錄.txt'
function Write-LaunchLog($text){try{"$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $text"|Out-File -LiteralPath $launchLog -Append -Encoding utf8}catch{}}
Write-LaunchLog '啟動'
# 讀 Outlook 要幾秒，先顯示「準備中」，免得以為沒開。
$splash=New-Object Windows.Forms.Form -Property @{Text='AI 語氣回信（選用）';Width=360;Height=110;StartPosition='CenterScreen';FormBorderStyle='FixedDialog';ControlBox=$false;TopMost=$true;ShowInTaskbar=$true}
$splash.Controls.Add((New-Object Windows.Forms.Label -Property @{Text='正在讀取 Outlook，請稍候…';Left=20;Top=24;Width=320;Height=30;Font=(New-Object Drawing.Font('Microsoft JhengHei UI',11))}))
$splash.Show();$splash.Activate();[Windows.Forms.Application]::DoEvents()
$python=Join-Path $base 'runtime\python\python.exe'
$env:TMP=$env:TEMP=Join-Path $base 'work'
. (Join-Path $PSScriptRoot 'tone\tone.ps1')
$userPath=$script:toneUser
function Save-ToneUser($data){
    [IO.File]::WriteAllText("$userPath.tmp",(ConvertTo-Json -InputObject $data -Depth 4),[Text.UTF8Encoding]::new($false))
    [IO.File]::Move("$userPath.tmp",$userPath,$true)
}
function Disable-Tone {
    if(Test-Path -LiteralPath $userPath){Remove-Item -LiteralPath $userPath -Force}
    Remove-TonePool
}
if($Remove){Disable-Tone;exit 0}

$cfg=Get-ToneConfig
$serverPath=Join-Path $base $cfg.server
$modelPath=Join-Path $base $cfg.model
if([IO.Path]::IsPathRooted($cfg.server)){$serverPath=$cfg.server}
if([IO.Path]::IsPathRooted($cfg.model)){$modelPath=$cfg.model}
$ramGB=[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)
$freeGB=[math]::Round((Get-PSDrive -Name ($base.Substring(0,1))).Free/1GB,1)
$hasPack=(Test-Path -LiteralPath $serverPath) -and (Test-Path -LiteralPath $modelPath)

# Outlook：預設信箱的寄件備份
try{
    $app=New-Object -ComObject Outlook.Application
    $ns=$app.Session
    $sent=$ns.GetDefaultFolder(5)
    $inbox=$ns.GetDefaultFolder(6)
    $script:own=@(foreach($a in $ns.Accounts){if($a.DeliveryStore.StoreID -eq $inbox.StoreID -and $a.SmtpAddress -match '@'){([string]$a.SmtpAddress).ToLowerInvariant()}})
    # 名字：Exchange 顯示名稱 → 簽名檔裡的名字 → Windows 帳戶全名 → Outlook 目前使用者；含 @ 的（電子郵件）不用。
    $exName='';$winName='';$curName=''
    try{$exName=[string]$ns.CurrentUser.AddressEntry.GetExchangeUser().Name}catch{}
    try{$winName=[string](Get-CimInstance Win32_UserAccount -Filter "Name='$env:USERNAME' AND Domain='$env:USERDOMAIN'").FullName}catch{}
    try{$curName=[string]$ns.CurrentUser.Name}catch{}
}catch{
    $splash.Close();Write-LaunchLog "Outlook 連線失敗：$($_.Exception.Message)"
    $admin=([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    $msg=if($admin){'請不要用「以系統管理員身分執行」開這個設定。系統管理員身分讀不到一般身分開著的 Outlook。請直接雙擊 AI語氣回信設定.cmd。'}else{'請先開啟並登入 Classic Outlook，再執行一次。'}
    [Windows.Forms.MessageBox]::Show($msg,'AI 語氣回信')|Out-Null
    exit 0
}
$guess=@()
try{
    $bodies=@();$list=$sent.Items;$list.Sort('[SentOn]',$true)
    foreach($m in $list){
        if($bodies.Count -ge 30){break}
        try{if($m.Class -eq 43 -and $m.MessageClass -eq 'IPM.Note' -and $m.Sensitivity -eq 0 -and $m.Permission -eq 0){$bodies+=[string]$m.Body}}catch{}
    }
    $sg=Invoke-TonePython 'signature' $bodies
    $guess=@($sg.markers)
    $sigName=[string]$sg.name
}catch{$sigName=''}
$displayName=@(@($exName,$sigName,$winName,$curName)|Where-Object{$_ -and $_ -notmatch '@'})[0]
$old=if(Test-Path -LiteralPath $userPath){Get-Content -LiteralPath $userPath -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable}else{@{}}
$nameText=if($old.ownerName){$old.ownerName}else{$displayName}
$markers=if($old.signatureMarkers){@($old.signatureMarkers)}else{@($guess)+@($displayName)|Where-Object{$_}|Select-Object -Unique}

# 畫面
$font=New-Object Drawing.Font('Microsoft JhengHei UI',10)
$form=New-Object Windows.Forms.Form -Property @{Text='AI 語氣回信（選用）';Width=640;Height=640;StartPosition='CenterScreen';Font=$font;FormBorderStyle='FixedDialog';MaximizeBox=$false}
$y=12
function Add-Label($text,$h=40,$color=$null){
    $l=New-Object Windows.Forms.Label -Property @{Text=$text;Left=16;Top=$script:y;Width=590;Height=$h}
    if($color){$l.ForeColor=$color}
    $form.Controls.Add($l);$script:y+=$h+4;return $l
}
Add-Label ("AI 會用你自己寄出的信學你的語氣，再把一般回覆草稿改寫得像你寫的。草稿一樣放在「AI秘書」，由你核對後手動寄出。`n" +
           "全部在這台電腦上執行，不連網、不上傳。語氣範例用你的 Windows 帳戶加密，只有你能讀。") 60|Out-Null
Add-Label "這台電腦：記憶體 $ramGB GB，磁碟剩餘 $freeGB GB。" 24|Out-Null
$lowRam=$ramGB -lt 15.5
$ackRam=$null
if($lowRam){
    Add-Label ("記憶體低於 16 GB，仍可自行選擇啟用，但請先知道結果：`n" +
               "・每封回信可能要 30 秒以上；AI 寫信時 Outlook 和 Excel 偶爾會變慢。`n" +
               "・可用記憶體不到 $($cfg.minFreeGB) GB 時，這封信會自動改用原本的範本草稿。") 64 ([Drawing.Color]::DarkRed)|Out-Null
    $ackRam=New-Object Windows.Forms.CheckBox -Property @{Text='我了解，仍要啟用';Left=16;Top=$y;Width=590;Height=26}
    $form.Controls.Add($ackRam);$y+=30
}
$consent=New-Object Windows.Forms.CheckBox -Property @{Text="同意讀取我的寄件備份（最近 $($cfg.poolMonths) 個月、最多 $('{0:N0}' -f [int]$cfg.poolScanMax) 封）來學語氣";Left=16;Top=$y;Width=590;Height=26}
$form.Controls.Add($consent);$y+=32
Add-Label '你的名字（寫進 AI 的提示）' 22|Out-Null
$nameBox=New-Object Windows.Forms.TextBox -Property @{Left=16;Top=$y;Width=590;Text=$nameText};$form.Controls.Add($nameBox);$y+=32
Add-Label '簽名檔從哪一行開始（用逗號分隔，可多個；AI 學語氣時會把這行以下切掉）' 22|Out-Null
$sigBox=New-Object Windows.Forms.TextBox -Property @{Left=16;Top=$y;Width=590;Text=($markers -join ', ')};$form.Controls.Add($sigBox);$y+=32
$packBox=$null
if(!$hasPack){
    Add-Label "AI Model 資料夾（約 4.7 GB，只需複製一次）" 22|Out-Null
    # 預設找 OutlookAIManager\AI Model（舊名 AI加購包 也接受）；config.json 的 packSource 可改成共用資料夾。
    $packDefault=if($PackSource){$PackSource}else{[string]$cfg.packSource}
    # 安裝程式記下的 AI Model 位置
    $remembered=Join-Path $PSScriptRoot 'tone\pack-source.txt'
    if(!$packDefault -and (Test-Path -LiteralPath $remembered)){$packDefault=(Get-Content -LiteralPath $remembered -Raw -Encoding utf8).Trim()}
    if(!$packDefault){$packDefault=if(Test-Path -LiteralPath (Join-Path $base 'AI加購包\SHA256SUMS.txt')){'AI加購包'}else{'AI Model'}}
    if(![IO.Path]::IsPathRooted($packDefault)){$packDefault=Join-Path $base $packDefault}
    $packBox=New-Object Windows.Forms.TextBox -Property @{Left=16;Top=$y;Width=490;Text=$(if(Test-Path -LiteralPath (Join-Path $packDefault 'SHA256SUMS.txt')){$packDefault}else{''})};$form.Controls.Add($packBox)
    $browse=New-Object Windows.Forms.Button -Property @{Text='瀏覽…';Left=512;Top=($y-1);Width=94}
    $browse.Add_Click({$d=New-Object Windows.Forms.FolderBrowserDialog;if($d.ShowDialog() -eq 'OK'){$packBox.Text=$d.SelectedPath}})
    $form.Controls.Add($browse);$y+=34
}
$state=Add-Label '' 24
$state.Font=New-Object Drawing.Font('Microsoft JhengHei UI',10,[Drawing.FontStyle]::Bold)
$status=Add-Label '' 48 ([Drawing.Color]::DarkBlue)
$bar=New-Object Windows.Forms.ProgressBar -Property @{Left=16;Top=$y;Width=590;Height=16};$form.Controls.Add($bar);$y+=28
$ok=New-Object Windows.Forms.Button -Property @{Text='啟用並建立語氣範例';Left=16;Top=$y;Width=190;Height=34}
$test=New-Object Windows.Forms.Button -Property @{Text='試寫一封看看';Left=214;Top=$y;Width=130;Height=34;Enabled=(Test-Path -LiteralPath $script:tonePool)}
$off=New-Object Windows.Forms.Button -Property @{Text='停用 AI 語氣回信';Left=352;Top=$y;Width=150;Height=34;Enabled=(Test-Path -LiteralPath $userPath)}
$close=New-Object Windows.Forms.Button -Property @{Text='關閉視窗';Left=510;Top=$y;Width=96;Height=34}
$form.Controls.AddRange(@($ok,$test,$off,$close))
$form.Height=$y+90
function Set-Status($text){$status.Text=$text;[Windows.Forms.Application]::DoEvents()}
# 畫面上方的狀態列與按鈕文字，跟 user.json／pool.bin 的實際狀態一致。
function Update-State {
    $on=$false;$n=0
    try{if(Test-Path -LiteralPath $userPath){$on=[bool](Get-Content -LiteralPath $userPath -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable).enabled}}catch{}
    $src=''
    if($on){try{$p=Read-TonePool;$n=@($p.items).Count;if($null -ne $p.fromOther){$src="，上次讀了 $($p.read) 封：寄件備份 $($p.fromSent)、其他資料夾 $($p.fromOther)"}}catch{}}
    if($on){
        $state.Text="目前狀態：已啟用（$n 則語氣範例$src）。關掉這個視窗後會繼續使用。";$state.ForeColor=[Drawing.Color]::DarkGreen
        $ok.Text='重新建立語氣範例'
    }else{
        $state.Text='目前狀態：未啟用。回覆草稿用原本的範本。';$state.ForeColor=[Drawing.Color]::DimGray
        $ok.Text='啟用並建立語氣範例'
    }
    $test.Enabled=$on -and $n -gt 0
    $off.Enabled=$on
}
function Set-Busy($busy){foreach($b in @($ok,$test,$off,$close)){$b.Enabled=!$busy};[Windows.Forms.Application]::DoEvents()}

# AI 模型：bin\、models\、SHA256SUMS.txt（每行「雜湊  相對路徑」）。複製後核對，不完整就不啟用。
function Copy-AiPack($source){
    $sums=Join-Path $source 'SHA256SUMS.txt'
    if(!(Test-Path -LiteralPath $sums)){throw 'AI Model 資料夾裡找不到 SHA256SUMS.txt'}
    $lines=@(Get-Content -LiteralPath $sums -Encoding utf8|Where-Object{$_ -match '^[0-9a-fA-F]{64}\s+\S'})
    $need=0;foreach($l in $lines){$need+=(Get-Item -LiteralPath (Join-Path $source ($l -split '\s+',2)[1])).Length}
    $inside=[IO.Path]::GetFullPath($source).StartsWith([IO.Path]::GetFullPath($base)+'\',[StringComparison]::OrdinalIgnoreCase)
    if(!$inside -and $freeGB*1GB -lt $need+1GB){throw "磁碟空間不足，需要約 $([math]::Ceiling($need/1GB)+1) GB"}
    # AI 模型放在 OutlookAIManager 裡面時直接搬過去（同一顆磁碟，瞬間完成），不多佔一份空間。
    $move=$inside
    $job=Start-ThreadJob -ArgumentList $source,$PSScriptRoot,$lines,$move -ScriptBlock{
        param($source,$dest,$lines,$move)
        foreach($l in $lines){
            $hash,$rel=$l -split '\s+',2
            $to=Join-Path $dest $rel
            New-Item -ItemType Directory -Force -Path (Split-Path $to -Parent)|Out-Null
            if($move){Move-Item -LiteralPath (Join-Path $source $rel) -Destination "$to.part" -Force}
            else{Copy-Item -LiteralPath (Join-Path $source $rel) -Destination "$to.part" -Force}
            if((Get-FileHash -LiteralPath "$to.part" -Algorithm SHA256).Hash -ne $hash.ToUpperInvariant()){
                if($move){Move-Item -LiteralPath "$to.part" -Destination (Join-Path $source $rel) -Force}else{Remove-Item -LiteralPath "$to.part" -Force}
                throw "檔案不完整：$rel"}
            Move-Item -LiteralPath "$to.part" -Destination $to -Force
        }
    }
    $t0=Get-Date
    $bar.Style='Marquee'
    # 工作剛建立時是 NotStarted，要等到真正結束（Completed／Failed／Stopped）才收結果。
    while($job.State -in 'NotStarted','Running'){
        Set-Status ("正在複製並核對 AI 模型…已 {0:N0} 秒" -f ((Get-Date)-$t0).TotalSeconds)
        Start-Sleep -Milliseconds 300
    }
    $bar.Style='Blocks'
    try{Receive-Job $job -Wait -ErrorAction Stop|Out-Null}
    finally{Remove-Job $job -Force}
}

$ok.Add_Click({
    try{
        if($lowRam -and !$ackRam.Checked){Set-Status '記憶體低於 16 GB：請先勾選「我了解，仍要啟用」。';return}
        if(!$consent.Checked){Set-Status '請先勾選同意讀取寄件備份。';return}
        $name=$nameBox.Text.Trim()
        if(!$name){Set-Status '請填你的名字。';return}
        $sig=@($sigBox.Text -split '[,，]'|ForEach-Object{$_.Trim()}|Where-Object{$_})
        Set-Busy $true
        if(!$script:hasPack){
            $src=$packBox.Text.Trim()
            if(!$src -or !(Test-Path -LiteralPath $src)){throw '請選擇 AI Model 資料夾。'}
            Copy-AiPack $src
            $script:hasPack=$true
        }
        # 先存名字與簽名（未啟用），建好範例才啟用，背景的秘書在這之前一律用範本。
        Save-ToneUser @{enabled=$false;ownerName=$name;signatureMarkers=$sig;consent=(Get-Date).ToString('s');lowMemoryAck=[bool]($lowRam)}
        $c=Get-ToneConfig
        $bar.Maximum=[int]$c.poolKeep;$bar.Value=0
        $pool=Update-TonePool $c -Force -Progress {param($read,$kept)
            $bar.Value=[math]::Min($kept,$bar.Maximum)
            Set-Status "正在讀寄件備份：已讀 $read 封，收到 $kept 則語氣範例"}
        $n=$pool.items.Count
        if($n -lt 10){throw "只找到 $n 則可用的語氣範例，太少了，AI 寫不像你。功能先不啟用。"}
        Save-ToneUser @{enabled=$true;ownerName=$name;signatureMarkers=$sig;consent=(Get-Date).ToString('s');lowMemoryAck=[bool]($lowRam)}
        $where=if($null -ne $pool.fromOther){"（寄件備份 $($pool.fromSent) 封，其他資料夾 $($pool.fromOther) 封）"}else{''}
        Set-Status "完成：讀了 $($pool.read) 封$where，收到 $n 則語氣範例。之後每天只補新寄出的信。可以按「試寫一封看看」。"
    }catch{
        Set-Status ("沒有啟用：" + $_.Exception.Message)
        if(Test-Path -LiteralPath $userPath){$u=Get-Content -LiteralPath $userPath -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable;if(!$u.enabled){Disable-Tone}}
    }finally{
        Set-Busy $false
        Update-State
    }
})
$test.Add_Click({
    try{
        Set-Busy $true
        Set-Status '正在挑一封收件匣的信，請 AI 試寫回覆（約 20 秒到 2 分鐘）…'
        $pool=Read-TonePool
        $list=$inbox.Items;$list.Sort('[ReceivedTime]',$true)
        $mail=$null
        foreach($m in $list){
            try{if($m.Class -eq 43 -and $m.MessageClass -eq 'IPM.Note' -and $m.Sensitivity -eq 0 -and $m.Permission -eq 0 -and ([string]$m.SenderEmailAddress).ToLowerInvariant() -notin $script:own){$mail=$m;break}}catch{}
        }
        if(!$mail){throw '收件匣裡找不到可以試寫的信'}
        $addr=[string]$mail.SenderEmailAddress
        try{if($mail.SenderEmailType -eq 'EX'){$addr=[string]$mail.Sender.GetExchangeUser().PrimarySmtpAddress}}catch{}
        $job=@{subject=[string]$mail.Subject;name=[string]$mail.SenderName;address=$addr;time=$mail.ReceivedTime.ToString('s');
               conv=[string]$mail.ConversationID;attachments=$mail.Attachments.Count;body=[string]$mail.Body;own=@(Get-ToneOwn);pool=$pool.items}
        $r=Invoke-TonePython 'reply' $job
        if($r.text){
            Set-Status "AI 寫好了（$($r.seconds) 秒）。這只是示範，沒有存進 Outlook。"
            [Windows.Forms.MessageBox]::Show("來信主旨：$($mail.Subject)`n`n——AI 試寫——`n$($r.text)",'試寫結果（未存檔）')|Out-Null
        }else{Set-Status ('這封信 AI 沒有寫：' + $(if($r.skip){$r.skip}else{$r.error}) + '。實際使用時會改用範本草稿。')}
    }catch{Set-Status ('試寫失敗：' + $_.Exception.Message)}
    finally{Set-Busy $false;Update-State}
})
$off.Add_Click({
    if([Windows.Forms.MessageBox]::Show("停用 AI 語氣回信？`n`n停用後回覆草稿改回原本的範本，並刪除從你寄件備份整理出的語氣範例。`nAI 模型檔會留著，之後要再啟用，按「啟用並建立語氣範例」即可。",'停用 AI 語氣回信','YesNo') -ne 'Yes'){return}
    Disable-Tone
    Update-State
    Set-Status '已停用，語氣範例已刪除。回覆草稿會用原本的範本。'
})
$close.Add_Click({$form.Close()})
Update-State
$splash.Close();$splash.Dispose()
$form.Add_Shown({$form.TopMost=$true;$form.Activate();$form.TopMost=$false;Write-LaunchLog '畫面已開啟'})
[void]$form.ShowDialog()
Write-LaunchLog '關閉'
