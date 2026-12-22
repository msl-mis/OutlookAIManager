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
# 同交談主題的信很多（例如「詢價」），所以每封都要用來源識別碼或交談識別碼確認，不能只看主題。
function Test-SmartExisting($mail,$ignore=@()){
    if(Get-Existing $mail $ignore){return $true}
    $topic=[string]$mail.ConversationTopic
    if(!$topic){$topic=[string]$mail.Subject}
    $safe=$topic.Replace("'","''")
    $info=Get-HandledContext $mail $ignore
    foreach($box in @($drafts,$aiDrafts,$sent)){
        foreach($m in $box.Items.Restrict("[ConversationTopic] = '$safe'")){
            if(Test-HandledItem $m $mail $info){return $true}
        }
    }
    return $false
}
function Complete-SmartDrafts {
    $dir=Get-RiskDirectory
    $processed=0
    $now=Get-Date
    foreach($entry in @($state.records.Values)){
        # 第一次建稿，或之前暫時失敗、已到重試時間的那一組
        $resume=Test-RetryDue $entry 'smart' $now
        if(!$resume -and $entry.status -ne '6E待建稿'){continue}
        if(!$resume -and $entry.actions.Count -ne 0){continue}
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
            # 接續：已驗證的草稿保留；沒建成的作廢；存了一半的轉人工核對
            if($resume){Resume-Actions $mail $entry;Save-Progress}
            if((Get-SmartSourceKey $mail ($entry.internalRfq -or $entry.photoInternal)) -ne $entry.smartKey -or (Test-SmartExisting $mail (Get-OwnTokens $entry))){
                if($entry.actions.Count){throw 'Partial draft needs review'}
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
            # 兩封視為同一組：已完成的不重建，只補缺少的那封
            if(!(Test-DoneKind $entry 'reply')){Create-Prepared $mail @{kind='reply';team='';text=[string]$data.reply} $entry}
            if(!$noForward -and !(Test-DoneKind $entry 'forward' '工程')){Create-Prepared $mail @{kind='forward';team='工程';text=[string]$data.engineering} $entry}
            if(@($entry.actions|Where-Object {$_.phase -in @('verified','sent')}).Count -ne $entry.needed){throw 'Draft verification failed'}
            # 兩封都驗證完成，才貼最終標籤
            $label=if($noForward){'待回覆'}else{'待回覆及轉發'}
            Set-Label $mail $label
            $entry.status=$label
            $entry.smartBuilt=$true
            Clear-RetryState $entry
            Save-Progress
        }catch{
            Set-Failure $entry $_ $mail 'smart'
        }finally{
            if($script:enable7A -and $entry.status -ne '6E待建稿'){$entry.caseIndexed=$false}
            # 還要重試的，保留 .ready 工作檔
            if($ready -and $entry.status -notin @('6E待建稿','待重試') -and (Test-Path -LiteralPath $ready)){
                [IO.File]::Delete($ready)
            }
        }
    }
}
