# Personal RUN_5 only. Never send, delete, or move a received item.
function Get-CheckedLetter7D($key,$r){
    if(!$r.eid -or (Get-Key $r.eid) -cne $key -or !$r.stable){throw 'Identity missing'}
    $m=$ctx.GetItemFromID($r.eid,$inbox.StoreID)
    if(!$m -or $m.Class -ne 43 -or $m.MessageClass -ne 'IPM.Note' -or $m.Permission -ne 0 -or $m.Sensitivity -ne 0 -or
       $m.EntryID -cne $r.eid -or $m.Parent.EntryID -cne $r.folder -or $m.Parent.StoreID -cne $inbox.StoreID -or
       (Get-Key ('s'+$m.Subject)) -cne $r.subjectHash -or (Get-StableKey $m) -cne $r.stable){throw 'Review original'}
    return $m
}
function Set-Review7D($op,$label){
    if(!$op.item7d -or $op.phase -ne 'verified'){return $false}
    try{
        $draft7=$ctx.GetItemFromID($op.item7d,$aiDrafts.StoreID)
        if($draft7.Sent -or $draft7.Parent.EntryID -ne $aiDrafts.EntryID -or $aiDrafts.Name -ne 'AI秘書' -or
           (Get-Key $draft7.EntryID) -cne $op.draftId -or (Get-Tag $draft7) -cne $op.token){return $false}
        $tags=@(([string]$draft7.Categories -split '[,;]')|ForEach-Object {$_.Trim()}|Where-Object {$_})
        if($label -notin $tags){
            $draft7.Categories=($tags+@($label)) -join [cultureinfo]::CurrentCulture.TextInfo.ListSeparator
            $draft7.Save()
        }
        $op.review7d=$label
        return $true
    }catch{return $false}
}
function Invoke-Review7D($trigger){
    $d=$state.records[$trigger]
    $parent7=$d.caseEvidence.parent
    if(!$parent7 -or !(Test-DirectFollowup $d.caseEvidence)){throw 'Unverified trigger'}
    $keys7=@(foreach($k in $state.records.Keys){
        foreach($op in $state.records[$k].actions){
            if($op.kind -eq 'forward' -and $op.phase -eq 'sent' -and $op.sentEvidence.mid -ceq $parent7){$k}
        }
    })
    if($keys7.Count -ne 1){throw 'Case ambiguous'}
    $key7=$keys7[0]
    $r=$state.records[$key7]
    if(!$r.needs7c -or $r.status -notin @('待回覆','待轉發','待回覆及轉發')){return '原信待核對'}
    $parents=@{}
    foreach($op in $r.actions){
        if($op.kind -eq 'final'){
            if($op.phase -eq 'verified' -and $op.trigger7d -ne $trigger){
                $null=Set-Review7D $op '業務｜有新回信請重核'
            }
            return '已有正式稿，請核對'
        }
        if($op.phase -notin @('verified','sent')){return '舊稿待核對'}
        if($op.kind -eq 'forward'){
            if($op.phase -ne 'sent' -or !$op.sentEvidence.mid){return '轉發寄出待核對'}
            $parents[$op.sentEvidence.mid]=$true
        }
    }
    $source7=Get-CheckedLetter7D $key7 $r
    $row7=@{id=$key7;time=$source7.ReceivedTime.ToString('s');subject=[string]$source7.Subject;sender='';address=Get-Smtp $source7;thread=''}
    $a=Get-DecisionInput $source7 $row7 $own
    if(!$a.direct -or $a.blocked -or $a.truncated -or !$a.address -or $a.address -in $own){return '原信待核對'}
    $replies=@{}
    foreach($k in $state.records.Keys){
        $entry7=$state.records[$k]
        if(!$entry7.reply7b -or !$entry7.caseEvidence.parent -or !$parents.ContainsKey($entry7.caseEvidence.parent)){continue}
        if($replies.Count -ge 8){return '多封回信待核對'}
        $m=Get-CheckedLetter7D $k $entry7
        $meta=Get-CaseMeta $m
        if(!(Test-DirectFollowup $meta) -or $meta.parent -cne $entry7.caseEvidence.parent -or $meta.sender -cne $entry7.caseEvidence.sender){throw 'Evidence changed'}
        $body7=[string]$m.Body
        if($body7.Length -gt 20000){return '回信過長待核對'}
        $replies[$k]=@{text=$body7;files=($m.Attachments.Count -gt 0)}
    }
    $packet7=@{store=$state.store;source=$key7;trigger=$trigger;original=@{body=$a.body;subject=$a.subject;direct=$true;attachments=$a.attachments};replies=$replies}
    $OutputEncoding=[Text.UTF8Encoding]::new($false)
    $answer7=($packet7|ConvertTo-Json -Depth 6 -Compress)| & $python -I -B -X utf8 (Join-Path $base 'planner\planner.py')
    if($LASTEXITCODE -ne 0){throw 'Planner unavailable'}
    $plan7=$answer7|ConvertFrom-Json -AsHashtable -DateKind String
    if(!$plan7.status){throw 'Missing plan'}
    foreach($seen7 in $replies.Keys){
        if($seen7 -ne $trigger -and $state.records[$seen7].pending7d){
            $state.records[$seen7].pending7d=$false
            $state.records[$seen7].status7d='合併核對'
        }
    }
    $made7=0
    foreach($instruction7 in $plan7.drafts){
        if(!$instruction7.text -or $instruction7.kind -notin @('final','forward')){throw 'Invalid draft plan'}
        if($instruction7.kind -eq 'forward'){
            if($instruction7.team -notin @('工程','生管','品保')){throw 'Unknown team'}
            if(@($r.actions|Where-Object {$_.trigger7d -and $_.team -eq $instruction7.team}).Count){continue}
        }
        $instruction7.trigger7d=$trigger
        Create-Prepared $source7 $instruction7 $r
        $new7=$r.actions[-1]
        if($new7.phase -ne 'verified' -or $new7.destination -ne 'AI秘書'){throw 'Draft not verified'}
        $made7++
        if($instruction7.kind -eq 'final'){
            foreach($prior in $r.actions){
                if($prior.kind -eq 'reply' -and $prior.phase -eq 'verified'){
                    $prior.obsolete7d=$true
                    if(!(Set-Review7D $prior '業務｜收悉稿不再適用')){$plan7.status='正式稿已建，收悉稿標示待核對'}
                }
            }
        }
    }
    if($plan7.drafts.Count -and !$made7){return '已追問，待核對'}
    return $plan7.status
}
function Complete-Review7D {
    if(!$script:enable7D -or $state.scopeInfo.failed){return}
    $trigger=$null
    foreach($k in $state.records.Keys){
        $r=$state.records[$k]
        if(!$r.caseIndexed){return}
        if($r.pending7d -and !$trigger){$trigger=$k}
    }
    if(!$trigger){return}
    $pending=$state.records[$trigger]
    try{$result7=Invoke-Review7D $trigger}
    catch{$result7='建稿待核對';$pending.line7d=$_.InvocationInfo.ScriptLineNumber}
    $pending.pending7d=$false
    $pending.status7d=[string]$result7
    $script:notice7d='7D '+$pending.status7d
    Save-Progress
}