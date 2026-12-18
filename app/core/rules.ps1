# 個人回覆規則的「自己學」：同一個寄件人的 AI 回覆草稿最近 30 天內被刪掉 3 次都沒寄，就建議之後不擬
# （由使用者在「回覆規則」畫面同意才生效）。
# 不算的情況：刪掉草稿後自己另外回覆或轉寄了原信；之後有寄出這個寄件人的 AI 草稿，就重新計算。
# 只在本機記錄寄件人信箱、時間和原信識別碼（app\core\rule-learning.json），不記信件內容。
$script:ruleLimit=3
$script:ruleDays=30
$script:ruleScanAt=[datetime]::MinValue
function Read-JsonFile($path){
    if(!(Test-Path -LiteralPath $path)){return $null}
    try{return (Get-Content -LiteralPath $path -Raw -Encoding utf8 | ConvertFrom-Json -AsHashtable)}catch{return $null}
}
function Get-RuleKey([string]$s){return $s.Normalize([Text.NormalizationForm]::FormKC).Trim().ToLowerInvariant()}
function Test-RuleListed($addr,$list){
    $domain=$addr.Split('@')[-1]
    foreach($e in @($list)){
        $e=Get-RuleKey ([string]$e)
        if(!$e){continue}
        if($e.Contains('@') -and !$e.StartsWith('@')){if($addr -eq $e){return $true}}
        else{$d=$e.TrimStart('@');if($d -and ($domain -eq $d -or $domain.EndsWith('.'+$d))){return $true}}
    }
    return $false
}
function Get-SourceSender($entry){
    try{return Get-RuleKey ([string](Get-Smtp ($ctx.GetItemFromID($entry.eid,$inbox.StoreID))))}catch{return ''}
}
function Test-HandledByHand($eid){
    # 原信最後的動作是回覆、全部回覆或轉寄：表示自己另外處理了，不算「不想擬」
    try{
        $m=$ctx.GetItemFromID($eid,$inbox.StoreID)
        $verb=0
        try{$verb=$m.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x10810003')}catch{}
        return ($verb -in 102,103,104)
    }catch{return $false}
}
function Update-RuleLearning {
    $now=Get-Date
    if(($now-$script:ruleScanAt).TotalMinutes -lt 10){return}
    $script:ruleScanAt=$now
    $rules=Read-JsonFile (Join-Path $PSScriptRoot 'reply-rules.json')
    $on=if($rules -and $rules.ContainsKey('learn')){[bool]$rules.learn}else{[bool]$settings.learning}
    if(!$on){return}
    $path=Join-Path $PSScriptRoot 'rule-learning.json'
    $learn=Read-JsonFile $path
    if(!$learn){$learn=@{}}
    $events=[Collections.ArrayList]@(@($learn.events)|Where-Object {$_ -and $_.address -and $_.at})
    $since=$now.AddDays(-$script:ruleDays)
    $waiting=@{}
    foreach($entry in $state.records.Values){
        foreach($op in $entry.actions){
            if($op.kind -ne 'reply' -or !$op.token -or !$op.started -or [datetime]$op.started -lt $since){continue}
            if($op.phase -eq 'verified' -and !$op.discarded){$waiting[$op.token]=@($op,$entry)}
            elseif($op.phase -eq 'sent' -and !$op.ruleSeen){
                # 寄出了這個寄件人的 AI 草稿：之前刪掉的次數歸零
                $op.ruleSeen=$true
                $addr=Get-SourceSender $entry
                if($addr){foreach($e in @($events|Where-Object address -eq $addr)){$events.Remove($e)}}
                Save-Progress
            }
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
                $op.discarded=$now.ToString('s')
                $addr=Get-SourceSender $entry
                if($addr){[void]$events.Add(@{address=$addr;at=$now.ToString('s');eid=[string]$entry.eid})}
                Save-Progress
            }catch{}
        }
    }
    # 只算最近 30 天、而且之後沒有自己另外回覆的
    $kept=[Collections.ArrayList]@()
    foreach($e in $events){
        try{if([datetime]$e.at -lt $since){continue}}catch{continue}
        if($e.eid -and (Test-HandledByHand $e.eid)){continue}
        [void]$kept.Add($e)
    }
    $suggest=@()
    foreach($g in ($kept|Group-Object {$_.address})){
        $addr=$g.Name
        if($g.Count -lt $script:ruleLimit){continue}
        if($rules -and ((Test-RuleListed $addr $rules.never) -or (Test-RuleListed $addr $rules.always) -or (@($rules.dismissed|ForEach-Object{Get-RuleKey ([string]$_)}) -contains $addr))){continue}
        $suggest+=@{address=$addr;count=$g.Count}
    }
    $new=@{events=@($kept);suggest=@($suggest)}
    if(($new|ConvertTo-Json -Depth 4 -Compress) -ne (@{events=@($learn.events);suggest=@($learn.suggest)}|ConvertTo-Json -Depth 4 -Compress)){
        $tmp=$path+'.tmp'
        ($new|ConvertTo-Json -Depth 4)|Set-Content -LiteralPath $tmp -Encoding utf8
        Move-Item -LiteralPath $tmp $path -Force
    }
}
