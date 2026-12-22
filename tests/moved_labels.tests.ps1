# 移走的信自動拿掉秘書標籤：全部使用假的 Outlook 物件與虛構資料，不會啟動或連線 Outlook。
# 執行：runtime\pwsh\pwsh.exe -NoProfile -NonInteractive -File tests\moved_labels.tests.ps1
$ErrorActionPreference='Stop'
$app=Join-Path (Split-Path $PSScriptRoot -Parent) 'app'
. (Join-Path $app 'core\input.ps1')
. (Join-Path $app 'core\actions.ps1')
. (Join-Path $app 'core\scope.ps1')
. (Join-Path $app 'briefing\morning.ps1')

class FakeAccessor {
    [hashtable]$props=@{}
    [object] GetProperty([string]$uri){ if($this.props.ContainsKey($uri)){return $this.props[$uri]}; throw 'Property not found' }
}
class FakeColumns {
    [void] RemoveAll(){}
    [object] Add([string]$n){return $n}
}
class FakeRow {
    [object]$mail
    [object] Item([string]$n){return $this.mail.$n}
}
class FakeTable {
    [object[]]$rows=@(); [int]$at=0; [bool]$EndOfTable=$false
    [object]$Columns=[FakeColumns]::new()
    [void] Sort([string]$f,[bool]$desc){ $this.rows=@($this.rows|Sort-Object ReceivedTime -Descending);$this.EndOfTable=!$this.rows.Count }
    [object] GetNextRow(){ $r=[FakeRow]@{mail=$this.rows[$this.at]};$this.at++;$this.EndOfTable=$this.at -ge $this.rows.Count;return $r }
}
class FakeFolder {
    [string]$Name;[string]$EntryID;[string]$StoreID='STORE';[int]$DefaultItemType=0
    [object]$Store;[object[]]$Folders=@()
    [Collections.Generic.List[object]]$mails=[Collections.Generic.List[object]]::new()
    [int]$slow=0;[int]$listed=0
    [object] GetTable(){ $this.listed++;if($this.slow){Start-Sleep -Milliseconds $this.slow};return [FakeTable]@{rows=$this.mails.ToArray()} }
}
class FakeStore {
    [object]$root;[hashtable]$special=@{}
    [object] GetRootFolder(){return $this.root}
    [object] GetDefaultFolder([int]$n){ if($this.special.ContainsKey($n)){return $this.special[$n]};throw 'none' }
    [object] GetSearchFolders(){return @()}
}
class FakeMail {
    [int]$Class=43;[string]$Subject;[string]$EntryID;[string]$SenderEmailAddress
    [datetime]$ReceivedTime;[datetime]$SentOn;[string]$Categories='';[bool]$UnRead=$false
    [object]$Parent;[int]$saves=0
    [object]$PropertyAccessor=[FakeAccessor]::new()
    [void] Save(){$this.saves++}
}
class FakeSession {
    [object]$store;[bool]$busy=$false;[int]$opened=0
    [object[]] All(){ return @($this.Walk($this.store.root)) }
    [object[]] Walk([object]$f){ $r=@($f);foreach($c in $f.Folders){$r+=$this.Walk($c)};return $r }
    [object] GetItemFromID([string]$id,[string]$s){
        if($this.busy){throw [Runtime.InteropServices.COMException]::new('busy',[int]0x8001010A)}
        $this.opened++
        foreach($f in $this.All()){foreach($m in $f.mails){if($m.EntryID -ceq $id){return $m}}}
        throw [Runtime.InteropServices.COMException]::new('not found',[int]0x8004010F)
    }
    [object] GetFolderFromID([string]$id,[string]$s){
        if($this.busy){throw [Runtime.InteropServices.COMException]::new('busy',[int]0x8001010A)}
        foreach($f in $this.All()){if($f.EntryID -ceq $id){return $f}};throw 'no folder'
    }
    [object] GetDefaultFolder([int]$n){return $this.store.GetDefaultFolder($n)}
}
$script:pass=0;$script:fail=0
function Check([string]$name,[scriptblock]$test){
    try{$ok=& $test}catch{$ok="錯誤：$($_.Exception.Message) L$($_.InvocationInfo.ScriptLineNumber)"}
    if($ok -is [bool] -and $ok){$script:pass++;Write-Host "  通過  $name"}else{$script:fail++;Write-Host "  失敗  $name（$ok）"}
}
$sep=[cultureinfo]::CurrentCulture.TextInfo.ListSeparator
$script:seq=0
function New-World([bool]$all=$true){
    $st=[FakeStore]::new()
    function F($n,$id,$kids=@()){[FakeFolder]@{Name=$n;EntryID=$id;Store=$st;Folders=$kids}}
    $script:sub=F '05-財務部' 'SUB';$script:sub2=F '01-李先生' 'SUB2';$script:arch=F '封存' 'ARCH'
    $script:inbox=F '收件匣' 'INBOX' @($sub,$sub2)
    $script:drafts=F '草稿' 'DRAFTS';$script:sent=F '寄件備份' 'SENT';$script:aiDrafts=F 'AI秘書' 'AI';$script:trash=F '刪除的郵件' 'TRASH'
    $st.root=F 'root' 'ROOT' @($inbox,$drafts,$sent,$aiDrafts,$trash,$arch)
    $st.special=@{3=$trash}
    $script:ctx=[FakeSession]@{store=$st}
    $script:settings=@{teamMode=$true;labels=$true;allFolders=$all}
    $script:own=@('me@own.test')
    $script:db=Join-Path ([IO.Path]::GetTempPath()) ('oai-label-'+[guid]::NewGuid().ToString('N')+'.json')
    $script:state=@{records=@{};scopeStart='2026-01-01T00:00:00';folderTimes=@{}}
    $script:now=[datetime]'2026-01-05T12:00:00'
    $script:labelSweepNext=[datetime]::MinValue
}
function Put($folder,$cats="業務｜待確認",$subject='詢價',$status='待確認',$seen='2026-01-05T09:00:10'){
    $script:seq++
    $m=[FakeMail]@{Subject=$subject;EntryID="E$seq";SenderEmailAddress='a@x.test';ReceivedTime='2026-01-05T09:00:00';SentOn='2026-01-05T09:00:00';Categories=$cats;Parent=$folder}
    $m.PropertyAccessor.props['http://schemas.microsoft.com/mapi/proptag/0x1035001F']="<$seq@x.test>"
    $folder.mails.Add($m)
    $r=@{stable=(Get-StableKey $m);status=$status;actions=@();eid=$m.EntryID;folder=$folder.EntryID;subjectHash=(Get-Key ('s'+$subject))}
    if($seen){$r.received='2026-01-05T09:00:00';$r.seenAt=$seen}
    $state.records[(Get-Key $m.EntryID)]=$r
    return $m,$r
}
function Move-It($m,$to,[bool]$newId=$true){
    $null=$m.Parent.mails.Remove($m);$m.Parent=$to;$to.mails.Add($m)
    if($newId){$script:seq++;$m.EntryID="E$seq"}
}
function Sweep([int]$minutes=5){
    $script:now=$now.AddMinutes($minutes)
    Update-MovedLabels $now
    if(Test-Path $db){$script:state=Get-Content $db -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String}
}
function Rec($r){return $state.records[(Get-Key $r.eid)]}

foreach($newId in $true,$false){
    $kind=if($newId){'移動後換代碼'}else{'移動後代碼不變'}
    Check "移到子資料夾會拿掉標籤，自己的類別保留（$kind）" {
        New-World;$m,$r=Put $inbox "重要客戶${sep}業務｜待確認${sep}業務｜我自訂的"
        Sweep;$a=$m.saves -eq 0
        Move-It $m $sub $newId;Sweep
        $a -and $m.Categories -ceq "重要客戶${sep}業務｜我自訂的" -and !$m.UnRead -and [bool](Rec $r).labelDone -and (Rec $r).status -eq '待確認'
    }
    Check "Outlook 規則剛分走的未讀新信保留標籤，之後本人再移才拿掉（$kind）" {
        New-World;$m,$r=Put $inbox -seen '2026-01-05T12:00:00';$m.UnRead=$true
        Move-It $m $sub $newId;Sweep;$a=$m.Categories -eq '業務｜待確認' -and !(Rec $r).labelDone
        Sweep 60;$b=$m.saves -eq 0
        Move-It $m $sub2 $newId;Sweep;$a -and $b -and $m.Categories -eq '' -and $m.UnRead
    }
    Check "刪除的信不改標籤、記為已刪除；移回收件匣就取消（$kind）" {
        New-World;$m,$r=Put $inbox;Move-It $m $trash $newId;Sweep;$a=$m.saves -eq 0 -and (Rec $r).labelTries -eq 1 -and [bool](Rec $r).deletedAt -and !(Rec $r).movedAt
        Move-It $m $inbox $newId;Sweep 1500;$a -and !(Rec $r).deletedAt -and !(Rec $r).labelDone -and $m.saves -eq 0
    }
    Check "刪除後又撈到其他資料夾，改記為移走並拿掉標籤（$kind）" {
        New-World;$m,$r=Put $inbox;Move-It $m $trash $newId;Sweep;Move-It $m $sub $newId;Sweep 1500
        [bool](Rec $r).movedAt -and !(Rec $r).deletedAt -and $m.Categories -eq ''
    }
}
Check '留在收件匣的信不動，也不逐封開啟' { New-World;$m,$r=Put $inbox;Sweep;Sweep;$m.saves -eq 0 -and $ctx.opened -eq 0 }
Check '規則直接分到子資料夾、在那裡貼標籤的信不動' { New-World;$m,$r=Put $sub;Sweep;Sweep;$m.saves -eq 0 -and !(Rec $r).labelDone }
Check '只監看收件匣時，移到子資料夾一樣拿掉' { New-World $false;$m,$r=Put $inbox;Move-It $m $sub;Sweep;$m.Categories -eq '' }
Check '移到封存資料夾也拿掉' { New-World;$m,$r=Put $inbox;Move-It $m $arch;Sweep;$m.Categories -eq '' }
Check '從子資料夾移回收件匣保留標籤' { New-World;$m,$r=Put $sub;Move-It $m $inbox;Sweep;$m.saves -eq 0 -and !(Rec $r).labelDone }
Check '同主旨的別封信不會被誤改' {
    New-World;$m,$r=Put $inbox;$o,$r2=Put $sub;Move-It $m $sub2;Sweep;$m.Categories -eq '' -and $o.saves -eq 0
}
Check '更新前就移走的舊信不動；還在收件匣的舊信開始追蹤，之後移走會拿掉' {
    New-World;$m,$r=Put $inbox -seen '';$o,$r2=Put $inbox -seen '';Move-It $o $sub
    Sweep;$a=[bool](Rec $r2).labelDone -and [bool](Rec $r).seenAt
    Move-It $m $sub;Sweep;$a -and $o.saves -eq 0 -and $m.Categories -eq ''
}
Check '移走後 5 秒內就拿掉標籤，5 秒內不重複列清單' {
    New-World;$m,$r=Put $inbox
    Update-MovedLabels $now;Update-MovedLabels $now.AddSeconds(2);$a=$inbox.listed -eq 1
    Move-It $m $sub;Update-MovedLabels $now.AddSeconds(5);$a -and $m.Categories -eq ''
}
Check '列清單很慢時自動拉長間隔' {
    New-World;$m,$r=Put $inbox;$inbox.slow=1000
    Update-MovedLabels $now;Update-MovedLabels $now.AddSeconds(9);$a=$inbox.listed -eq 1
    $inbox.slow=0;Update-MovedLabels $now.AddSeconds(60);$a -and $inbox.listed -eq 2
}
Check '一時找不到移走的信，1 分鐘後再找' {
    New-World;$m,$r=Put $inbox;$null=$inbox.mails.Remove($m);$old=$m.EntryID;$m.EntryID='GONE'
    Update-MovedLabels $now;$a=$r.labelTries -eq 1
    $m.Parent=$sub;$sub.mails.Add($m)
    Update-MovedLabels $now.AddSeconds(30);$b=$m.saves -eq 0
    Update-MovedLabels $now.AddSeconds(61);$a -and $b -and $m.Categories -eq ''
}
Check '垃圾郵件不改信，也不算刪除' {
    New-World;$junk=[FakeFolder]@{Name='垃圾郵件';EntryID='JUNK';Store=$inbox.Store};$inbox.Store.special[23]=$junk;$inbox.Store.root.Folders+=$junk
    $m,$r=Put $inbox;Move-It $m $junk $false;Sweep;$m.saves -eq 0 -and !(Rec $r).deletedAt -and !(Rec $r).movedAt
}
Check '上一個測試版已在等待重查的刪除信，更新後馬上補記' {
    New-World;$m,$r=Put $inbox;$r.oldMove=$true;$r.labelTries=4;$r.labelNext='2026-01-06T12:00:00';$r.labelAt=@{eid=$r.eid;folder='INBOX'}
    $o,$r2=Put $inbox;$r2.labelTries=6;$r2.labelDone='找不到原信'
    Move-It $m $trash $false;Move-It $o $trash $false;Sweep
    [bool](Rec $r).deletedAt -and [bool](Rec $r2).deletedAt -and $m.saves -eq 0
}
Check '沒有秘書標籤的信不存檔' { New-World;$m,$r=Put $inbox '自己的類別';Move-It $m $sub;Sweep;$m.saves -eq 0 -and [bool](Rec $r).labelDone }
Check '貼標籤功能關閉時不改信，但會記下已移走' { New-World;$settings.labels=$false;$m,$r=Put $inbox;Move-It $m $sub;Sweep;$m.saves -eq 0 -and [bool](Rec $r).movedAt }
Check '更新前移走的信記為已移走（早報不列），標籤不動' {
    $all=$true
    foreach($newId in $true,$false){New-World;$m,$r=Put $inbox -seen '';Move-It $m $sub $newId;Sweep;$all=$all -and $m.saves -eq 0 -and [bool](Rec $r).movedAt}
    $all
}
Check '規則分走、刪除、還在收件匣的信都不算已移走' {
    New-World;$a,$ra=Put $inbox;$b,$rb=Put $inbox;$c,$rc=Put $inbox -seen '2026-01-05T12:00:00';$c.UnRead=$true
    Move-It $b $trash;Move-It $c $sub;Sweep
    !(Rec $ra).movedAt -and !(Rec $rb).movedAt -and !(Rec $rc).movedAt
}
Check 'Outlook 忙碌時不下結論，下次再做' {
    New-World;$m,$r=Put $inbox;Move-It $m $sub;$ctx.busy=$true
    try{Sweep}catch{};$a=!(Rec $r).labelDone -and $m.saves -eq 0
    $ctx.busy=$false;Sweep;$a -and $m.Categories -eq ''
}
Check '拿掉後不會重新處理、不會重貼標籤' {
    New-World;$m,$r=Put $inbox;Move-It $m $sub;Sweep;$n=$m.saves
    $script:ran=0;function Process-Source {$script:ran++}
    Scan-BusinessFolders $now;Sweep
    $script:ran -eq 0 -and $m.saves -eq $n -and $state.scopeInfo.failed -eq 0 -and $state.records.Count -eq 1
}
Check '等著擬稿時就移走的信，不會再被貼「草稿需核對」' {
    New-World;$m,$r=Put $inbox '' -status '6E待建稿';Move-It $m $sub $false
    try{throw 'Mail moved'}catch{Set-Failure $r $_ $m 'smart'}
    $m.saves -eq 0 -and $r.status -eq '需核對'
}
Check '移走換代碼後，早報仍讀得到主旨' { New-World;$m,$r=Put $inbox;Move-It $m $sub;Sweep;(Get-BriefSubject (Get-Key $r.eid)) -eq '詢價' }
Check '新信紀錄會寫入追蹤所需的時間' {
    New-World;$m,$r=Put $inbox '';function Get-Plan {throw 'x'};function Set-Label {}
    Process-Source $m 'K' 'S';$e=$state.records['K'];$e.received -eq '2026-01-05T09:00:00' -and [bool]$e.seenAt
}
Write-Host "結果：通過 $pass，失敗 $fail"
if($fail){exit 1}
