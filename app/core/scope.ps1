# One delivery store, mail folders only. Do not follow shortcuts into other stores.
function Test-ExcludedName([string]$name){
    if($name.Trim() -eq 'AI秘書早報'){return $true}
    return ($name.Trim() -match '^(?:寄件備份|寄件匣|寄件箱|已寄件|已寄出(?:郵件)?|已發送(?:郵件)?|已传送邮件|已发送邮件|草稿匣?|草稿箱|垃圾(?:電子)?郵件|垃圾邮件|垃圾桶|刪除的郵件|已刪除(?:的郵件|郵件)?|已删除邮件|已刪除的項目|待寄郵件|同步處理問題|同步問題|衝突|本機失敗|伺服器失敗|交談記錄|搜尋資料夾|搜索文件夹|RSS ?(?:摘要|訂閱|訂閱源)|Sent(?: Items| Mail| Messages)?|Outbox|Drafts?|Deleted(?: Items| Messages)?|Trash|Spam|Junk(?: E-?mail| Mail)?|Sync Issues|Conflicts|Local Failures|Server Failures|Search Folders|Conversation History|RSS Feeds|Recoverable Items|Quick Step Settings|Yammer Root|Scheduled|PersonMetadata|Social Activity Notifications|Audits|Deletions|Purges)$|(?:封存|歸檔歷史|歷史備份|存档|(?:^|[\s_\-])archives?(?:$|[\s_\-0-9]))')
}
function Test-ArchiveName([string]$name){return ($name -match '封存|歸檔|歷史備份|存档|archive')}
function Add-MailBranch($node,$tree){
    try{
        $id=[string]$node.EntryID
        if(!$id -or $node.StoreID -ne $inbox.StoreID -or $tree.seen.ContainsKey($id)){return}
        $tree.seen[$id]=$true
        if($tree.excluded.ContainsKey($id) -or ($id -ne $inbox.EntryID -and (Test-ExcludedName $node.Name) -and !($tree.everything -and (Test-ArchiveName $node.Name)))){
            $tree.skipped++;return
        }
        if($node.DefaultItemType -eq 0){
            $tree.boxes.Add($node)
        }
        foreach($child in $node.Folders){Add-MailBranch $child $tree}
    }catch{$tree.errors++}
}
# -Everything：不管監控範圍，列出所有可能放信的資料夾（含封存），只用來尋找被移走的信。
function Read-MailTree([switch]$Everything) {
    $store=$inbox.Store
    $tree=@{boxes=[Collections.Generic.List[object]]::new();excluded=@{};seen=@{};skipped=0;errors=0;everything=[bool]$Everything}
    if($aiDrafts){$tree.excluded[$aiDrafts.EntryID]=$true}
    $tree.excluded[$drafts.EntryID]=$true
    $tree.excluded[$sent.EntryID]=$true
    foreach($special in @(3,4,23,19,20,21,22,25)){
        try{
            $item=$store.GetDefaultFolder($special)
            if($item -and $item.EntryID){$tree.excluded[$item.EntryID]=$true}
        }catch{}
    }
    try{foreach($search in $store.GetSearchFolders()){$tree.excluded[$search.EntryID]=$true}}catch{}
    $tree.boxes.Add($inbox)
    $tree.seen[$inbox.EntryID]=$true
    if(!$Everything -and $settings.teamMode -and !$settings.allFolders){return $tree}
    foreach($child in $inbox.Folders){Add-MailBranch $child $tree}
    foreach($child in $store.GetRootFolder().Folders){Add-MailBranch $child $tree}
    return $tree
}
function Get-StableKey($m){
    $internet=''
    try{$internet=[string]$m.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x1035001F')}catch{}
    if(!$internet){
        try{$internet=[string]$m.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x1035001E')}catch{}
    }
    $sender=Get-Smtp $m
    if($internet -and $internet.Trim()){return Get-Key ('mid|'+$sender+'|'+$internet.Trim())}
    return Get-Key ('fallback|'+$sender+'|'+$m.ReceivedTime.ToString('o')+'|'+$m.SentOn.ToString('o')+'|'+$m.Subject)
}
function Get-RecentIds($box,$from,$until){
    # Read only identifiers plus dates in descending order, never open an old message.
    $table=$box.GetTable()
    $table.Columns.RemoveAll()
    $null=$table.Columns.Add('EntryID')
    $null=$table.Columns.Add('ReceivedTime')
    $table.Sort('ReceivedTime',$true)
    while(!$table.EndOfTable){
        $row=$table.GetNextRow()
        $time=$row.Item('ReceivedTime')
        if($time -isnot [datetime]){throw 'Date field unavailable'}
        if($time -le $from){break}
        if($time -le $until){[string]$row.Item('EntryID')}
    }
}
function Read-RecentIds($box,$from,$until){
    try{
        $ids=@(Get-RecentIds $box $from $until)
        return $ids
    }catch{
        # Some PST providers cannot expose ReceivedTime through Table.
        $items=$box.Items
        $items.Sort('[ReceivedTime]',$true)
        $total=$items.Count
        for($index=1;$index -le $total;$index++){
            $message=$items.Item($index)
            if($message.Class -ne 43){continue}
            $when=$message.ReceivedTime
            if(!$when){throw 'Date missing'}
            if($when -le $from){break}
            if($when -le $until){[string]$message.EntryID}
        }
    }
}
function Scan-BusinessFolders($now){
    if(!$state.scopeStart){
        $state.scopeStart=$now.ToString('o')
        $state.folderTimes=@{}
        Save-Progress
    }
    $activation=[datetime]$state.scopeStart
    $tree=Read-MailTree
    if($script:enable6F){$script:historyTree=$tree}
    $stable=@{}
    $moved=@{}
    foreach($record in $state.records.Values){
        if($record.stable){$stable[$record.stable]=$true}
        if($record.newKey){$moved[$record.newKey]=$true}
    }
    $processed=0
    $success=0
    $failures=$tree.errors
    $ids=@{}
    foreach($box in $tree.boxes){
        try{
            $folderKey=Get-Key $box.EntryID
            $from=$activation
            if($state.folderTimes[$folderKey]){
                $prior=([datetime]$state.folderTimes[$folderKey]).AddHours(-24)
                if($prior -gt $from){$from=$prior}
            }
            $batch=@(Read-RecentIds $box $from $now)
            foreach($eid in $batch){
                if(!$eid){continue}
                $key=Get-Key $eid
                if($state.records.ContainsKey($key) -or $moved.ContainsKey($key) -or $ids.ContainsKey($key)){continue}
                $m=$ctx.GetItemFromID($eid,$inbox.StoreID)
                if(!$m -or $m.Class -ne 43 -or !$m.ReceivedTime -or $m.ReceivedTime -le $activation -or $m.ReceivedTime -gt $now){continue}
                if($m.Parent.StoreID -ne $inbox.StoreID -or $m.Parent.EntryID -ne $box.EntryID -or $m.EntryID -ne $eid){continue}
                if((Get-Smtp $m) -in $own){continue}
                $fingerprint=Get-StableKey $m
                if($stable.ContainsKey($fingerprint)){continue}
                $ids[$key]=$true
                Process-Source $m $key $fingerprint
                $stable[$fingerprint]=$true
                $processed++
            }
            $state.folderTimes[$folderKey]=$now.ToString('o')
            $success++
        }catch{
            $failures++
            $state.scopeError=@{line=$_.InvocationInfo.ScriptLineNumber;code=$_.Exception.GetBaseException().HResult.ToString('X8')}
        }
    }
    $state.scopeInfo=@{folders=$tree.boxes.Count;checked=$success;skippedBranches=$tree.skipped;failed=$failures;processed=$processed}
    Save-Progress
}
function Find-AiDestination($parent,$list,$skip){
    foreach($child in $parent.Folders){
        if($child.StoreID -ne $inbox.StoreID -or $skip.ContainsKey($child.EntryID)){continue}
        if($child.Name -eq 'AI秘書'){$list.Add($child);continue}
        if($child.EntryID -ne $drafts.EntryID -and (Test-ExcludedName $child.Name)){continue}
        Find-AiDestination $child $list $skip
    }
}
function Resolve-AiDestination {
    if($state.aiDraftFolder){
        $dest=$ctx.GetFolderFromID($state.aiDraftFolder,$inbox.StoreID)
    }else{
        $root=$inbox.Store.GetRootFolder()
        $skip=@{}
        $skip[$sent.EntryID]=$true
        foreach($special in @(3,4,23,19,20,21,22,25)){
            try{$f=$inbox.Store.GetDefaultFolder($special);if($f.EntryID){$skip[$f.EntryID]=$true}}catch{}
        }
        try{foreach($search in $inbox.Store.GetSearchFolders()){$skip[$search.EntryID]=$true}}catch{}
        $choices=[Collections.Generic.List[object]]::new()
        Find-AiDestination $root $choices $skip
        # 有多個時，沿用信箱最上層那個（安裝程式預設建在這裡）；最上層沒有或不只一個才請使用者核對。
        if($choices.Count -gt 1){$top=@($choices|Where-Object{$_.Parent.EntryID -eq $root.EntryID});if($top.Count -eq 1){$choices=[Collections.Generic.List[object]]::new();$choices.Add($top[0])}}
        if($choices.Count -gt 1){$script:step='找到多個 AI秘書 資料夾，請核對';throw 'ambiguous'}
        if($choices.Count -eq 1){$dest=$choices[0]}
        else{$dest=$root.Folders.Add('AI秘書',6)}
    }
    if(!$dest.EntryID -or $dest.Name -ne 'AI秘書' -or $dest.DefaultItemType -ne 0 -or
        $dest.StoreID -ne $inbox.StoreID -or $dest.EntryID -in @($drafts.EntryID,$sent.EntryID,$inbox.EntryID)){
        throw 'Invalid destination'
    }
    $parent=$dest.Parent
    $rootID=$inbox.Store.GetRootFolder().EntryID
    while($parent.EntryID -ne $rootID){
        if(!$parent.EntryID -or $parent.StoreID -ne $inbox.StoreID -or
          ($parent.EntryID -ne $drafts.EntryID -and (Test-ExcludedName $parent.Name))){throw 'Invalid parent'}
        $parent=$parent.Parent
    }
    if(!$state.aiDraftFolder){$state.aiDraftFolder=$dest.EntryID;Save-Progress}
    return $dest
}
# ---- 本人把信移到其他資料夾＝處理過了：拿掉秘書貼的標籤 ----
# 只改 Outlook 上的標籤，不改 status：案件追蹤和草稿核對照舊。movedAt 讓早報的今日跟進事項不再列這封。labelDone 之後不再檢查。
# 功能上線前就已經移走的信（oldMove）只記 movedAt，不改那封信的標籤。關閉貼標籤時也只記錄、不改信。
$script:labelSweepNext=[datetime]::MinValue
$script:labelStates=@('待確認','待歸檔','待回覆','待轉發','待回覆及轉發','需核對','歸檔需核對')
$script:labelRuleMinutes=10
function Test-OwnLabel([string]$name){
    $v=$name.Trim()
    return ($v.StartsWith('業務｜') -and $script:labelPalette.ContainsKey($v.Substring(3)))
}
function Test-HasLabel($mail){
    foreach($name in ([string]$mail.Categories -split '[,;]')){if(Test-OwnLabel $name){return $true}}
    return $false
}
function Remove-Label($mail){
    if(!(Test-HasLabel $mail)){return}
    $keep=@(([string]$mail.Categories -split '[,;]')|ForEach-Object {$_.Trim()}|Where-Object {$_ -and !(Test-OwnLabel $_)})
    $before=$mail.UnRead
    $mail.Categories=$keep -join [cultureinfo]::CurrentCulture.TextInfo.ListSeparator
    $mail.Save()
    if($before -ne $mail.UnRead -or (Test-HasLabel $mail)){throw 'Label verification'}
}
# 用代碼開信。找不到回傳 $null；Outlook 忙碌時丟出錯誤，整輪下次再做。
function Get-LabelMail([string]$eid){
    try{$m=$ctx.GetItemFromID($eid,$inbox.StoreID)}
    catch{
        if((Get-ErrorInfo $_).category -eq 'outlook_busy'){throw}
        return $null
    }
    if($m -and $m.Class -eq 43){return $m}
    return $null
}
function Set-LabelMiss($entry,$now){
    $entry.labelTries=1+[int]$entry.labelTries
    if($entry.labelTries -ge 6){$entry.labelDone='找不到原信'}
    else{$entry.labelNext=$now.AddMinutes(@(1,10,60,1440,1440)[$entry.labelTries-1]).ToString('s')}
}
# 在刪除的郵件或垃圾郵件裡：不改那封信。刪除的另外記 deletedAt，早報不再列；之後移回來會取消。
function Set-LabelTrash($entry,$kind,$now){
    if($kind -eq 'deleted'){if(!$entry.deletedAt){$entry.deletedAt=$now.ToString('s')}}
    elseif($entry.ContainsKey('deletedAt')){$entry.Remove('deletedAt')}
    Set-LabelMiss $entry $now
}
function Complete-MovedLabel($entry,$mail,$now){
    $dest=[string]$mail.Parent.EntryID
    if($entry.ContainsKey('deletedAt')){$entry.Remove('deletedAt')}
    # 回到收件匣：還沒處理。剛到又未讀就換了資料夾：是 Outlook 規則分信，不是本人處理。
    # 兩者都保留標籤，改記新的位置，之後再從那裡移走才算處理過。
    $byRule=$mail.UnRead -and ($now-[datetime]$entry.seenAt).TotalMinutes -lt $script:labelRuleMinutes
    if($dest -ceq $inbox.EntryID -or $byRule){
        $entry.labelAt=@{eid=[string]$mail.EntryID;folder=$dest}
        if($entry.ContainsKey('oldMove')){$entry.Remove('oldMove')}
    }else{
        if(!$entry.oldMove -and (!$settings.teamMode -or $settings.labels)){Remove-Label $mail}
        $entry.movedEid=[string]$mail.EntryID
        $entry.movedAt=$now.ToString('s')
        $entry.labelDone=$entry.movedAt
    }
    foreach($k in 'labelTries','labelNext'){if($entry.ContainsKey($k)){$entry.Remove($k)}}
}
# 有些信箱移動後會換代碼：用主旨比對找候選，再核對郵件識別碼。只讀主旨和日期，不讀內文。
function Find-MovedMail($entries){
    $want=@{};$found=@{}
    foreach($e in $entries){if($e.stable){$want[$e.subjectHash]=@($want[$e.subjectHash])+@($e)|Where-Object {$_}}}
    if(!$want.Count){return $found}
    $from=([datetime](@($entries|ForEach-Object {$_.received})|Sort-Object|Select-Object -First 1)).AddMinutes(-1)
    $boxes=@((Read-MailTree -Everything).boxes)
    try{$boxes+=@($ctx.GetDefaultFolder(3))}catch{}  # 刪除的郵件
    foreach($box in $boxes){
        try{
            $table=$box.GetTable()
            $table.Columns.RemoveAll()
            foreach($c in 'EntryID','ReceivedTime','Subject'){$null=$table.Columns.Add($c)}
            $table.Sort('ReceivedTime',$true)
            while(!$table.EndOfTable){
                $row=$table.GetNextRow()
                $time=$row.Item('ReceivedTime')
                if($time -isnot [datetime] -or $time -lt $from){break}
                $hash=Get-Key ('s'+[string]$row.Item('Subject'))
                if(!$want.ContainsKey($hash)){continue}
                $m=Get-LabelMail ([string]$row.Item('EntryID'))
                if(!$m){continue}
                $id=Get-StableKey $m
                foreach($e in $want[$hash]){
                    if($e.stable -cne $id){continue}
                    # 同一封信有好幾份時，以還帶著標籤的那份為準
                    if(!$found[$id] -or (!(Test-HasLabel $found[$id]) -and (Test-HasLabel $m))){$found[$id]=$m}
                }
            }
        }catch{if((Get-ErrorInfo $_).category -eq 'outlook_busy'){throw}}
    }
    return $found
}
# 每 5 秒最多檢查一次，讓標籤在移走後很快消失。列清單花的時間越久，間隔自動拉長（最多約佔一成時間，上限 3 分鐘），不拖慢 Outlook。
function Update-MovedLabels($now){
    if($now -lt $script:labelSweepNext){return}
    $script:labelSweepNext=$now.AddMinutes(1)  # 中途出錯（例如 Outlook 忙碌）時，一分鐘後再試
    $watch=[Diagnostics.Stopwatch]::StartNew()
    $dirty=$false
    try{
        if($state.labelVersion -ne 2){
            # 較早的測試版沒有記錄刪除的信：重新檢查一次
            foreach($entry in $state.records.Values){
                if($entry.movedAt){continue}
                if($entry.labelDone -eq '找不到原信'){$entry.Remove('labelDone')}
                foreach($k in 'labelTries','labelNext'){if($entry.ContainsKey($k)){$entry.Remove($k)}}
            }
            $state.labelVersion=2
            $dirty=$true
        }
        $groups=@{}
        $lost=@()
        $count=0
        foreach($entry in @($state.records.Values)){
            if($entry.labelDone -or !$entry.eid -or !$entry.subjectHash -or $entry.status -notin $script:labelStates){continue}
            if($entry.labelNext -and [datetime]$entry.labelNext -gt $now){continue}
            if(!$entry.seenAt){
                # 舊版留下的紀錄：還在原資料夾才開始追蹤
                if($count -ge 60){continue}
                $count++
                $m=Get-LabelMail $entry.eid
                if($m -and $m.Parent.EntryID -ceq $entry.folder){
                    $entry.received=$m.ReceivedTime.ToString('s')
                    $entry.seenAt=$entry.received
                }else{
                    $entry.received=[string]$(if($entry.caseEvidence.received){$entry.caseEvidence.received}else{([datetime]$state.scopeStart).ToString('s')})
                    $entry.seenAt=$entry.received
                    $entry.oldMove=$true
                    $entry.labelAt=@{eid=$entry.eid;folder=$entry.folder}
                    $lost+=@($entry)
                }
                $dirty=$true
                continue
            }
            if(!$entry.labelAt){$entry.labelAt=@{eid=$entry.eid;folder=$entry.folder};$dirty=$true}
            $groups[$entry.labelAt.folder]=@($groups[$entry.labelAt.folder]|Where-Object {$_})+@($entry)
        }
        # 每個資料夾列一次清單，不在清單上的才逐封查
        foreach($folder in @($groups.Keys)){
            try{
                $first=[datetime](@($groups[$folder]|ForEach-Object {$_.received})|Sort-Object|Select-Object -First 1)
                $here=@{}
                foreach($id in @(Read-RecentIds ($ctx.GetFolderFromID($folder,$inbox.StoreID)) $first.AddMinutes(-1) $now.AddDays(1))){if($id){$here[$id]=$true}}
                foreach($entry in $groups[$folder]){
                    if(!$here.ContainsKey($entry.labelAt.eid)){$lost+=@($entry);continue}
                    # 刪除後又移回來：恢復追蹤
                    foreach($k in 'deletedAt','labelTries','labelNext','oldMove'){if($entry.ContainsKey($k)){$entry.Remove($k);$dirty=$true}}
                }
            }catch{if((Get-ErrorInfo $_).category -eq 'outlook_busy'){throw}}
        }
        $script:labelSweepNext=$now.AddSeconds([Math]::Min(180,[Math]::Max(5,11*$watch.Elapsed.TotalSeconds)))
        if(!$lost.Count){return}
        $trash=@{}
        foreach($special in @(3,'deleted'),@(23,'junk')){try{$trash[[string]$ctx.GetDefaultFolder($special[0]).EntryID]=$special[1]}catch{}}
        $search=@()
        foreach($entry in $lost){
            $m=Get-LabelMail $entry.labelAt.eid
            if(!$m){$search+=@($entry);continue}
            if($m.Parent.EntryID -ceq $entry.labelAt.folder){continue}
            $dirty=$true
            $kind=$trash[[string]$m.Parent.EntryID]
            if($kind){Set-LabelTrash $entry $kind $now;continue}
            try{Complete-MovedLabel $entry $m $now}
            catch{if((Get-ErrorInfo $_).category -eq 'outlook_busy'){throw};Set-LabelMiss $entry $now}
        }
        if($search.Count){
            $found=Find-MovedMail $search
            $dirty=$true
            foreach($entry in $search){
                $m=if($entry.stable){$found[$entry.stable]}
                if(!$m){Set-LabelMiss $entry $now;continue}
                $kind=$trash[[string]$m.Parent.EntryID]
                if($kind){Set-LabelTrash $entry $kind $now;continue}
                try{Complete-MovedLabel $entry $m $now}
                catch{if((Get-ErrorInfo $_).category -eq 'outlook_busy'){throw};Set-LabelMiss $entry $now}
            }
        }
    }finally{if($dirty){Save-Progress}}
}
