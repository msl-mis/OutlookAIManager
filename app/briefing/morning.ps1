# Unsent private morning digest for the verified personal store only.
$script:briefRoot=$PSScriptRoot
$script:briefStatus='早報待結算'
function Resolve-BriefFolder {
    if(!$inbox.StoreID -or (Get-Key $inbox.StoreID) -ne $settings.store -or $state.store -ne $settings.store){throw 'Mailbox mismatch'}
    $root7=$inbox.Store.GetRootFolder()
    $name7='AI秘書早報'
    if($state.briefFolder){
        $dest7=$ctx.GetFolderFromID($state.briefFolder,$inbox.StoreID)
    }else{
        $folders7=@(foreach($child7 in $root7.Folders){if($child7.Name -ceq $name7){$child7}})
        if($folders7.Count -gt 1){throw 'Duplicate morning folder'}
        if($folders7.Count){$dest7=$folders7[0]}else{$dest7=$root7.Folders.Add($name7,6)}
    }
    if(!$dest7.EntryID -or $dest7.Name -cne $name7 -or $dest7.DefaultItemType -ne 0 -or
       $dest7.StoreID -ne $inbox.StoreID -or $dest7.Parent.EntryID -ne $root7.EntryID -or
       $dest7.EntryID -in @($inbox.EntryID,$drafts.EntryID,$aiDrafts.EntryID,$sent.EntryID)){throw 'Invalid morning folder'}
    $state.briefFolder=$dest7.EntryID
    return $dest7
}
# 早報上的每一封信：用原信代碼回 Outlook 讀主旨，並核對和當初處理的是同一個主旨。
# 原信找不到時改看 AI秘書 裡同一封信的草稿（草稿主旨和原信相同）；都找不到就保留「讀不到」的說明。
function Get-BriefSubject([string]$source7){
    $entry7=$state.records[$source7]
    if(!$entry7 -or !$entry7.subjectHash){return ''}
    # movedEid：本人把信移到其他資料夾後的新代碼
    $ids7=@($entry7.eid,$entry7.movedEid)+@(foreach($op7 in @($entry7.actions)){if($op7){$op7.item7d}})
    foreach($id7 in $ids7){
        if(!$id7){continue}
        try{
            $m7=$ctx.GetItemFromID($id7,$inbox.StoreID)
            if($m7 -and (Get-Key ('s'+$m7.Subject)) -ceq $entry7.subjectHash){
                $text7=([string]$m7.Subject -replace '\s+',' ').Trim()
                if(!$text7){return '（無主旨）'}
                return $text7
            }
        }catch{
            # Outlook 一時忙碌：整份早報稍後再建，不要留下空的主旨
            if((Get-ErrorInfo $_).category -eq 'outlook_busy'){throw}
        }
    }
    return ''
}
function Add-BriefSubjects([string]$html7){
    $page7=[Text.StringBuilder]::new()
    $at7=0
    foreach($hit7 in [regex]::Matches($html7,'<!--mail:([0-9A-Fa-f]{64})-->(.*?)<!--/mail-->')){
        [void]$page7.Append($html7.Substring($at7,$hit7.Index-$at7))
        $text7=Get-BriefSubject $hit7.Groups[1].Value
        if($text7){$text7=[Net.WebUtility]::HtmlEncode($text7)}else{$text7=$hit7.Groups[2].Value}
        [void]$page7.Append($text7)
        $at7=$hit7.Index+$hit7.Length
    }
    [void]$page7.Append($html7.Substring($at7))
    return $page7.ToString()
}
function Get-BriefContent([datetime]$today){
    $morning7=$today.ToString('yyyy-MM-dd')
    $day7=$today.AddDays(-1).ToString('yyyy-MM-dd')
    $html7=[IO.File]::ReadAllText((Join-Path $script:briefRoot '早報預覽.html'))
    $expected7=$today.ToString('yyyy 年 MM 月 dd 日')
    $cutoff7=$today.AddDays(-1).ToString('yyyy 年 MM 月 dd 日')
    if(!$html7.Contains("業務早報") -or !$html7.Contains($expected7) -or !$html7.Contains("統計截至 $cutoff7")){throw 'Report date mismatch'}
    return @{subject="AI秘書早報｜$morning7｜案件總結與個人化學習";html=(Add-BriefSubjects $html7)}
}
function Test-BriefItem($m,$id7,$subject7){
    if(!$m -or $m.Class -ne 43 -or $m.Sent -or $m.Subject -cne $subject7 -or $m.Recipients.Count -ne 0 -or $m.Attachments.Count -ne 0){return $false}
    return ([string]$m.UserProperties.Find('LocalMorningBrief', $true).Value -ceq $id7)
}
function Save-BriefItem($dest7,$body7,$id7){
    $topic7=$body7.subject
    $existing7=@()
    foreach($box7 in @($dest7,$drafts)){
        foreach($m7 in $box7.Items.Restrict("[Subject] = '$topic7'")){
            if(!(Test-BriefItem $m7 $id7 $topic7)){throw 'Existing subject needs review'}
            $existing7+=,$m7
        }
    }
    if($existing7.Count -gt 1){throw 'Ambiguous brief'}
    if($existing7.Count){$saved7=$existing7[0]}
    else{
        $new7=$dest7.Items.Add('IPM.Note')
        $new7.Subject=$topic7
        $new7.BodyFormat=2
        $new7.HTMLBody=$body7.html
        $new7.UnRead=$true
        $tag7=$new7.UserProperties.Add('LocalMorningBrief',1,$false)
        $tag7.Value=$id7
        if($new7.Sent -or $new7.Recipients.Count -ne 0 -or $new7.Attachments.Count -ne 0){throw 'Unexpected item'}
        $new7.Save()
        $saved7=$ctx.GetItemFromID($new7.EntryID,$dest7.StoreID)
    }
    if(!(Test-BriefItem $saved7 $id7 $topic7) -or $saved7.Parent.StoreID -ne $dest7.StoreID){throw 'Check saved digest'}
    if($saved7.Parent.EntryID -eq $drafts.EntryID){$saved7=$saved7.Move($dest7)}
    $check7=$ctx.GetItemFromID($saved7.EntryID,$dest7.StoreID)
    if(!(Test-BriefItem $check7 $id7 $topic7) -or $check7.Parent.EntryID -ne $dest7.EntryID -or $check7.Parent.StoreID -ne $dest7.StoreID){throw 'Digest destination mismatch'}
    if(!$existing7.Count -and !$check7.UnRead){$check7.UnRead=$true;$check7.Save()}
}
function Update-MorningBrief {
    $today7=[datetime]::UtcNow.AddHours(8).Date
    $key7=$today7.ToString('yyyy-MM-dd')
    if($state.briefDay -eq $key7){$script:briefStatus='早報已存入 AI秘書早報';return}
    if($script:briefRetry -and (Get-Date) -lt $script:briefRetry){return}
    try{
        $dest7=Resolve-BriefFolder
        if($state.settled7f -ne $key7 -or $state.repair7f -or $state.scopeInfo.failed -or !$state.scopeInfo.checked -or $offline7){
            $script:briefStatus='早報待結算'
            $script:briefRetry=(Get-Date).AddMinutes(1)
            return
        }
        $body7=Get-BriefContent $today7
        Save-BriefItem $dest7 $body7 (Get-Key ('brief|'+$state.store+'|'+$key7))
        $state.briefDay=$key7
        Save-Progress
        $script:briefStatus='早報已存入 AI秘書早報'
    }catch{
        $script:briefRetry=(Get-Date).AddMinutes(3)
        $script:briefStatus='早報待重試'
    }
}