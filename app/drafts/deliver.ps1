# The worker never gets Outlook access. Only the foreground RUN_5 adapter creates drafts.
function Get-SmartFileKey($counts) {
    $parts=@(foreach($k in ($counts.Keys | Sort-Object)){(Get-Key $k)+'='+$counts[$k]})
    return Get-Key ('files|'+($parts -join ';'))
}
function Get-SmartSourceKey($mail,$internalRfq=$false){
    $sender=Get-Smtp $mail
    $row=@{id='source';time=$mail.ReceivedTime.ToString('s');subject=[string]$mail.Subject;sender='';address=$sender;thread=''}
    $item=Get-DecisionInput $mail $row $own
    $requiredOrigin=if($internalRfq){'internal'}else{'external'}
    if($item.blocked -or !$item.direct -or $item.truncated -or $item.origin -ne $requiredOrigin){throw 'Source eligibility changed'}
    $addresses=@(foreach($p in $mail.Recipients){
        if($p.Type -in 1,2){[string]$p.Type+'|'+(Get-VisibleSmtp $p)}
    })
    return Get-Key (@($sender,$row.time,$row.subject,$item.body,$item.attachments,($addresses -join ';'))|ConvertTo-Json -Compress)
}
function Test-SmartExisting($mail){
    if(Get-Existing $mail){return $true}
    $topic=[string]$mail.ConversationTopic
    if(!$topic){$topic=[string]$mail.Subject}
    $safe=$topic.Replace("'","''")
    foreach($box in @($drafts,$aiDrafts,$sent)){
        foreach($m in $box.Items.Restrict("[ConversationTopic] = '$safe'")){
            if($m.Class -eq 43 -and $m.CreationTime -ge $mail.ReceivedTime){return $true}
        }
    }
    return $false
}
function Complete-SmartDrafts {
    $dir=Get-RiskDirectory
    $processed=0
    foreach($entry in $state.records.Values){
        if($entry.status -ne '6E待建稿' -or $entry.actions.Count -ne 0){continue}
        if($processed -ge 2){break}
        $mail=$null
        $ready=$null
        try{
            if($entry.draftTicket -notmatch '^[a-f0-9]{32}$'){throw 'Bad draft key'}
            $ready=Join-Path $dir ($entry.draftTicket+'.ready')
            if(!(Test-Path -LiteralPath $ready)){
                if($entry.jobName -notmatch '^\d{4}-\d\d-\d\d_\d{6}-[a-f0-9]{16}\.json$'){throw 'Bad job key'}
                if(Test-Path -LiteralPath (Join-Path $dir $entry.jobName)){continue}
                if(!(Test-Path -LiteralPath $ready)){throw 'Missing draft task'}
            }
            $processed++
            $data=Get-Content -LiteralPath $ready -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String
            $mail=$ctx.GetItemFromID($entry.eid,$inbox.StoreID)
            if(!$mail -or $mail.Parent.EntryID -ne $entry.folder -or $mail.EntryID -ne $entry.eid){throw 'Mail moved'}
            if((Get-SmartSourceKey $mail ($entry.internalRfq -or $entry.photoInternal)) -ne $entry.smartKey -or (Test-SmartExisting $mail)){
                $entry.status='待確認'
                $entry.smartCheck='原信或處理狀態已變更'
                Save-Progress
                continue
            }
            if(!$data.reply -or !$data.engineering -or $data.ticket -cne $entry.draftTicket -or
               $data.reply.Length -gt 4000 -or $data.engineering.Length -gt 15000){throw 'Review draft text'}
            # 個人回覆規則勾了「不擬轉發」：只建回覆草稿
            $noForward=[bool]$entry.skipForward
            $entry.needed=if($noForward){1}else{2}
            $entry.status='準備'
            Save-Progress
            Create-Prepared $mail @{kind='reply';team='';text=[string]$data.reply} $entry
            if(!$noForward){Create-Prepared $mail @{kind='forward';team='工程';text=[string]$data.engineering} $entry}
            $label=if($noForward){'待回覆'}else{'待回覆及轉發'}
            Set-Label $mail $label
            $entry.status=$label
            $entry.smartBuilt=$true
            Save-Progress
        }catch{
            $entry.status='需核對'
            $entry.line=$_.InvocationInfo.ScriptLineNumber
            $entry.error=$_.Exception.GetBaseException().HResult.ToString('X8')
            if($mail){try{Set-Label $mail '草稿需核對'}catch{}}
            Save-Progress
        }finally{
            if($script:enable7A -and $entry.status -ne '6E待建稿'){$entry.caseIndexed=$false}
            if($ready -and $entry.status -ne '6E待建稿' -and (Test-Path -LiteralPath $ready)){
                [IO.File]::Delete($ready)
            }
        }
    }
}
