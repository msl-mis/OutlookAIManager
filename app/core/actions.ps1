. (Join-Path $PSScriptRoot 'reply_files.ps1')
. (Join-Path $PSScriptRoot 'learning.ps1')
. (Join-Path $PSScriptRoot 'rules.ps1')
. (Join-Path $PSScriptRoot 'quality.ps1')
 . (Join-Path $PSScriptRoot '..\attachments\attachment.ps1')
. (Join-Path $PSScriptRoot '..\jobs\queue.ps1')
. (Join-Path $PSScriptRoot '..\drafts\deliver.ps1')
# Local AI reply text in the owner's tone (local_ai\tone). Missing or failing module keeps the templates.
try{. (Join-Path $PSScriptRoot '..\..\local_ai\tone\tone.ps1')}catch{}
# Outlook adapter. No sending, deletion or changes to original text.
function Save-Progress {
    $tmp="$db.tmp"
    [IO.File]::WriteAllText($tmp,($state|ConvertTo-Json -Depth 12 -Compress))
    [IO.File]::Move($tmp,$db,$true)
}
function Set-Label($source,$label) {
    if($settings.teamMode -and !$settings.labels){return}
    $palette=@{'待確認'=2;'待歸檔'=5;'待回覆'=1;'待轉發'=8;'待回覆及轉發'=9;'草稿需核對'=3}
    if(!$palette.ContainsKey($label)){throw 'Unexpected label'}
    $cat='業務｜'+$label
    $categories=$ctx.Categories
    $exists=$false
    foreach($c in $categories){if($c.Name -eq $cat){$exists=$true;break}}
    if(!$exists){$null=$categories.Add($cat,$palette[$label])}
    $keep=@()
    foreach($name in ([string]$source.Categories -split '[,;]')){
        $v=$name.Trim()
        if($v -and $v -notin @($palette.Keys|ForEach-Object {'業務｜'+$_})){$keep+=$v}
    }
    $sep=[cultureinfo]::CurrentCulture.TextInfo.ListSeparator
    $target=($keep+@($cat)) -join $sep
    if($source.Categories -cne $target){
        $before=$source.UnRead
        $source.Categories=$target
        $source.Save()
        if($before -ne $source.UnRead -or $source.Categories -notlike "*$cat*"){throw 'Label verification'}
    }
}
function Get-PhotoCount($mail,$profile){
    $mixed=$false
    $count=0
    $files=$mail.Attachments
    if($files.Count -gt 20){return 0}
    for($i=1;$i -le $files.Count;$i++){
        $file=$files.Item($i)
        try{if($file.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x7FFE000B')){continue}}catch{}
        $cid=''
        try{$cid=[string]$file.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x3712001F')}catch{}
        if($cid -and $mail.BodyFormat -eq 2 -and ([string]$mail.HTMLBody).Contains(('cid:'+$cid.Trim('<','>')),[StringComparison]::OrdinalIgnoreCase)){continue}
        $name=[string]$file.FileName
        if($name -match '\.pdf$'){$profile.hasPdf=$true;return 0}
        if($name -notmatch '\.(jpe?g|png|webp|bmp|tiff?)$'){$mixed=$true;continue}
        if($name -match 'logo|signature|簽名|^image0\d+\.' ){continue}
        $count++
    }
    if($mixed){return 0}
    return $count
}
function Get-Plan($mail,$key){
    $row=@{id=$key;time=$mail.ReceivedTime.ToString('s');subject=[string]$mail.Subject;sender='';address=Get-Smtp $mail;thread=''}
    $item=Get-DecisionInput $mail $row $own
    $OutputEncoding=[Text.UTF8Encoding]::new($false)
    $extra=@()
    if($script:enable7C){$extra+=@('--needs7c')}
    if($script:enable6E){
        $extra+=@('--smart')
        $item.assignmentRouting=$true
        if($item.attachments -and $item.direct -and !$item.blocked -and !$item.truncated -and $item.subject -match '詢價|询价|報價|报价|\b(inquiry|enquiry|RFQ|quotation)\b'){
            try{
                $profile=@{}
                $item.photos=Get-PhotoCount $mail $profile
                $item.hasPdf=[bool]$profile.hasPdf
            }catch{$item.photos=0}
        }
    }
    if($script:enable6F){
        $extra+=@('--history')
        try{$item.thread=[string]$mail.ConversationID}catch{$item.thread=''}
    }
    $result=($item|ConvertTo-Json -Compress -Depth 6) | & $python -B -I -X utf8 (Join-Path $PSScriptRoot 'compose.py') --rfq --tech --risk @extra
    if($LASTEXITCODE -ne 0){throw 'Local planning failed'}
    return ($result|ConvertFrom-Json -AsHashtable -DateKind String)
}
function Add-Intro($draft,$text){
    if($draft.BodyFormat -eq 2){
        $html=[string]$draft.HTMLBody
        $line=[Net.WebUtility]::HtmlEncode($text).Replace("`n",'<br>')
        $match=[regex]::Match($html,'(?is)<body\b[^>]*>')
        $at=$match.Index+$match.Length
        $draft.HTMLBody=$html.Insert($at,"<div>$line</div><br>")
    }elseif($draft.BodyFormat -in @(0,1)){
        $draft.Body=$text.Replace("`n","`r`n")+"`r`n`r`n"+$draft.Body
    }else{throw 'Rich text requires review'}
}
function Get-Tag($item){
    try{return [string]$item.UserProperties.Find('LocalBusinessDraftID',$true).Value}catch{return ''}
}
function Get-Existing($source){
    $verb=0
    try{$verb=$source.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x10810003')}catch{}
    if($verb -in 102,103,104){return $true}
    $escaped=$source.Subject.Replace("'","''")
    foreach($box in @($drafts,$aiDrafts,$sent)){
        foreach($m in $box.Items.Restrict("[Subject] = '$escaped'")){
            if($m.Class -eq 43 -and $m.CreationTime -ge $source.ReceivedTime){return $true}
        }
    }
    return $false
}
# 同一串往來有較新的來信，或本人已在這串回過信：舊的這封不再擬回覆，草稿只針對最新一封。
function Test-NewerInThread($source){
    try{
        $conv=[string]$source.ConversationID
        if(!$conv){return $false}
        $topic=([string]$source.ConversationTopic).Replace("'","''")
        foreach($box in @($source.Parent,$sent)){
            foreach($m in $box.Items.Restrict("[ConversationTopic] = '$topic'")){
                if($m.Class -ne 43 -or $m.EntryID -eq $source.EntryID -or [string]$m.ConversationID -ne $conv){continue}
                $when=if($box -eq $sent){$m.SentOn}else{$m.ReceivedTime}
                if($when -gt $source.ReceivedTime){return $true}
            }
        }
    }catch{}
    return $false
}
function Create-Prepared($source,$instruction,$entry){
    if($script:enable7F){Set-DraftPreference7F $source $instruction $entry}
    $kind=$instruction.kind
    $op=@{kind=$kind;token=[guid]::NewGuid().ToString('N');phase='preparing';started=(Get-Date).ToString('s')}
    if(!$settings.teamMode -or $settings.learning){Start-LearningRecord $op $source $instruction}
    if($script:enable7A){$entry.caseIndexed=$false;$op.team=$instruction.team}
    if($instruction.trigger7d){$op.trigger7d=$instruction.trigger7d}
    $entry.actions+=,$op
    Save-Progress
    if($kind -in @('reply','final')){
        $draft=$source.Reply()
        $expectedPeople=Set-ReplyPeople $draft $source
    }elseif($kind -eq 'forward'){
        $draft=$source.Forward()
        Set-ForwardRecipients $draft $instruction.team
    }else{throw 'Invalid draft'}
    Add-Intro $draft $instruction.text
    $draft.Subject=[string]$source.Subject
    if($draft.Subject -cne $source.Subject){throw 'Subject changed'}
    $property=$draft.UserProperties.Add('LocalBusinessDraftID',1,$false)
    $property.Value=$op.token
    $existingFiles=Get-FileCounts $draft
    $expectedFiles=Get-FileCounts $source $existingFiles $draft
    if($entry.smartFiles -and (Get-SmartFileKey $expectedFiles) -ne $entry.smartFiles){throw 'Source files changed'}
    $draft.Save()
    $op.phase='saved'
    $op.draftId=Get-Key $draft.EntryID
    Save-Progress
    $saved=$ctx.GetItemFromID($draft.EntryID,$drafts.StoreID)
    if(!$saved -or $saved.Sent -or $saved.Parent.EntryID -ne $drafts.EntryID -or
       $saved.Subject -cne $source.Subject -or (Get-Tag $saved) -ne $op.token -or
       ($kind -eq 'forward' -and !(Test-ForwardRecipients $saved $instruction.team))){throw 'Draft verification failed'}
    if($kind -in @('reply','final')){Assert-ReplyPeople $saved $expectedPeople}
    Assert-DraftFiles $saved $expectedFiles
    # Move only this newly saved, tagged draft. Reopen by its post-move ID.
    if(!$aiDrafts.EntryID -or $aiDrafts.StoreID -ne $drafts.StoreID -or $aiDrafts.Name -ne 'AI秘書'){throw 'Invalid draft destination'}
    $moved=$saved.Move($aiDrafts)
    if(!$moved.EntryID){throw 'Draft move not verified'}
    $op.phase='moved'
    $op.draftId=Get-Key $moved.EntryID
    Save-Progress
    $final=$ctx.GetItemFromID($moved.EntryID,$aiDrafts.StoreID)
    if(!$final -or $final.Sent -or $final.Parent.EntryID -ne $aiDrafts.EntryID -or
       $final.Subject -cne $source.Subject -or (Get-Tag $final) -ne $op.token -or
       ($kind -eq 'forward' -and !(Test-ForwardRecipients $final $instruction.team))){throw 'Final draft verification failed'}
    if($kind -in @('reply','final')){Assert-ReplyPeople $final $expectedPeople}
    Assert-DraftFiles $final $expectedFiles
    if($script:enable7D -and $kind -in @('reply','final')){$op.item7d=[string]$final.EntryID}
    $op.destination='AI秘書'
    if($script:enable7A){$op.verifiedAt=(Get-Date).ToString('s')}
    $op.phase='verified'
    Save-Progress
}
function Complete-Source($source,$entry){
    $entry.status='待歸檔'
    Set-Label $source '待歸檔'
    Save-Progress
    # Only an exact sender route explicitly configured for this store may move mail.
    $addr=Get-Smtp $source
    if(!$addr -or !$settings.routes.ContainsKey($addr) -or $source.Parent.EntryID -ne $inbox.EntryID){return}
    $route=$settings.routes[$addr]
    if(!$route.path -or !$route.folderHash){return}
    $dest=$inbox.Store.GetRootFolder()
    foreach($segment in $route.path){$dest=$dest.Folders.Item([string]$segment)}
    if($dest.DefaultItemType -ne 0 -or $dest.StoreID -ne $inbox.StoreID -or (Get-Key $dest.EntryID) -ne $route.folderHash){return}
    if($dest.EntryID -in @($aiDrafts.EntryID,$drafts.EntryID,$sent.EntryID,$inbox.EntryID,$ctx.GetDefaultFolder(3).EntryID,$ctx.GetDefaultFolder(4).EntryID,$ctx.GetDefaultFolder(23).EntryID)){return}
    $entry.status='歸檔前核對'
    Save-Progress
    $moved=$source.Move($dest)
    if($moved.Parent.EntryID -ne $dest.EntryID){throw 'Move verification failed'}
    $entry.status='已歸檔'
    $entry.newKey=Get-Key $moved.EntryID
    Save-Progress
}
function Save-RfqSummary($plan,$mail,$key,$entry){
    if($plan.rfqError){$entry.rfqStatus='解析失敗';return}
    if(!$plan.rfqSummary){return}
    try{
        $root=if($db -eq (Join-Path $PSScriptRoot 'progress.json')){
            Join-Path $base 'rfq\摘要'
        }else{Join-Path $topDir 'work\mock6a'}
        $date=$mail.ReceivedTime
        $dir=Join-Path $root $date.ToString('yyyy-MM-dd')
        $null=[IO.Directory]::CreateDirectory($dir)
        $file=$date.ToString('HHmmss')+'-'+(Get-Key $key).Substring(0,16)+'.txt'
        $domain=(Get-Smtp $mail).Split('@')[-1]
        $content="收件時間　$($date.ToString('yyyy-MM-dd HH:mm:ss'))`n寄件網域　$domain`n$($plan.rfqSummary)"
        $path=Join-Path $dir $file
        [IO.File]::WriteAllText("$path.tmp",$content,[Text.UTF8Encoding]::new($true))
        [IO.File]::Move("$path.tmp",$path,$true)
        $entry.rfqStatus='已整理'
        try{Add-RiskJob $plan $entry ($date.ToString('yyyy-MM-dd')) $file}
        catch{$entry.riskIssue=$true}
    }catch{$entry.rfqStatus='摘要儲存失敗'}
}
function Process-Source($mail,$key,$stableKey=''){
    $entry=@{stable=$stableKey;status='準備';actions=@();eid=$mail.EntryID;folder=$mail.Parent.EntryID;subjectHash=(Get-Key ('s'+$mail.Subject))}
    if($script:enable7A){
        try{$entry.caseEvidence=Get-CaseMeta $mail}catch{$entry.caseEvidence=@{}}
    }
    $state.records[$key]=$entry
    Save-Progress
    try{
        if($script:enable7B -and (Test-DirectFollowup $entry.caseEvidence)){
            Read-DepartmentReply $mail $entry
            return
        }
        $plan=Get-Plan $mail $key
        if($plan.personalRule){
            # 個人回覆規則：不擬草稿、不貼分類標籤，也不算進待確認
            $entry.status='依規則略過'
            $entry.ruleReason=[string]$plan.ruleReason
            Save-Progress
            return
        }
        if($script:enable7C -and $plan.needs7c){$entry.needs7c=$plan.needs7c}
        try{Add-TechSummary $plan $mail $entry}catch{$entry.techStatus='解析失敗'}
        if($script:enable6E -and $plan.smart){
            if(Test-SmartExisting $mail){
                $plan.smart=$null
                $plan.drafts=@()
                $plan.tag='待確認'
            }else{
                $entry.internalRfq=($plan.smart.photoInternal -or $plan.smart.internalPdf -or $plan.smart.assigned)
                $entry.smartKey=Get-SmartSourceKey $mail $entry.internalRfq
                $entry.smartFiles=Get-SmartFileKey (Get-FileCounts $mail)
                $entry.draftTicket=[guid]::NewGuid().ToString('N')
                if($plan.skipForward){$entry.skipForward=$true}
            }
        }
        Save-RfqSummary $plan $mail $key $entry
        if($entry.draftTicket){
            if($entry.riskIssue -or !$entry.jobName -or $entry.rfqStatus -ne '已整理'){throw 'Draft queue unavailable'}
            $entry.status='6E待建稿'
            Save-Progress
            return
        }
        if($plan.drafts.Count -and ((Get-Existing $mail) -or (Test-NewerInThread $mail))){
            $plan=@{tag='待確認';drafts=@()}
        }
        $entry.needed=$plan.drafts.Count
        if($plan.tag -eq '待歸檔'){Complete-Source $mail $entry;return}
        if($script:enable6E -and (Get-Command Get-AiReply -ErrorAction SilentlyContinue)){
            foreach($instruction in $plan.drafts){
                if($instruction.kind -eq 'reply'){$ai=Get-AiReply $mail $entry;if($ai){$instruction.text=$ai}}
            }
        }
        foreach($instruction in $plan.drafts){Create-Prepared $mail $instruction $entry}
        Set-Label $mail $plan.tag
        $entry.status=$plan.tag
        Save-Progress
    }catch{
        $entry.status='需核對'
        $entry.line=$_.InvocationInfo.ScriptLineNumber
        $entry.error=$_.Exception.GetBaseException().HResult.ToString('X8')
        try{Set-Label $mail '草稿需核對'}catch{}
        Save-Progress
    }
}
function Confirm-Sent {
    $waiting=@{}
    $caseByToken=@{}
    foreach($entry in $state.records.Values){
        if($entry.status -notin @('待回覆','待轉發','待回覆及轉發')){continue}
        foreach($op in $entry.actions){if($op.phase -eq 'verified'){$waiting[$op.token]=$op;$caseByToken[$op.token]=$entry}}
    }
    if(!$waiting.Count){return}
    $out=$sent.Items
    $out.Sort('[SentOn]',$true)
    $min=($waiting.Values.started|Sort-Object|Select-Object -First 1)
    for($i=1;$i -le $out.Count;$i++){
        $m=$out.Item($i)
        if($m.Class -ne 43 -or !$m.Sent){continue}
        if($m.SentOn -lt [datetime]$min){break}
        $tag=Get-Tag $m
        if($tag -and $waiting.ContainsKey($tag) -and (Get-Smtp $m) -in $own){
            $op=$waiting[$tag]
            if($op.phase -eq 'verified' -and $m.SentOn -ge [datetime]$op.started){
                if($script:enable7A){
                    try{$op.sentEvidence=Get-CaseMeta $m -SentCopy}catch{$op.sentEvidence=@{}}
                    $caseByToken[$tag].caseIndexed=$false
                }
                if($script:enable7B -and $op.kind -eq 'forward' -and $op.sentEvidence.mid){
                    try{$op.asked7b=Get-ForwardQuestions $m}catch{}
                }
                Record-SentDifference $op $m
                if($script:enable7E){
                    $script:dirty7e=$true
                    if($op.kind -eq 'forward' -and $op.sentEvidence.internalTo){
                        try{$op.copy7e=[string]$m.EntryID}catch{}
                    }
                }
                $op.phase='sent'
                $state.learningDirty=$true
            }
        }
    }
    foreach($entry in $state.records.Values){
        if($entry.status -notin @('待回覆','待轉發','待回覆及轉發')){continue}
        # B and C alone cannot authorize closing or archiving A. E requires later review.
        if($script:enable7A -and $entry.actions.Count){continue}
        if(!$entry.needed -or $entry.actions.Count -ne $entry.needed -or @($entry.actions|Where-Object phase -ne 'sent').Count){continue}
        try{
            $m=$ctx.GetItemFromID($entry.eid,$inbox.StoreID)
            if($m.Parent.EntryID -ne $entry.folder -or (Get-Key ('s'+$m.Subject)) -ne $entry.subjectHash){throw 'Source changed'}
            Complete-Source $m $entry
        }catch{$entry.status='歸檔需核對'}
    }
    Save-Progress
}