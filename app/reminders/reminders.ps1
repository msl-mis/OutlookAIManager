# Personal RUN_5. Reminder state is persisted with the verified outgoing operation.
$script:notice7e='7E 等待掃描'
$script:calendar7e=Join-Path $PSScriptRoot 'calendar.json'
function Read-Calendar7E {
    $data=Get-Content -LiteralPath $script:calendar7e -Encoding utf8 -Raw|ConvertFrom-Json -AsHashtable -DateKind String
    $days=@{}
    foreach($type in 'holidays','workingDays'){
        if($data[$type] -isnot [array]){throw 'Calendar format'}
        foreach($day in $data[$type]){
            $null=[datetime]::ParseExact([string]$day,'yyyy-MM-dd',[cultureinfo]::InvariantCulture)
            if($days.ContainsKey($day)){throw 'Conflicting calendar day'}
            $days[$day]=($type -eq 'workingDays')
        }
    }
    return $days
}
function Test-Working7E([datetime]$time,$days){
    $day=$time.ToString('yyyy-MM-dd',[cultureinfo]::InvariantCulture)
    if($days.ContainsKey($day)){return $days[$day]}
    return [int]$time.DayOfWeek -in 1,2,3,4,5
}
function Get-Deadline7E([datetime]$when,$days){
    for($i=1;$i -le 370;$i++){
        $next=$when.AddDays($i)
        if(Test-Working7E $next $days){return $next}
    }
    throw 'No working date'
}
function Get-Reminders7E($records,[datetime]$now,$days){
    $parents=@{};$inbound=@{};$threads=@{};$candidates=@()
    foreach($r in $records.Values){
        $ev=$r.caseEvidence
        if($ev.parent){$inbound[$ev.parent]+=,$ev}
        if($ev.conversation -and $ev.sender -and !$ev.parent){$threads[$ev.conversation]+=,$ev}
        $answered=$false
        foreach($op in $r.actions){
            if($op.phase -ne 'sent'){continue}
            if($op.kind -eq 'final'){$answered=$true}
            $id=$op.sentEvidence.mid
            if($id){$parents[$id]=1+[int]$parents[$id]}
        }
        if(!$answered){
            foreach($op in $r.actions){
                if($op.phase -eq 'sent' -and $op.kind -eq 'forward'){$candidates+=,$op}
            }
        }
    }
    $due=[Collections.Generic.List[object]]::new()
    $unknown=0;$waiting=0
    foreach($op in $candidates){
        $s=$op.sentEvidence
        if(!$s.mid -or $parents[$s.mid] -ne 1 -or !$op.token -or !$s.time -or !$s.people.Count -or $s.internalTo -ne $true){
            $unknown++;continue
        }
        try{
            $when=[datetime]::ParseExact($s.time,'s',[cultureinfo]::InvariantCulture)
            if($when -gt $now -or !$op.started -or $when -lt [datetime]$op.started){$unknown++;continue}
        }catch{$unknown++;continue}
        $found=$false;$ambiguous=$false
        foreach($m in $inbound[$s.mid]){
            if($m.direct -and $m.internal -and $m.sender -cin $s.people -and $m.received -and $m.received -ge $s.time){
                $found=$true;break
            }
            $ambiguous=$true
        }
        if($found){continue}
        if($s.conversation){
            foreach($m in $threads[$s.conversation]){
                if($m.sender -cin $s.people -and $m.received -ge $s.time){$ambiguous=$true;break}
            }
        }
        if($ambiguous){$unknown++;continue}
        $limit=Get-Deadline7E $when $days
        if($now -lt $limit){$waiting++;continue}
        $team=if($op.team -in @('生管','工程','品保')){$op.team}else{'內部'}
        $kind=if($op.trigger7d){'追問'}else{'轉發'}
        $due.Add(@{op=$op;limit=$limit;label=("$team $kind ｜ "+$when.ToString('yyyy/MM/dd HH:mm')+' 寄出')})
    }
    return @{due=$due.ToArray();waiting=$waiting;unknown=$unknown}
}
function Close-Reminder7E {
    if($script:bell7e){
        $script:bell7e.Visible=$false
        $script:bell7e.Dispose()
        $script:bell7e=$null
    }
    if($script:menu7e){$script:menu7e.Dispose();$script:menu7e=$null}
    $script:shown7e=$null
}
function Open-Forward7E($op){
    try{
        if(!$op.copy7e -or !$op.sentEvidence.mid -or (Get-Key $sent.StoreID) -ne $state.store){throw 'Missing id'}
        $item7=$ctx.GetItemFromID($op.copy7e,$sent.StoreID)
        if(!$item7.Sent -or $item7.Class -ne 43 -or $item7.Parent.EntryID -ne $sent.EntryID -or
           $item7.EntryID -ne $op.copy7e -or (Get-Tag $item7) -cne $op.token -or
           (Get-CaseHeaderHash $item7 '1035') -cne $op.sentEvidence.mid){throw 'Review sent copy'}
        $item7.Display($false)
    }catch{
        if($script:bell7e){$script:bell7e.ShowBalloonTip(6000,'AI秘書','無法核對原轉發，請在 Outlook 寄件備份確認。',[Windows.Forms.ToolTipIcon]::Warning)}
    }
}
function Show-Reminders7E($due,$new){
    if(!$due.Count){Close-Reminder7E;return}
    if(!$script:bell7e){
        Add-Type -AssemblyName System.Windows.Forms
        $script:bell7e=[Windows.Forms.NotifyIcon]::new()
        $script:bell7e.Icon=[Drawing.SystemIcons]::Warning
        $script:bell7e.add_MouseClick({param($sender7,$event7)
            if($event7.Button -eq [Windows.Forms.MouseButtons]::Left -and $script:menu7e){$script:menu7e.Show([Windows.Forms.Cursor]::Position)}
        })
        $script:bell7e.add_BalloonTipClicked({if($script:menu7e){$script:menu7e.Show([Windows.Forms.Cursor]::Position)}})
    }
    $signature=($due|ForEach-Object {$_.op.token}) -join '|'
    if($signature -ne $script:shown7e){
        $menu7=[Windows.Forms.ContextMenuStrip]::new()
        $head7=$menu7.Items.Add('尚未配對回信 · 點選查看寄件備份')
        $head7.Enabled=$false
        $null=$menu7.Items.Add('-')
        foreach($row7 in ($due|Sort-Object {$_.limit})){
            $button7=$menu7.Items.Add($row7.label)
            $button7.Tag=$row7.op
            $button7.add_Click({param($clicked7,$event7) Open-Forward7E $clicked7.Tag})
        }
        $script:bell7e.ContextMenuStrip=$menu7
        if($script:menu7e){$script:menu7e.Dispose()}
        $script:menu7e=$menu7
        $script:shown7e=$signature
    }
    $script:bell7e.Text="AI秘書 ｜ $($due.Count) 封內部轉發待核對"
    $script:bell7e.Visible=$true
    if($new.Count){
        $script:bell7e.ShowBalloonTip(10000,'AI秘書｜內部回信提醒',"$($new.Count) 封已滿一個工作日，尚未配對回信。點選通知區警示圖示查看。",[Windows.Forms.ToolTipIcon]::Info)
    }
}
function Update-Reminders7E([datetime]$now,[bool]$offline=$false){
    try{
        if($offline -or !$state.scopeInfo.checked -or $state.scopeInfo.failed -or $state.scopeInfo.checked -ne $state.scopeInfo.folders){
            Close-Reminder7E
            $script:notice7e='7E 等待完整掃描'
            $script:next7e=$null
            return
        }
        if($script:next7e -and $now -lt $script:next7e -and $now -ge $script:last7e -and !$state.scopeInfo.processed -and !$script:dirty7e){return}
        $days=Read-Calendar7E
        $result7=Get-Reminders7E $state.records $now $days
        $fresh=@()
        if(Test-Working7E $now $days){
            $fresh=@($result7.due|Where-Object {!$_.op.notified7e})
        }
        Show-Reminders7E $result7.due $fresh
        foreach($row7 in $fresh){$row7.op.notified7e=$now.ToString('s')}
        $script:notice7e="7E 到期 $($result7.due.Count)　計時 $($result7.waiting)　待確認 $($result7.unknown)"
        $script:last7e=$now
        $script:next7e=$now.AddMinutes(1)
        $script:dirty7e=$false
    }catch{
        Close-Reminder7E
        $script:notice7e='7E 提醒待重試'
        $script:next7e=$null
    }
}