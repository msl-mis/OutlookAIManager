# One delivery store, mail folders only. Do not follow shortcuts into other stores.
function Test-ExcludedName([string]$name){
    if($name.Trim() -eq 'AI秘書早報'){return $true}
    return ($name.Trim() -match '^(?:寄件備份|寄件匣|寄件箱|已寄件|已寄出(?:郵件)?|已發送(?:郵件)?|已传送邮件|已发送邮件|草稿匣?|草稿箱|垃圾(?:電子)?郵件|垃圾邮件|垃圾桶|刪除的郵件|已刪除(?:的郵件|郵件)?|已删除邮件|已刪除的項目|待寄郵件|同步處理問題|同步問題|衝突|本機失敗|伺服器失敗|交談記錄|搜尋資料夾|搜索文件夹|RSS ?(?:摘要|訂閱|訂閱源)|Sent(?: Items| Mail| Messages)?|Outbox|Drafts?|Deleted(?: Items| Messages)?|Trash|Spam|Junk(?: E-?mail| Mail)?|Sync Issues|Conflicts|Local Failures|Server Failures|Search Folders|Conversation History|RSS Feeds|Recoverable Items|Quick Step Settings|Yammer Root|Scheduled|PersonMetadata|Social Activity Notifications|Audits|Deletions|Purges)$|(?:封存|歸檔歷史|歷史備份|存档|(?:^|[\s_\-])archives?(?:$|[\s_\-0-9]))')
}
function Add-MailBranch($node,$tree){
    try{
        $id=[string]$node.EntryID
        if(!$id -or $node.StoreID -ne $inbox.StoreID -or $tree.seen.ContainsKey($id)){return}
        $tree.seen[$id]=$true
        if($tree.excluded.ContainsKey($id) -or ($id -ne $inbox.EntryID -and (Test-ExcludedName $node.Name))){
            $tree.skipped++;return
        }
        if($node.DefaultItemType -eq 0){
            $tree.boxes.Add($node)
        }
        foreach($child in $node.Folders){Add-MailBranch $child $tree}
    }catch{$tree.errors++}
}
function Read-MailTree {
    $store=$inbox.Store
    $tree=@{boxes=[Collections.Generic.List[object]]::new();excluded=@{};seen=@{};skipped=0;errors=0}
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
    if($settings.teamMode -and !$settings.allFolders){return $tree}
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