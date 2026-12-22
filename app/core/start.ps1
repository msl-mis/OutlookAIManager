param([switch]$Once,[switch]$Probe,[ValidatePattern('^[0-9a-f]{32}$')][string]$TrayId,[int]$Owner=0)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'input.ps1')
. (Join-Path $PSScriptRoot 'actions.ps1')
. (Join-Path $PSScriptRoot 'scope.ps1')
$base=Split-Path $PSScriptRoot -Parent
$topDir=Split-Path $base -Parent  # 安裝資料夾（runtime、work、local_ai）
$env:TMP=$env:TEMP=Join-Path $topDir 'work'
$python=Join-Path $topDir 'runtime\python\python.exe'
$db=Join-Path $PSScriptRoot 'progress.json'
$health=Join-Path $PSScriptRoot 'health.json'
$settings=Get-Content (Join-Path $PSScriptRoot 'settings.json') -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String
. (Join-Path $base 'archive\schedule.ps1')
$script:enable6E=!$Probe -and !$Once
$teamMode=$settings.teamMode -eq $true
$script:enable7A=$script:enable6E -and $teamMode -and $settings.learning -and $settings.caseTracking
if($script:enable7A){
    . (Join-Path $base 'cases\bridge.ps1')
    . (Join-Path $base 'analysis\bridge.ps1')
    $script:enable7B=$true
    $script:enable7C=$true
    . (Join-Path $base 'planner\bridge.ps1')
    $script:enable7D=$true
    . (Join-Path $base 'reminders\reminders.ps1')
    $script:enable7E=$true
    . (Join-Path $base 'briefing\bridge.ps1')
    $script:enable7F=$true
    . (Join-Path $base 'briefing\morning.ps1')
    $script:notice7d='7D 等待內部回信'
    $script:caseNotice='7A / 7B / 7C 等待同步'
}
$script:enable6F=$script:enable6E -and (!$teamMode -or $settings.history)
function Test-TrayStop {
    if(!$TrayId){return $false}
    return ((Test-Path -LiteralPath (Join-Path $topDir "work\stop-$TrayId")) -or !$Owner -or !(Get-Process -Id $Owner -ErrorAction SilentlyContinue))
}
function Write-TrayState([string]$msg){
    if(!$TrayId){return}
    $file=Join-Path $PSScriptRoot 'tray-status.txt'
    try{
        $label=if($msg -like '新草稿*'){
            $line="監控中　$(Get-Date -Format HH:mm:ss)　｜　資料夾 $($state.scopeInfo.checked)/$($state.scopeInfo.folders)"
            $line+="
新信 $($state.scopeInfo.processed)　掃描異常 $($state.scopeInfo.failed)　｜　草稿存入 AI秘書"
            if($script:enable7A){
                $line+="
$script:briefStatus　"+($script:notice7e -replace '^7E ','')
                $line+="
"+($script:notice7d -replace '^7D ','')
            }else{$line+="
案件追蹤及早報未啟用"}
            $line
        }else{$msg}
        [IO.File]::WriteAllText("$file.tmp",$label)
        [IO.File]::Move("$file.tmp",$file,$true)
    }catch{}
}
function Start-Scan {
    $script:step='桌面連線'
    $sid=(Get-Process -Id $PID).SessionId
    if(!(Get-Process -Name OUTLOOK -ErrorAction SilentlyContinue|Where-Object SessionId -eq $sid)){return '等待同一桌面的 Classic Outlook，請開啟並登入'}
    $app=New-Object -ComObject Outlook.Application
    $script:ctx=$app.Session
    $script:inbox=$ctx.GetDefaultFolder(6)
    $script:sent=$ctx.GetDefaultFolder(5)
    $script:drafts=$ctx.GetDefaultFolder(16)
    $script:step='帳戶核對'
    if($teamMode -and !$settings.store -and !$Probe -and !(Test-Path -LiteralPath $db)){
        if(!$inbox.StoreID -or $sent.StoreID -ne $inbox.StoreID -or $drafts.StoreID -ne $inbox.StoreID){throw 'Missing store'}
        $settings.store=Get-Key $inbox.StoreID
        $state.store=$settings.store
        $path=Join-Path $PSScriptRoot 'settings.json'
        [IO.File]::WriteAllText("$path.tmp",($settings|ConvertTo-Json -Depth 5))
        [IO.File]::Move("$path.tmp",$path,$true)
        Save-Progress
    }
    if((Get-Key $inbox.StoreID) -ne $settings.store -or $sent.StoreID -ne $inbox.StoreID -or $drafts.StoreID -ne $inbox.StoreID){throw 'Store mismatch'}
    $script:own=@()
    foreach($a in $ctx.Accounts){
        if($a.DeliveryStore.StoreID -eq $inbox.StoreID -and $a.SmtpAddress -match '@'){$script:own+=([string]$a.SmtpAddress).ToLowerInvariant()}
    }
    if(!$own.Count){throw 'No account'}
    if($Probe){return '連線成功，未寫入 Outlook'}
    $script:step='核對 AI秘書 資料夾'
    $script:aiDrafts=Resolve-AiDestination
    $script:step='使用中信箱業務資料夾掃描'
    $now=Get-Date
    if($script:enable7B){Confirm-Sent}
    Scan-BusinessFolders $now
    $script:step='重試暫時失敗的郵件'
    Retry-Pending $now
    if($script:enable6E){
        $script:step='核對已移走的郵件標籤'
        try{Update-MovedLabels (Get-Date)}catch{}
    }
    $script:step='核對本人寄件'
    if(!$script:enable7B -and (!$teamMode -or $settings.learning)){Confirm-Sent}
    try{Update-RuleLearning}catch{}
    if($script:enable6E){
        $script:step='6E 建稿核對'
        Complete-SmartDrafts
    }
    if($script:enable7A){Sync-CaseLedger}
    if($script:enable7D){Complete-Review7D}
    if($script:enable7E){
        $offline7=$false
        try{$offline7=[bool]$ctx.Offline}catch{}
        Update-Reminders7E $now $offline7
    }
    $state.last=$now.ToString('s')
    Save-Progress
    if(!$teamMode -or $settings.learning){Update-Learning}
    if($script:enable7F){Update-Daily7F;Update-MorningBrief}
    $num=@($state.records.Values | ForEach-Object {$_.actions} | Where-Object {$_.phase -eq 'verified' -and !$_.discarded}).Count
    $issue=@($state.records.Values | Where-Object status -in @('準備','需核對','歸檔前核對','歸檔需核對')).Count
    $rfqCount=@($state.records.Values | Where-Object rfqStatus -eq '已整理').Count
    $rfqFailed=@($state.records.Values | Where-Object rfqStatus -like '*失敗').Count
    $techCount=@($state.records.Values|Where-Object techStatus -eq '已擷取').Count
    $techCheck=@($state.records.Values|Where-Object techStatus -in @('待核對','解析失敗')).Count
    $ocrCount=@($state.records.Values|Where-Object ocrPages -gt 0).Count
    $smartWaiting=@($state.records.Values|Where-Object status -eq '6E待建稿').Count
    $retryWaiting=@($state.records.Values|Where-Object status -eq '待重試').Count
    $smartBuilt=@($state.records.Values|Where-Object smartBuilt -eq $true).Count
    $v=$state.scopeInfo
    return "新草稿 → AI秘書 ｜ 業務資料夾 $($v.checked)/$($v.folders) ｜ 本輪新信 $($v.processed) ｜ 掃描異常 $($v.failed) ｜ 已核對草稿 $num ｜ 需核對 $issue ｜ 待重試 $retryWaiting ｜ 本機摘要 $rfqCount 份，異常 $rfqFailed ｜ 6B 已擷取 $techCount 封，需核對 $techCheck 封 ｜ 6C OCR $ocrCount 封 ｜ 6E 待建稿 $smartWaiting，已建雙稿 $smartBuilt ｜ $script:briefStatus　$script:notice7e　$script:notice7f　$script:caseNotice $script:notice7d"
}
$guard=$null
if(!$Probe){
    try{
        $guard=[IO.File]::Open((Join-Path $base 'habits\session.lock'),[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::ReadWrite)
        $guard.Lock(0,1)
    }catch{Write-Host '已有監控執行，請先在原視窗按 Q 停止。';exit 2}
}
try{
    if(Test-Path $db){
        $state=Get-Content $db -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String
        if($state.store -ne $settings.store){throw 'Store'}
        if($script:enable7C -and $null -eq $state.caseTotals.unknown){
            foreach($row7 in $state.records.Values){$row7.caseIndexed=$false;break}
            $script:caseNotice='7C 等待首次同步'
        }elseif($script:enable7A -and $state.caseTotals){
            $script:caseNotice="7A 案件 $($state.caseTotals.A)　回信關聯 $($state.caseTotals.D)　7B 待覆核 $([int]$state.caseTotals.review)　7C 待核對項目 $([int]$state.caseTotals.gaps)　原信待核對 $([int]$state.caseTotals.unknown)"
        }
    }else{
        $time=(Get-Date).ToString('s')
        $state=@{start=$time;last=$time;store=$settings.store;records=@{}}
        if(!$Probe -and $settings.store){Save-Progress}
    }
    if($script:enable6F){Write-Host '6F 歷史比對已啟用，近一年詢價唯讀分批回查。'}
    if($script:enable6E){Write-Host '6E 詢價雙草稿已啟用，客戶回覆與工程轉發存入 AI秘書，由您自行寄出。'}
    Write-Host '6D 本機規格核對已啟用，低負載背景分析，結果待確認。'
    Write-Host '6C 離線 OCR 已啟用（圖片及掃描 PDF），辨識結果待確認。'
    Write-Host '6B 技術附件解析已啟用（PDF、XLSX、DOCX）。僅限本機。'
    Write-Host '6A 詢價文字解析已啟用，摘要僅存本機，不改寫草稿。'
    Write-Host '客戶回覆自動帶入副本，回覆與轉發核對原信附件。'
    Write-Host 'Outlook 新草稿存放在 AI秘書（依個人選項）。品保轉發預填人員待確認。只建立草稿，請本人核對並寄出。請從通知區域結束。'
    if(!$Probe -and !$Once -and (Get-Command Invoke-ToneFirstRun -ErrorAction SilentlyContinue)){try{Invoke-ToneFirstRun $topDir}catch{}}
    $stop=$false
    do{
        if(Test-TrayStop){break}
        try{
            $message=Start-Scan
            if(!$Probe -and !$Once -and $message -like '新草稿*'){
                try{
                    $risk=Start-RiskWorker
                    $message+=" ｜ 6D $risk"
                    if(@($state.records.Values|Where-Object riskIssue -eq $true).Count){$message+='，部分排程失敗'}
                }catch{$message+=' ｜ 6D 排程待核對'}
                if($script:enable6F){
                    try{$message+=" ｜ 6F $(Start-HistoryScan $script:historyTree (Get-Date))"}
                    catch{$message+=' ｜ 6F 啟動待核對'}
                }
            }
        }catch{
            $err=$_.Exception.GetBaseException().HResult.ToString('X8')
            $line=$_.InvocationInfo.ScriptLineNumber
            $message="無法完成 $step L$line (0x$err)"
            if($err -in '80070005','80040102'){$stop=$true}
        }
        if($script:enable7E -and $message -notlike '新草稿*'){
            Close-Reminder7E
            $script:next7e=$null
        }
        Write-TrayState $message
        Write-Host (Get-Date -Format HH:mm:ss) $message
        if(!$Probe){@{at=(Get-Date).ToString('s');status=$message;learningDay=$state.learningDay;scope=$state.scopeInfo;activated=$state.scopeStart}|ConvertTo-Json|Set-Content $health -Encoding utf8}
        if($Once -or $Probe -or $stop){break}
        for($i=0;$i -lt 50;$i++){
            if(Test-TrayStop){$stop=$true;break}
            if(!$TrayId -and ![Console]::IsInputRedirected -and [Console]::KeyAvailable -and [Console]::ReadKey($true).Key -eq 'Q'){$stop=$true;break}
            if($script:bell7e){try{[Windows.Forms.Application]::DoEvents()}catch{}}
            # 兩輪掃描之間也檢查有沒有信被移走，標籤才會很快消失（函式自己控制間隔）
            if($script:enable6E -and $message -like '新草稿*'){try{Update-MovedLabels (Get-Date)}catch{}}
            Start-Sleep -Milliseconds 300
        }
    }until($stop)
}finally{if($script:enable7E){Close-Reminder7E};if($guard){$guard.Dispose()}}