param([int]$OwnerId=0,[switch]$TestOnly)
$ErrorActionPreference='Stop'
$base=Split-Path $PSScriptRoot -Parent
$topDir=Split-Path $base -Parent
$python=Join-Path $topDir 'runtime\python\python.exe'
$env:TEMP=$env:TMP=Join-Path $topDir 'work'
. (Join-Path $base 'core\input.ps1')
. (Join-Path $base 'core\scope.ps1')
. (Join-Path $base 'attachments\attachment.ps1')
$tool=Join-Path $PSScriptRoot 'importer.py'
$progressFile=Join-Path $PSScriptRoot 'progress.json'
function Write-HistoryProgress($status){
    $h.status=$status
    $h.at=(Get-Date).ToString('s')
    [IO.File]::WriteAllText("$progressFile.tmp",($h|ConvertTo-Json -Compress -Depth 7))
    [IO.File]::Move("$progressFile.tmp",$progressFile,$true)
}
function Import-HistoryItem($mail,$box,$when){
    if(!$mail -or $mail.Class -ne 43 -or $mail.Parent.EntryID -ne $box.EntryID -or $mail.Parent.StoreID -ne $inbox.StoreID){return $false}
    if($mail.ReceivedTime -lt $from -or $mail.ReceivedTime -gt $until){return $false}
    $address=Get-Smtp $mail
    if(!$address -or $address -in $own -or $address.Split('@')[-1] -in $internalDomains){return $false}
    $title=[string]$mail.Subject
    if($title -match '請勿轉寄|禁止轉發|密件|機密|保密|薪資|薪水|薪酬|履歷|病歷|身分證|匯款|銀行帳戶|payroll|payslip|bank statement|confidential|password|自動回覆|undeliverable'){return $false}
    $row=@{id='archive';time=$mail.ReceivedTime.ToString('s');thread='';subject=$title;sender='';address=$address}
    $item=Get-DecisionInput $mail $row $own
    if($item.blocked -or !$item.direct -or $item.truncated -or $item.origin -ne 'external'){return $false}
    if(($title+"`n"+$item.body) -notmatch '詢價|询价|報價|报价|估價|提供單價|RFQ|quot(?:e|ation)|pricing|price'){return $false}
    $item.thread=[string]$mail.ConversationID
    $OutputEncoding=[Text.UTF8Encoding]::new($false)
    $filtered=($item|ConvertTo-Json -Compress -Depth 4)| & $python -I -B -X utf8 $tool filter
    if($LASTEXITCODE){throw 'Historical classification'}
    $job=$filtered|ConvertFrom-Json -AsHashtable -DateKind String
    if(!$job){return $false}
    if($item.attachments){
        $plan=@{techMode='technical'}
        $entry=@{}
        Add-TechSummary $plan $mail $entry
        $job.evidence=$plan.riskEvidence
        $job.partial=[bool]($job.partial -or $plan.riskPartial -or $entry.techStatus -eq '待核對')
        $h.files+=[int]$entry.techFiles
    }
    $switches=@()
    if($TestOnly){$switches+=@('--mock')}
    $data=@{job=$job;store=$scope.store}
    $result=($data|ConvertTo-Json -Compress -Depth 10)| & $python -I -B -X utf8 $tool save @switches
    if($LASTEXITCODE -or $result -ne 'ok'){throw 'Historical index'}
    $h.indexed++
    if($job.partial){$h.issues++}
    return $true
}
function Get-HistoryTable($box){
    $table=$box.GetTable()
    $table.Columns.RemoveAll()
    $null=$table.Columns.Add('EntryID')
    $null=$table.Columns.Add('ReceivedTime')
    $table.Sort('[ReceivedTime]',$true)
    return $table
}
function Read-HistoryBatch($box,$table){
    $cost=[Diagnostics.Stopwatch]::StartNew()
    $seen=0
    $read=0
    while(!$table.EndOfTable -and $read -lt 20 -and $seen -lt 300 -and $cost.Elapsed.TotalSeconds -lt 7){
        if(!$TestOnly -and $owner.HasExited){return $false}
        $row=$table.GetNextRow()
        $seen++
        $t=$row.Item('ReceivedTime')
        if($t -isnot [datetime]){continue}
        if($t -lt $from){return $true}
        if($t -gt $until){continue}
        $id=[string]$row.Item('EntryID')
        if(!$id){continue}
        $stamp=$t.ToString('o')
        if($h.cursor -and $t -gt [datetime]$h.cursor){continue}
        $finger=Get-Key $id
        if($stamp -eq $h.cursor -and $finger -in $h.same){continue}
        if($stamp -ne $h.cursor){$h.cursor=$stamp;$h.same=@()}
        $read++
        $h.checked++
        $hit=$false
        try{
            $m=$ctx.GetItemFromID($id,$inbox.StoreID)
            if($m -and $m.EntryID -eq $id){$hit=Import-HistoryItem $m $box $t}
        }catch{
            if($_.Exception.GetBaseException().HResult.ToString('X8') -in '80070005','80040102','80010108','800706BA'){throw}
            $h.issues++
        }
        $h.same+=@($finger)
        if($hit){break}
    }
    return [bool]$table.EndOfTable
}
function Test-HistoryBudget{
    $q=Join-Path $base 'jobs\queue'
    if(Test-Path -LiteralPath $q){
        if(Get-ChildItem -LiteralPath $q -Filter '*.json' -File|Where-Object Name -Match '^\d{4}-'|Select-Object -First 1){return $false}
    }
    $result=& $python -I -B -X utf8 $tool check
    return ($LASTEXITCODE -eq 0 -and $result -eq '1')
}
if($TestOnly){return}
if(!$OwnerId){throw 'RUN_5 must start the read-only scan'}
$owner=[Diagnostics.Process]::GetProcessById($OwnerId)
$lock=[IO.File]::Open((Join-Path $PSScriptRoot 'backfill.lock'),'OpenOrCreate','ReadWrite','None')
try{
    $scope=Get-Content (Join-Path $PSScriptRoot 'scope.json') -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String
    $from=[datetime]$scope.since
    $until=[datetime]$scope.until
    if($from -lt $until.AddYears(-1) -or $until -gt (Get-Date) -or $from -ge $until){throw 'History date range'}
    $h=@{store=$scope.store;total=$scope.folders.Count;done=0;indexed=0;checked=0;issues=0;files=0;cursor='';same=@();finished=$false;blocked=$false}
    if(Test-Path -LiteralPath $progressFile){$h=Get-Content -LiteralPath $progressFile -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable -DateKind String}
    if($h.finished -or $h.blocked -or $h.store -ne $scope.store){return}
    Write-HistoryProgress '等候空閒'
    while(!$owner.HasExited -and !(Test-HistoryBudget)){Start-Sleep -Seconds 10}
    if($owner.HasExited){return}
    $app=New-Object -ComObject Outlook.Application
    $ctx=$app.Session
    $inbox=$ctx.GetDefaultFolder(6)
    $sent=$ctx.GetDefaultFolder(5)
    $drafts=$ctx.GetDefaultFolder(16)
    $live=Get-Content (Join-Path $base 'core\progress.json') -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String
    if((Get-Key $inbox.StoreID) -ne $scope.store -or $live.store -ne $scope.store -or !$live.aiDraftFolder){throw 'Mailbox mismatch'}
    $aiDrafts=$ctx.GetFolderFromID($live.aiDraftFolder,$inbox.StoreID)
    if($aiDrafts.Name -ne 'AI秘書'){throw 'Destination changed'}
    $own=@(foreach($a in $ctx.Accounts){if($a.DeliveryStore.StoreID -eq $inbox.StoreID -and $a.SmtpAddress -match '@'){([string]$a.SmtpAddress).ToLowerInvariant()}})
    if(!$own.Count){throw 'Account not found'}
    $internalDomains=@($own|ForEach-Object {$_.Split('@')[-1]})
    $tree=Read-MailTree
    $nodes=@{}
    foreach($box in $tree.boxes){$nodes[(Get-Key $box.EntryID)]=$box}
    $table=$null
    while(!$owner.HasExited -and $h.done -lt $h.total){
        if(!(Test-HistoryBudget)){
            Write-HistoryProgress '等候空閒'
            Start-Sleep -Seconds 12
            continue
        }
        $start=[datetime]::Now
        for($n=0;$n -lt 4 -and $h.done -lt $h.total -and !$owner.HasExited;$n++){
            $box=$nodes[$scope.folders[$h.done]]
            if(!$box -or $box.EntryID -eq $aiDrafts.EntryID -or $box.StoreID -ne $inbox.StoreID){
                $h.issues++;$h.done++;$h.cursor='';$h.same=@();$table=$null;continue
            }
            if(!$table){$table=Get-HistoryTable $box}
            $prior=$h.checked
            if(!(Read-HistoryBatch $box $table)){break}
            $h.done++;$h.cursor='';$h.same=@();$table=$null
            if($h.checked -gt $prior -or ([datetime]::Now-$start).TotalSeconds -gt 3){break}
        }
        Write-HistoryProgress '回查中'
        for($delay=0;$delay -lt 12 -and !$owner.HasExited;$delay++){Start-Sleep -Seconds 1}
    }
    if($h.done -ge $h.total){
        $h.finished=$true
        Write-HistoryProgress '回查結束'
    }else{Write-HistoryProgress '已暫停'}
}catch{
    if($h){
        $h.code=$_.Exception.GetBaseException().HResult.ToString('X8')
        $h.line=$_.InvocationInfo.ScriptLineNumber
        $h.blocked=$h.code -in '80070005','80040102'
        Write-HistoryProgress '回查待核對'
    }
    exit 2
}finally{$lock.Dispose()}
