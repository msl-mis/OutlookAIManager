# 個人回覆規則的「自己學」：同一個寄件人的回覆草稿被刪掉不寄好幾次，就建議之後不擬（由使用者在「回覆規則」畫面同意才生效）。
# 只在本機記錄寄件人信箱與次數（app\core\rule-learning.json），不記信件內容。
$script:ruleLimit=3
function Read-JsonFile($path){
    if(!(Test-Path -LiteralPath $path)){return $null}
    try{return (Get-Content -LiteralPath $path -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable)}catch{return $null}
}
function Test-RuleListed($addr,$list){
    $domain=$addr.Split('@')[-1]
    foreach($e in @($list)){
        $e=([string]$e).Trim().ToLowerInvariant()
        if(!$e){continue}
        if($e.Contains('@') -and !$e.StartsWith('@')){if($addr -eq $e){return $true}}
        else{$d=$e.TrimStart('@');if($d -and ($domain -eq $d -or $domain.EndsWith('.'+$d))){return $true}}
    }
    return $false
}
function Update-RuleLearning {
    $rules=Read-JsonFile (Join-Path $PSScriptRoot 'reply-rules.json')
    if($rules -and $rules.learn -eq $false){return}
    $path=Join-Path $PSScriptRoot 'rule-learning.json'
    $learn=Read-JsonFile $path
    if(!$learn){$learn=@{counts=@{};suggest=@()}}
    if(!$learn.counts){$learn.counts=@{}}
    $changed=$false
    $waiting=@{}
    foreach($entry in $state.records.Values){
        foreach($op in $entry.actions){
            if($op.phase -eq 'verified' -and !$op.discarded -and $op.kind -eq 'reply' -and $op.token){$waiting[$op.token]=@($op,$entry)}
        }
    }
    if($waiting.Count){
        $min=[datetime](@($waiting.Values|ForEach-Object{$_[0].started})|Sort-Object|Select-Object -First 1)
        $items=$ctx.GetDefaultFolder(3).Items
        $items.Sort('[LastModificationTime]',$true)
        $n=[Math]::Min($items.Count,300)
        for($i=1;$i -le $n;$i++){
            try{
                $m=$items.Item($i)
                if($m.LastModificationTime -lt $min){break}
                if($m.Class -ne 43 -or $m.Sent){continue}
                $tag=Get-Tag $m
                if(!$tag -or !$waiting.ContainsKey($tag)){continue}
                $op=$waiting[$tag][0];$entry=$waiting[$tag][1]
                $op.discarded=(Get-Date).ToString('s')
                $state.learningDirty=$true
                $addr=''
                try{$addr=([string](Get-Smtp ($ctx.GetItemFromID($entry.eid,$inbox.StoreID)))).ToLowerInvariant()}catch{}
                if($addr){$learn.counts[$addr]=[int]$learn.counts[$addr]+1;$changed=$true}
                Save-Progress
            }catch{}
        }
    }
    # 建議清單：次數到了、還沒設定過、也沒被拒絕過的寄件人
    $suggest=@()
    foreach($addr in @($learn.counts.Keys)){
        if([int]$learn.counts[$addr] -lt $script:ruleLimit){continue}
        if($rules -and ((Test-RuleListed $addr $rules.never) -or (Test-RuleListed $addr $rules.always) -or (@($rules.dismissed) -contains $addr))){continue}
        $suggest+=@{address=$addr;count=[int]$learn.counts[$addr]}
    }
    if($changed -or ((@($learn.suggest)|ConvertTo-Json -Compress) -ne ($suggest|ConvertTo-Json -Compress))){
        $learn.suggest=$suggest
        $tmp=$path+'.tmp'
        ($learn|ConvertTo-Json -Depth 4)|Set-Content -LiteralPath $tmp -Encoding utf8
        Move-Item -LiteralPath $tmp $path -Force
    }
}
