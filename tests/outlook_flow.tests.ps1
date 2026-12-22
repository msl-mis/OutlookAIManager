# 草稿流程的回歸測試：附件雙向比對、已處理判斷、錯誤分類與重試、雙草稿接續。
# 全部使用假的 Outlook 物件與虛構資料，不會啟動或連線 Outlook，也不會讀寫使用者的 progress.json。
# 執行：runtime\pwsh\pwsh.exe -NoProfile -NonInteractive -File tests\outlook_flow.tests.ps1
$ErrorActionPreference='Stop'
$repo=Split-Path $PSScriptRoot -Parent
$app=Join-Path $repo 'app'
. (Join-Path $app 'core\input.ps1')
. (Join-Path $app 'core\actions.ps1')
. (Join-Path $app 'core\scope.ps1')

# ---------- 假的 Outlook 物件 ----------
class FakeProp { $Value }
class FakeProps {
    [hashtable]$map=@{}
    [object] Find([string]$name,[bool]$custom){ if($this.map.ContainsKey($name)){return $this.map[$name]}; return $null }
    [object] Add([string]$name,[int]$type,[bool]$folder){ $p=[FakeProp]::new(); $this.map[$name]=$p; return $p }
}
class FakeAccessor {
    [hashtable]$props=@{}
    [object] GetProperty([string]$uri){ if($this.props.ContainsKey($uri)){return $this.props[$uri]}; throw 'Property not found' }
}
class FakeAttachment {
    [string]$FileName
    [byte[]]$Data
    [object]$PropertyAccessor=[FakeAccessor]::new()
    [void] SaveAsFile([string]$path){ [IO.File]::WriteAllBytes($path,$this.Data) }
}
class FakeAttachments {
    hidden [Collections.Generic.List[object]]$list=[Collections.Generic.List[object]]::new()
    [int]$Count=0
    [object] Item([int]$i){ return $this.list[$i-1] }
    [object] Add([string]$path,[int]$type){
        $a=[FakeAttachment]::new();$a.FileName=[IO.Path]::GetFileName($path);$a.Data=[IO.File]::ReadAllBytes($path)
        $this.list.Add($a);$this.Count=$this.list.Count;return $a
    }
    [void] Put([string]$name,[string]$text){
        $a=[FakeAttachment]::new();$a.FileName=$name;$a.Data=[Text.Encoding]::UTF8.GetBytes($text)
        $this.list.Add($a);$this.Count=$this.list.Count
    }
}
class FakeItems {
    [Collections.Generic.List[object]]$list=[Collections.Generic.List[object]]::new()
    [bool]$Fail=$false
    [object[]] Restrict([string]$filter){
        if($this.Fail){throw 'Restrict not supported'}
        if($filter -notmatch "^\[(Subject|ConversationTopic)\] = '(.*)'$"){throw 'Bad filter'}
        $field=$Matches[1];$value=$Matches[2].Replace("''","'")
        return @($this.list|Where-Object {[string]$_.$field -ceq $value})
    }
}
class FakeFolder {
    [string]$Name
    [string]$EntryID
    [string]$StoreID='STORE'
    [object]$Items=[FakeItems]::new()
}
class FakeMail {
    [int]$Class=43
    [string]$Subject
    [string]$ConversationID=''
    [string]$ConversationTopic
    [datetime]$ReceivedTime
    [datetime]$CreationTime
    [datetime]$SentOn
    [string]$EntryID
    [string]$SenderEmailAddress
    [int]$BodyFormat=1
    [string]$HTMLBody=''
    [string]$Body=''
    [object]$Parent
    [object]$UserProperties=[FakeProps]::new()
    [object]$PropertyAccessor=[FakeAccessor]::new()
    [object]$Attachments=[FakeAttachments]::new()
}
class FakeSession {
    [hashtable]$items=@{}
    [object] GetItemFromID([string]$id,[string]$store){ return $this.items[$id] }
}

# ---------- 測試工具 ----------
$script:pass=0;$script:fail=0;$script:failed=@()
function Check([string]$name,[scriptblock]$test){
    try{
        $ok=& $test
        if($ok -eq $true){$script:pass++;Write-Host "  通過  $name"}
        else{$script:fail++;$script:failed+=$name;Write-Host "  失敗  $name（結果：$ok）"}
    }catch{$script:fail++;$script:failed+=$name;Write-Host "  失敗  $name（錯誤：$($_.Exception.Message)）"}
}
function Throws([scriptblock]$code,[string]$like='*'){
    try{& $code;return $false}catch{return ($_.Exception.Message -like $like)}
}
$mid='http://schemas.microsoft.com/mapi/proptag/0x1035001F'
$script:seq=0
function New-Mail($subject,$sender,$conv='',$received='2026-01-05T09:00:00',$folder=$null){
    $script:seq++
    $m=[FakeMail]::new()
    $m.Subject=$subject;$m.ConversationTopic=$subject;$m.ConversationID=$conv
    $m.ReceivedTime=[datetime]$received;$m.CreationTime=$m.ReceivedTime;$m.SentOn=$m.ReceivedTime
    $m.EntryID='EID{0:D4}' -f $script:seq
    $m.SenderEmailAddress=$sender
    $m.PropertyAccessor.props[$mid]="<msg$($script:seq)@example.com>"
    $m.Parent=$folder
    return $m
}
function New-Draft($subject,$conv,$created,$token='',$sourceId=''){
    $d=New-Mail $subject 'sales@example-own.test' $conv $created
    $d.CreationTime=[datetime]$created
    if($token){$d.UserProperties.Add('LocalBusinessDraftID',1,$false).Value=$token}
    if($sourceId){$d.UserProperties.Add('LocalBusinessSourceID',1,$false).Value=$sourceId}
    return $d
}
function Reset-World {
    $script:work=Join-Path ([IO.Path]::GetTempPath()) ('oai-test-'+[guid]::NewGuid().ToString('N'))
    $null=New-Item -ItemType Directory -Path (Join-Path $script:work 'work') -Force
    $script:topDir=$script:work
    $script:db=Join-Path $script:work 'progress.json'
    $script:state=@{records=@{}}
    $script:own=@('sales@example-own.test')
    $script:inbox=[FakeFolder]@{Name='收件匣';EntryID='INBOX'}
    $script:drafts=[FakeFolder]@{Name='草稿';EntryID='DRAFTS'}
    $script:aiDrafts=[FakeFolder]@{Name='AI秘書';EntryID='AIDRAFTS'}
    $script:sent=[FakeFolder]@{Name='寄件備份';EntryID='SENT'}
    $script:ctx=[FakeSession]::new()
    $script:labels=@()
}
function Restart-FromDisk {
    # 模擬秘書重新啟動：只從 progress.json 讀回狀態
    $script:state=Get-Content $script:db -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String
}
function Set-Label($source,$label){$script:labels+=,$label}

# =====================================================================
Write-Host '1. 附件雙向比對'
Reset-World
function New-Attached([string[]]$pairs){
    $m=New-Mail '附件測試' 'buyer@example.com'
    foreach($p in $pairs){$n,$t=$p.Split('=',2);$m.Attachments.Put($n,$t)}
    return $m
}
$source=New-Attached @('A.pdf=圖面內容','規格.xlsx=規格內容')
$expected=Get-FileCounts $source
Check '附件完全相同時通過' { Assert-DraftFiles (New-Attached @('A.pdf=圖面內容','規格.xlsx=規格內容')) $expected; $true }
Check '少一個附件時失敗' { Throws { Assert-DraftFiles (New-Attached @('A.pdf=圖面內容')) $expected } '*attachment*' }
Check '多一個附件時失敗' { Throws { Assert-DraftFiles (New-Attached @('A.pdf=圖面內容','規格.xlsx=規格內容','B.xlsx=不該附的檔')) $expected } '*attachment*' }
Check '同檔名但內容不同時失敗' { Throws { Assert-DraftFiles (New-Attached @('A.pdf=被改過的圖面','規格.xlsx=規格內容')) $expected } '*attachment*' }
Check '同內容但數量不同時失敗' { Throws { Assert-DraftFiles (New-Attached @('A.pdf=圖面內容','A.pdf=圖面內容','規格.xlsx=規格內容')) $expected } '*attachment*' }
Check '原信沒有附件、草稿也沒有時通過' { Assert-DraftFiles (New-Attached @()) (Get-FileCounts (New-Attached @())); $true }
Check '原信沒有附件、草稿卻有時失敗' { Throws { Assert-DraftFiles (New-Attached @('X.zip=多的')) (Get-FileCounts (New-Attached @())) } '*attachment*' }
Check '建稿時會把原信附件補進草稿，且不重複' {
    $draft=New-Attached @('A.pdf=圖面內容')
    $null=Get-FileCounts $source (Get-FileCounts $draft) $draft
    Assert-DraftFiles $draft $expected
    $draft.Attachments.Count -eq 2
}

# =====================================================================
Write-Host '2. 已處理判斷不再只看主旨'
Reset-World
$a=New-Mail '詢價' 'buyer@example.com' 'CONV-A' '2026-01-05T09:00:00' $inbox
$b=New-Mail '詢價' 'other@example.org' 'CONV-B' '2026-01-05T09:30:00' $inbox
# 秘書已經為 A 建好草稿（新版，有來源識別碼）
$draftA=New-Draft '詢價' 'CONV-A' '2026-01-05T10:00:00' 'tok-a' (Get-SourceId $a)
$aiDrafts.Items.list.Add($draftA)
Check '相同主旨、不同寄件者：B 不會被 A 的草稿擋住' { (Get-Existing $b) -eq $false }
Check '同一封來源信：A 不會重複建稿' { (Get-Existing $a) -eq $true }
Check '交談主題相同也不會互相擋住（詢價建稿流程）' { (Test-SmartExisting $b) -eq $false }
Check '重試時忽略自己這組的草稿' { (Get-Existing $a @('tok-a')) -eq $false }

Reset-World
$a=New-Mail '交期確認' 'buyer@example.com' 'CONV-A' '2026-01-05T09:00:00' $inbox
$b=New-Mail '交期確認' 'buyer2@example.com' 'CONV-B' '2026-01-05T09:30:00' $inbox
# 使用者自己寫的草稿（沒有秘書標記），屬於交談 A
$drafts.Items.list.Add((New-Draft '交期確認' 'CONV-A' '2026-01-05T11:00:00'))
Check '相同主旨、不同 conversation 不會互相阻擋' { (Get-Existing $b) -eq $false }
Check '同一 conversation 的手寫草稿會擋住' { (Get-Existing $a) -eq $true }
Check '查不到交談識別碼時保守地當作已處理' {
    $c=New-Mail '交期確認' 'buyer3@example.com' '' '2026-01-05T09:40:00' $inbox
    (Get-Existing $c) -eq $true
}

Reset-World
# 舊版秘書建的草稿：只有 token、沒有來源識別碼，靠 progress.json 找回原信
$a=New-Mail '報價' 'buyer@example.com' 'CONV-A' '2026-01-05T09:00:00' $inbox
$b=New-Mail '報價' 'other@example.org' 'CONV-B' '2026-01-05T09:30:00' $inbox
$state.records[(Get-Key $a.EntryID)]=@{stable=(Get-StableKey $a);eid=$a.EntryID;status='待回覆';actions=@(@{kind='reply';token='legacy-1';phase='verified'})}
$aiDrafts.Items.list.Add((New-Draft '報價' 'CONV-A' '2026-01-05T10:00:00' 'legacy-1'))
Check '舊版草稿：同一封原信仍會被擋住' { (Get-Existing $a) -eq $true }
Check '舊版草稿：同主旨的別封信不會被擋住' { (Get-Existing $b) -eq $false }

Reset-World
$old=New-Mail 'RE: 樣品' 'buyer@example.com' 'CONV-S' '2026-01-05T09:00:00' $inbox
$new=New-Mail 'RE: 樣品' 'buyer@example.com' 'CONV-S' '2026-01-05T12:00:00' $inbox
$inbox.Items.list.Add($old);$inbox.Items.list.Add($new)
Check '同一 conversation 已有較新來信：舊信被擋住' { (Test-NewerInThread $old) -eq $true }
Check '最新一封不會被擋住' { (Test-NewerInThread $new) -eq $false }
Check '交談查詢失敗時不當作「沒有較新的信」' { $inbox.Items.Fail=$true; Throws { Test-NewerInThread $old } 'Thread check unavailable' }

# =====================================================================
Write-Host '3. 錯誤分類與重試'
function Get-Err($thing){ try{throw $thing}catch{return $_} }
$busy=[Runtime.InteropServices.COMException]::new('Outlook busy',[int]0x8001010A)
Check 'Outlook 忙碌可重試' { $i=Get-ErrorInfo (Get-Err $busy); $i.retry -and $i.category -eq 'outlook_busy' }
Check '本機規劃失敗可重試' { (Get-ErrorInfo (Get-Err 'Local planning failed')).retry }
Check '暫存檔錯誤可重試' { $i=Get-ErrorInfo (Get-Err ([IO.IOException]::new('disk'))); $i.retry -and $i.category -eq 'temp_file' }
Check '收件人問題要人工核對' { $i=Get-ErrorInfo (Get-Err 'Review reply recipients'); !$i.retry -and $i.category -eq 'recipient_resolution' }
Check '原信變更要人工核對' { $i=Get-ErrorInfo (Get-Err 'Source attachments changed'); !$i.retry -and $i.category -eq 'source_changed' }
Check '附件不符要人工核對' { $i=Get-ErrorInfo (Get-Err 'Review attachment content or count'); !$i.retry -and $i.category -eq 'attachment_mismatch' }
Check '草稿驗證失敗要人工核對' { $i=Get-ErrorInfo (Get-Err 'Final draft verification failed'); !$i.retry -and $i.category -eq 'draft_verification' }
Check '沒見過的錯誤預設人工核對' { !(Get-ErrorInfo (Get-Err 'Something new')).retry }

Reset-World
$mail=New-Mail '一般詢問' 'buyer@example.com' '' '2026-01-05T09:00:00' $inbox
Check '重試 3 次後才轉成需核對' {
    $e=@{status='準備';actions=@()}
    $seen=@()
    for($n=1;$n -le 4;$n++){Set-Failure $e (Get-Err $busy) $mail 'source';$seen+=$e.status}
    ($seen -join ',') -eq '待重試,待重試,待重試,需核對' -and $script:labels[-1] -eq '草稿需核對'
}
Check '已有存了一半的草稿時，不自動重試' {
    $e=@{status='準備';actions=@(@{kind='reply';token='t';phase='saved'})}
    Set-Failure $e (Get-Err $busy) $mail 'source'
    $e.status -eq '需核對'
}

# --- 來源信重試：模擬一次暫時錯誤 → 重啟 → 成功，且不重複建稿 ---
Reset-World
$mail=New-Mail '一般詢問' 'buyer@example.com' '' '2026-01-05T09:00:00' $inbox
$ctx.items[$mail.EntryID]=$mail
$key=Get-Key $mail.EntryID
$script:planFails=1
function Get-Plan($m,$k){
    if($script:planFails -gt 0){$script:planFails--;throw 'Local planning failed'}
    return @{tag='待回覆';drafts=@(@{kind='reply';team='';text='您好，已收到。'})}
}
$script:created=@()
function Create-Prepared($source,$instruction,$entry){
    $script:created+=,$instruction.kind
    $entry.actions+=,@{kind=$instruction.kind;team=[string]$instruction.team;token=[guid]::NewGuid().ToString('N');phase='verified'}
    Save-Progress
}
Process-Source $mail $key (Get-StableKey $mail)
Check '暫時錯誤後狀態為待重試' { $state.records[$key].status -eq '待重試' -and $state.records[$key].errorCategory -eq 'planner_failed' }
Check '還沒到重試時間不會重試' { Restart-FromDisk; Retry-Pending (Get-Date); $state.records[$key].status -eq '待重試' -and $created.Count -eq 0 }
Check '重啟後到了時間會重試成功' {
    Restart-FromDisk
    Retry-Pending (Get-Date).AddHours(1)
    $state.records[$key].status -eq '待回覆' -and $created.Count -eq 1 -and !$state.records[$key].nextRetry
}
Check '成功後再跑一輪不會重複建稿' { Restart-FromDisk; Retry-Pending (Get-Date).AddDays(1); $created.Count -eq 1 }

Reset-World
$mail=New-Mail '一般詢問' 'buyer@example.com' '' '2026-01-05T09:00:00' $inbox
$ctx.items[$mail.EntryID]=$mail
$key=Get-Key $mail.EntryID
function Get-Plan($m,$k){throw 'Review sender'}
$script:created=@()
Process-Source $mail $key (Get-StableKey $mail)
Check '人工核對類錯誤不會自動重試' {
    Retry-Pending (Get-Date).AddDays(1)
    $state.records[$key].status -eq '需核對' -and $created.Count -eq 0
}
Check '舊版 progress.json 的需核對紀錄維持人工核對' {
    $state.records['OLD']=@{status='需核對';line=10;error='80131500';actions=@();eid='X';folder='INBOX'}
    Retry-Pending (Get-Date).AddDays(1)
    $state.records['OLD'].status -eq '需核對'
}

# =====================================================================
Write-Host '4. 雙草稿：第一封成功、第二封失敗後只補第二封'
function Start-SmartCase {
    Reset-World
    $script:riskDir=Join-Path $script:work 'risk'
    $null=New-Item -ItemType Directory -Path $script:riskDir
    $script:mail=New-Mail '詢價' 'buyer@example.com' 'CONV-R' '2026-01-05T09:00:00' $inbox
    $ctx.items[$mail.EntryID]=$mail
    $script:skey=Get-Key $mail.EntryID
    $ticket=[guid]::NewGuid().ToString('N')
    $state.records[$skey]=@{status='6E待建稿';actions=@();eid=$mail.EntryID;folder='INBOX';smartKey='SK';draftTicket=$ticket;jobName='2026-01-05_090000-0123456789abcdef.json'}
    $script:ready=Join-Path $script:riskDir ($ticket+'.ready')
    [IO.File]::WriteAllText($ready,(@{ticket=$ticket;reply='您好，謝謝詢價。';engineering='工程同仁好，請協助核對圖面。'}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
    Save-Progress
    $script:created=@()
}
function Get-RiskDirectory {$script:riskDir}
function Get-SmartSourceKey($m,$internal){'SK'}
function Create-Prepared($source,$instruction,$entry){
    $script:created+=,$instruction.kind
    $op=@{kind=$instruction.kind;team=[string]$instruction.team;token=[guid]::NewGuid().ToString('N');phase='preparing'}
    $entry.actions+=,$op
    Save-Progress
    if($script:failKind -eq $instruction.kind){
        $script:failKind=''
        if($script:failPhase){$op.phase=$script:failPhase;Save-Progress}
        throw $script:failError
    }
    $op.phase='verified'
    Save-Progress
}

Start-SmartCase
$script:failKind='forward';$script:failPhase='';$script:failError=$busy
Complete-SmartDrafts
$r=$state.records[$skey]
Check '第二封暫時失敗：狀態待重試、保留工作檔' { $r.status -eq '待重試' -and (Test-Path -LiteralPath $ready) }
Check '失敗時沒有貼上最終標籤' { '待回覆及轉發' -notin $labels }
Check '重啟後只補建第二封' {
    Restart-FromDisk
    $script:mail.Parent=$inbox
    $state.records[$skey].nextRetry=(Get-Date).AddMinutes(-1).ToString('s')
    $script:created=@()
    Complete-SmartDrafts
    $r=$state.records[$skey]
    ($created -join ',') -eq 'forward' -and $r.status -eq '待回覆及轉發'
}
Check '最後只有一封客戶回覆、一封工程轉發' {
    $r=$state.records[$skey]
    @($r.actions|Where-Object kind -eq 'reply').Count -eq 1 -and @($r.actions|Where-Object kind -eq 'forward').Count -eq 1 -and
    @($r.actions|Where-Object phase -ne 'verified').Count -eq 0
}
Check '兩封都完成才貼最終標籤，工作檔才刪除' { $labels[-1] -eq '待回覆及轉發' -and !(Test-Path -LiteralPath $ready) }
Check '完成後再跑一輪不會重建' { $script:created=@(); Complete-SmartDrafts; $created.Count -eq 0 }

Start-SmartCase
$script:failKind='forward';$script:failPhase='saved';$script:failError=$busy
Complete-SmartDrafts
Check '第二封存了一半時轉人工核對，不會自動重建' {
    $r=$state.records[$skey]
    $r.status -eq '需核對' -and $labels[-1] -eq '草稿需核對'
}

Start-SmartCase
$script:failKind='forward';$script:failPhase='';$script:failError='Review attachment content or count'
Complete-SmartDrafts
Check '第二封附件不符時轉人工核對' { $state.records[$skey].status -eq '需核對' -and $state.records[$skey].errorCategory -eq 'attachment_mismatch' }

Start-SmartCase
$state.records[$skey].skipForward=$true
Complete-SmartDrafts
Check '個人規則「不擬轉發」只建回覆一封' { ($created -join ',') -eq 'reply' -and $state.records[$skey].status -eq '待回覆' }

# =====================================================================
Write-Host '4b. 重試次數分階段計算（source 與 smart 各自有完整額度）'
Reset-World
$script:riskDir=Join-Path $script:work 'risk'
$null=New-Item -ItemType Directory -Path $script:riskDir
$mail=New-Mail '詢價' 'buyer@example.com' 'CONV-T' '2026-01-05T09:00:00' $inbox
$ctx.items[$mail.EntryID]=$mail
$tkey=Get-Key $mail.EntryID
$script:enable6E=$true
$script:planFails=2
function Get-Plan($m,$k){
    if($script:planFails -gt 0){$script:planFails--;throw 'Local planning failed'}
    return @{tag='待回覆及轉發';drafts=@();smart=@{assigned=$false}}
}
function Save-RfqSummary($plan,$m,$k,$entry){$entry.rfqStatus='已整理';$entry.jobName='2026-01-05_090000-0123456789abcdef.json'}
function Write-Ready($entry){
    [IO.File]::WriteAllText((Join-Path $script:riskDir ($entry.draftTicket+'.ready')),
        (@{ticket=$entry.draftTicket;reply='您好，謝謝詢價。';engineering='工程同仁好，請協助核對圖面。'}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
}
$later=(Get-Date).AddDays(1)
Process-Source $mail $tkey (Get-StableKey $mail)
Check 'source 第一次暫時失敗：attempts=1' { $state.records[$tkey].status -eq '待重試' -and $state.records[$tkey].attempts -eq 1 }
Restart-FromDisk
Retry-Pending $later
Check 'source 第二次暫時失敗：attempts=2' { $state.records[$tkey].status -eq '待重試' -and $state.records[$tkey].attempts -eq 2 -and $state.records[$tkey].attemptStage -eq 'source' }
Restart-FromDisk
Retry-Pending $later
Check 'source 第三次成功：進入 smart 階段，次數與舊錯誤歸零' {
    $r=$state.records[$tkey]
    $r.status -eq '6E待建稿' -and !$r.ContainsKey('attempts') -and !$r.ContainsKey('error') -and !$r.ContainsKey('errorCategory') -and !$r.ContainsKey('nextRetry')
}
Write-Ready $state.records[$tkey]
$script:created=@()
$script:failKind='forward';$script:failPhase='';$script:failError=$busy
Restart-FromDisk
Complete-SmartDrafts
Check 'smart 第一次暫時失敗：從 1 開始算，等 10 分鐘' {
    $r=$state.records[$tkey]
    $wait=[math]::Round(([datetime]$r.nextRetry-[datetime]$r.lastAttempt).TotalMinutes)
    $r.status -eq '待重試' -and $r.attempts -eq 1 -and $r.attemptStage -eq 'smart' -and $r.retryStage -eq 'smart' -and $wait -eq 10
}
Check 'smart 仍有完整三次重試額度（重啟後計數正確）' {
    $seen=@()
    for($n=2;$n -le 4;$n++){
        Restart-FromDisk
        $state.records[$tkey].nextRetry=(Get-Date).AddMinutes(-1).ToString('s')
        $script:failKind='forward'
        Complete-SmartDrafts
        $seen+="$($state.records[$tkey].status)/$($state.records[$tkey].attempts)"
    }
    ($seen -join ',') -eq '待重試/2,待重試/3,需核對/4'
}
Check '三次都失敗後才轉需核對，回覆草稿沒有重複' {
    $r=$state.records[$tkey]
    $r.status -eq '需核對' -and @($r.actions|Where-Object kind -eq 'reply').Count -eq 1
}
Check 'smart 重試成功時歸零並完成' {
    Reset-World
    $script:riskDir=Join-Path $script:work 'risk'
    $null=New-Item -ItemType Directory -Path $script:riskDir
    $m2=New-Mail '詢價' 'buyer@example.com' 'CONV-U' '2026-01-05T09:00:00' $inbox
    $ctx.items[$m2.EntryID]=$m2
    $k2=Get-Key $m2.EntryID
    $script:planFails=0
    Process-Source $m2 $k2 (Get-StableKey $m2)
    Write-Ready $state.records[$k2]
    $script:failKind='forward';$script:failError=$busy
    Complete-SmartDrafts
    Restart-FromDisk
    $state.records[$k2].nextRetry=(Get-Date).AddMinutes(-1).ToString('s')
    Complete-SmartDrafts
    $r=$state.records[$k2]
    $r.status -eq '待回覆及轉發' -and !$r.ContainsKey('attempts') -and !$r.ContainsKey('attemptStage')
}
Check '舊版 progress.json（沒有重試欄位）的 6E待建稿 照常建稿' {
    Reset-World
    $script:riskDir=Join-Path $script:work 'risk'
    $null=New-Item -ItemType Directory -Path $script:riskDir
    $m3=New-Mail '詢價' 'buyer@example.com' 'CONV-V' '2026-01-05T09:00:00' $inbox
    $ctx.items[$m3.EntryID]=$m3
    $k3=Get-Key $m3.EntryID
    $ticket=[guid]::NewGuid().ToString('N')
    # 1.3 版寫出的紀錄格式：沒有 attempts／attemptStage／nextRetry 等欄位，舊的 error／line 也還留著
    [IO.File]::WriteAllText($db,(@{records=@{$k3=@{status='6E待建稿';actions=@();eid=$m3.EntryID;folder='INBOX';smartKey='SK';draftTicket=$ticket;jobName='2026-01-05_090000-0123456789abcdef.json';error='80131500';line=12}}}|ConvertTo-Json -Depth 6))
    Restart-FromDisk
    Write-Ready $state.records[$k3]
    $script:failKind='forward';$script:failError=$busy
    Complete-SmartDrafts
    $first=$state.records[$k3].attempts -eq 1 -and $state.records[$k3].status -eq '待重試'
    Restart-FromDisk
    $state.records[$k3].nextRetry=(Get-Date).AddMinutes(-1).ToString('s')
    Complete-SmartDrafts
    $first -and $state.records[$k3].status -eq '待回覆及轉發' -and !$state.records[$k3].ContainsKey('error')
}
$script:enable6E=$null

# =====================================================================
Write-Host '5. 其他'
Check 'HTML 草稿沒有 <body> 時轉人工核對' {
    $d=[FakeMail]::new();$d.BodyFormat=2;$d.HTMLBody='<div>原信</div>'
    Throws { Add-Intro $d '您好' } 'Review HTML body'
}
Check 'HTML 草稿有 <body> 時插在 body 後面' {
    $d=[FakeMail]::new();$d.BodyFormat=2;$d.HTMLBody='<html><body class="x"><p>原信</p></body></html>'
    Add-Intro $d '您好'
    $d.HTMLBody -like '<html><body class="x"><div>您好</div><br><p>原信</p>*'
}
Check '程式裡沒有任何寄信呼叫' {
    $hits=Get-ChildItem -Path $app -Recurse -Include *.ps1,*.py | Select-String -Pattern '\.Send\(\)' -SimpleMatch:$false
    @($hits).Count -eq 0
}

Write-Host ''
Write-Host "結果：通過 $pass，失敗 $fail"
if($fail){Write-Host ('失敗項目：'+($failed -join '、'));exit 1}
exit 0
