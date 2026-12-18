# Only metadata from messages already accessed by RUN_5. No mailbox enumeration.
function Get-CaseHeaderHash($mail,[string]$tag){
    foreach($type in '001F','001E'){
        try{
            $value=([string]$mail.PropertyAccessor.GetProperty("http://schemas.microsoft.com/mapi/proptag/0x$tag$type")).Trim()
            if($value -match '^<[^<>\s]{1,800}@[^<>\s]{1,180}>$'){return Get-Key ('message|'+$value)}
        }catch{}
    }
    return $null
}
function Get-CaseMeta($mail,[switch]$SentCopy){
    if($mail.Class -ne 43 -or $mail.MessageClass -ne 'IPM.Note' -or $mail.Sensitivity -ne 0 -or $mail.Permission -ne 0){return @{}}
    $a=@{mid=Get-CaseHeaderHash $mail '1035'}
    try{if($mail.ConversationID){$a.conversation=Get-Key ('conversation|'+$mail.ConversationID)}}catch{}
    if($SentCopy){$a.time=$mail.SentOn.ToString('s')}
    else{
        $a.received=$mail.ReceivedTime.ToString('s')
        $a.parent=Get-CaseHeaderHash $mail '1042'
        $addr=Get-Smtp $mail
        $domains=@($own|ForEach-Object {$_.Split('@')[-1]})
        $a.internal=[bool]($addr -and $addr -notin $own -and $addr.Split('@')[-1] -in $domains)
        if($addr){$a.sender=Get-Key $addr.ToLowerInvariant()}
        $a.direct=$false
        if(!$a.parent -or !$a.internal){return $a}
    }
    $internal7=$false
    $uncertain7=$false
    if($SentCopy -and $script:enable7E){
        $domains=@($own|ForEach-Object {$_.Split('@')[-1]})
    }
    $people=[Collections.Generic.List[string]]::new()
    foreach($person in $mail.Recipients){
        if($person.Type -notin 1,2){continue}
        try{$smtp=Get-VisibleSmtp $person}catch{$uncertain7=$true;continue}
        if(!$SentCopy){
            if($person.Type -eq 1 -and $smtp -in $own){$a.direct=$true;break}
        }elseif($smtp -notin $own){
            if($script:enable7E){
                if($smtp.Split('@')[-1] -notin $domains){$uncertain7=$true}
                elseif($person.Type -eq 1){$internal7=$true}
            }
            $people.Add((Get-Key $smtp.ToLowerInvariant()))
            if($people.Count -ge 80){$uncertain7=$true;break}
        }
    }
    if($SentCopy){$a.people=$people.ToArray();if($script:enable7E){$a.internalTo=($internal7 -and !$uncertain7)}}
    return $a
}
function Sync-CaseLedger {
    if(!$script:enable7A){return}
    if($script:caseRetry -and (Get-Date) -lt $script:caseRetry){return}
    try{
        $dir=Join-Path $base 'phase7a'
        if(!(Test-Path -LiteralPath (Join-Path $dir 'cases.sqlite3'))){
            foreach($r in $state.records.Values){$r.caseIndexed=$false}
        }
        $batch=@{}
        foreach($key in $state.records.Keys){
            $r=$state.records[$key]
            if($r.caseIndexed){continue}
            $ops=@(foreach($op in $r.actions){
                @{kind=$op.kind;team=$op.team;token=$op.token;started=$op.started;phase=$op.phase;draftId=$op.draftId;sentTime=$op.sentTime;sentDay=$op.sentDay;verifiedAt=$op.verifiedAt;sentEvidence=$op.sentEvidence;asked7b=$op.asked7b;trigger7d=$op.trigger7d}
            })
            $batch[$key]=@{actions=$ops;subjectHash=$r.subjectHash;stable=$r.stable;smartFiles=$r.smartFiles;caseEvidence=$r.caseEvidence;reply7b=$r.reply7b;needs7c=$r.needs7c;rfqStatus=$r.rfqStatus;draftTicket=[bool]$r.draftTicket}
            if($batch.Count -ge 40){break}
        }
        if(!$batch.Count -and (Test-Path -LiteralPath (Join-Path $dir 'cases.sqlite3'))){return}
        $OutputEncoding=[Text.UTF8Encoding]::new($false)
        $packet=@{store=$state.store;records=$batch;with7b=[bool]$script:enable7B}|ConvertTo-Json -Compress -Depth 10
        $answer=$packet| & $python -I -B -X utf8 (Join-Path $dir 'ledger.py') --pipe
        if($LASTEXITCODE -ne 0){throw '7A sync failed'}
        $totals=$answer|ConvertFrom-Json -AsHashtable
        if($null -eq $totals.rows){throw '7A status unavailable'}
        foreach($key in $batch.Keys){
            if($script:enable7F){Register-Evidence7F $state.records[$key]}
            $state.records[$key].caseIndexed=$true
        }
        $state.caseTotals=$totals
        $script:caseNotice="7A 案件 $($totals.A)　回信關聯 $($totals.D)　7B 待覆核 $([int]$totals.review)　受阻或衝突 $([int]$totals.blocked)　7C 待核對項目 $([int]$totals.gaps)　原信待核對 $([int]$totals.unknown)"
    }catch{
        $script:caseRetry=(Get-Date).AddMinutes(2)
        $script:caseNotice='7A 索引待重試'
    }
}