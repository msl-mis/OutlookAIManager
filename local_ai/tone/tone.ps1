# Local AI reply text in the owner's tone. Read-only on Outlook. Any failure keeps the rule template.
# config.json: shared defaults, no personal data. user.json: opt-in, name and signature, written by local_ai\setup.ps1 on this PC only.
# pool.bin: tone examples from the owner's own Sent Items, encrypted for this Windows account.
Add-Type -AssemblyName System.Security
$script:toneDir=$PSScriptRoot
$script:tonePool=Join-Path $PSScriptRoot 'pool.bin'
$script:toneUser=Join-Path $PSScriptRoot 'user.json'
$script:toneSkip='^\s*(?:FW|FWD|轉寄|轉送|轉發)\s*[:：]|自動回覆|自動答覆|Automatic reply|Auto[- ]?Reply|Out of (?:the )?Office|不在辦公室|休假通知|Undeliverable|無法傳遞'
function Get-ToneConfig {
    $cfg=Get-Content (Join-Path $script:toneDir 'config.json') -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable
    $cfg.enabled=$false
    if(Test-Path -LiteralPath $script:toneUser){
        $user=Get-Content -LiteralPath $script:toneUser -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable
        foreach($k in @($user.Keys)){$cfg[$k]=$user[$k]}
    }
    return $cfg
}
function Invoke-TonePython($mode,$data){
    $OutputEncoding=[Text.UTF8Encoding]::new($false)
    $out=(ConvertTo-Json -InputObject $data -Compress -Depth 6)| & $python -B -I -X utf8 (Join-Path $script:toneDir 'reply.py') $mode
    if($LASTEXITCODE -ne 0){throw 'Tone script failed'}
    return ($out|ConvertFrom-Json -AsHashtable -DateKind String)
}
function Get-ToneOwn {
    if($script:own){return @($script:own)}
    $list=@()
    foreach($a in $sent.Session.Accounts){if($a.SmtpAddress -match '@'){$list+=([string]$a.SmtpAddress).ToLowerInvariant()}}
    return $list
}
function Get-ToneAddress($r){
    $addr=[string]$r.Address
    if($addr -notmatch '^[^/@\s]+@[^@\s]+$'){try{$addr=[string]$r.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x39FE001F')}catch{}}
    return $addr.ToLowerInvariant()
}
# One sent mail as a raw row, or $null when it is not a reply the owner wrote to other people.
function ConvertTo-ToneRow($m,$own,$cfg){
    if($m.Class -ne 43 -or $m.MessageClass -ne 'IPM.Note' -or $m.Sensitivity -ne 0 -or $m.Permission -ne 0){return $null}
    $subject=[string]$m.Subject
    if($subject -match $script:toneSkip){return $null}
    if($m.Recipients.Count -gt [int]$cfg.poolMaxRecipients){return $null}
    $to=@();$others=0
    foreach($r in $m.Recipients){
        $addr=Get-ToneAddress $r
        if($addr -notin $own){$others++}
        if($r.Type -eq 1){$to+=$addr}
    }
    if(!$others){return $null}
    $body=[string]$m.Body
    if($body.Length -gt 8000){$body=$body.Substring(0,8000)}
    return @{subject=$subject;to=$to;time=$m.SentOn.ToString('s');conv=[string]$m.ConversationID;body=$body}
}
function Read-TonePool {
    if(!(Test-Path -LiteralPath $script:tonePool)){return $null}
    $enc=[IO.File]::ReadAllBytes($script:tonePool)
    $json=[Text.Encoding]::UTF8.GetString([Security.Cryptography.ProtectedData]::Unprotect($enc,$null,'CurrentUser'))
    $data=$json|ConvertFrom-Json -AsHashtable -DateKind String
    if($data -is [hashtable] -and $data.ContainsKey('items')){$data.items=@($data.items);return $data}
    return $null   # 1.2 format: rebuilt with the 1.3 rules
}
function Save-TonePool($data){
    $bytes=[Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $data -Compress -Depth 5))
    $enc=[Security.Cryptography.ProtectedData]::Protect($bytes,$null,'CurrentUser')
    [IO.File]::WriteAllBytes("$($script:tonePool).tmp",$enc)
    [IO.File]::Move("$($script:tonePool).tmp",$script:tonePool,$true)
}
# 本人寄出的信：寄件備份，加上被規則或手動搬到其他資料夾的（收件匣、自建資料夾…）。
# 不看刪除的郵件、草稿、寄件匣、垃圾郵件、同步問題與 AI秘書 資料夾。回傳依寄出時間由新到舊的 EntryID。
function Get-ToneSentIds([datetime]$since){
    $ns=$sent.Session
    $me=@(Get-ToneOwn)
    try{$dn=[string]$ns.CurrentUser.AddressEntry.Address;if($dn){$me+=$dn.ToLowerInvariant()}}catch{}
    $skip=@{}
    foreach($n in 3,4,16,19,20,21,23){try{$skip[$ns.GetDefaultFolder($n).EntryID]=1}catch{}}
    $when="[SentOn] >= '"+$since.ToString('yyyy/MM/dd HH:mm')+"'"
    $rows=[Collections.Generic.List[object]]::new()
    $seen=@{}
    $stack=[Collections.Generic.Stack[object]]::new()
    $stack.Push($sent.Store.GetRootFolder())
    $stack.Push($sent)
    $done=@{}
    while($stack.Count){
        $f=$stack.Pop()
        try{
            if($skip.ContainsKey($f.EntryID) -or $f.Name -like 'AI秘書*' -or $done.ContainsKey($f.EntryID)){continue}
            $done[$f.EntryID]=1
            foreach($c in $f.Folders){$stack.Push($c)}
            if($f.DefaultItemType -ne 0){continue}
            $isSent=$f.EntryID -eq $sent.EntryID
            $t=$f.GetTable($when)
            $t.Columns.RemoveAll();$null=$t.Columns.Add('EntryID');$null=$t.Columns.Add('SentOn');$null=$t.Columns.Add('SenderEmailAddress');$null=$t.Columns.Add('MessageClass');$null=$t.Columns.Add('Subject')
            while(!$t.EndOfTable){
                $row=$t.GetNextRow()
                if([string]$row.Item('MessageClass') -ne 'IPM.Note'){continue}
                if(!$isSent -and ([string]$row.Item('SenderEmailAddress')).ToLowerInvariant() -notin $me){continue}
                # 同一封信可能同時在寄件備份與副本給自己的收件匣：主旨＋寄出時間相同只算一次，以寄件備份優先
                $time=[datetime]$row.Item('SentOn')
                $key=[string]$row.Item('Subject')+'|'+$time.ToString('s')
                if($seen.ContainsKey($key)){continue}
                $seen[$key]=1
                $rows.Add([pscustomobject]@{id=[string]$row.Item('EntryID');time=$time;sent=$isSent})
            }
        }catch{}
    }
    return @($rows|Sort-Object time -Descending)
}
# Reads the owner's sent mail newest first. A full build stops at poolKeep examples, poolScanMax mails,
# or at the poolMonths boundary once poolMinExamples are kept (otherwise it widens to poolMonthsWide).
function Read-ToneSent($cfg,[datetime]$since,$keep,[switch]$Full,[scriptblock]$Progress){
    $now=Get-Date
    $narrow=$now.AddMonths(-[int]$cfg.poolMonths)
    $job=@{keep=@($keep);cap=[int]$cfg.poolKeep;cutoff=$now.AddMonths(-[int]$cfg.poolMonthsWide).ToString('s');rows=@()}
    $own=Get-ToneOwn
    $ids=Get-ToneSentIds $since
    $ns=$sent.Session
    $batch=[Collections.Generic.List[object]]::new()
    $read=0
    $fromSent=0;$fromOther=0
    foreach($x in $ids){
        if($read -ge [int]$cfg.poolScanMax){break}
        $read++
        if($x.sent){$fromSent++}else{$fromOther++}
        try{
            $m=$ns.GetItemFromID($x.id,$sent.StoreID)
            if(!$m.Sent){continue}
            if($Full -and $m.SentOn -lt $narrow -and ($job.keep.Count+$batch.Count) -ge [int]$cfg.poolMinExamples){
                if($batch.Count){$job.rows=$batch.ToArray();$job.keep=@(Invoke-TonePython 'pool' $job);$batch.Clear()}
                if($job.keep.Count -ge [int]$cfg.poolMinExamples){break}
            }
            $row=ConvertTo-ToneRow $m $own $cfg
            if($row){$batch.Add($row)}
        }catch{}
        if($batch.Count -ge 100){
            $job.rows=$batch.ToArray();$job.keep=@(Invoke-TonePython 'pool' $job);$batch.Clear()
            if($Progress){$null=& $Progress $read $job.keep.Count}
            if($Full -and $job.keep.Count -ge [int]$cfg.poolKeep){break}
        }
    }
    if($batch.Count -or !$job.keep.Count){$job.rows=$batch.ToArray();$job.keep=@(Invoke-TonePython 'pool' $job)}
    if($Progress){$null=& $Progress $read $job.keep.Count}
    return @{v=2;scanned=$now.ToString('s');read=$read;fromSent=$fromSent;fromOther=$fromOther;items=@($job.keep)}
}
# Full build when there is no 1.3 pool; otherwise once a day only the mail sent since the last scan.
function Update-TonePool($cfg,[switch]$Force,[scriptblock]$Progress){
    $pool=if($Force){$null}else{Read-TonePool}
    if($pool -and $pool.scanned -and [datetime]$pool.scanned -gt (Get-Date).AddDays(-1)){return $pool}
    if($pool -and $pool.scanned){
        $pool=Read-ToneSent $cfg ([datetime]$pool.scanned).AddMinutes(-10) $pool.items -Progress $Progress
    }else{
        $pool=Read-ToneSent $cfg (Get-Date).AddMonths(-[int]$cfg.poolMonthsWide) @() -Full -Progress $Progress
    }
    Save-TonePool $pool
    return $pool
}
function Remove-TonePool {
    foreach($p in @($script:tonePool,"$($script:tonePool).tmp")){if(Test-Path -LiteralPath $p){Remove-Item -LiteralPath $p -Force}}
}
# Returns AI text, or $null to keep the template. Never throws.
function Get-AiReply($mail,$entry){
    try{
        $cfg=Get-ToneConfig
        if(!$cfg.enabled){return $null}
        if($mail.MessageClass -ne 'IPM.Note' -or $mail.Sensitivity -ne 0 -or $mail.Permission -ne 0){$entry.aiReply='範本（機密信不送 AI）';return $null}
        $body=[string]$mail.Body
        if($body.Length -gt 20000){$entry.aiReply='範本（來信過長）';return $null}
        $pool=Update-TonePool $cfg
        if(!$pool -or !$pool.items.Count){$entry.aiReply='範本（尚無語氣範例）';return $null}
        $job=@{subject=[string]$mail.Subject;name=[string]$mail.SenderName;address=(Get-Smtp $mail);time=$mail.ReceivedTime.ToString('s');
               conv=[string]$mail.ConversationID;attachments=$mail.Attachments.Count;body=$body;own=@(Get-ToneOwn);pool=$pool.items}
        $r=Invoke-TonePython 'reply' $job
        if($r.text){$entry.aiReply="AI（$($r.seconds) 秒）";return [string]$r.text}
        $entry.aiReply='範本（'+$(if($r.skip){$r.skip}else{'AI 未完成：'+$r.error})+'）'
    }catch{$entry.aiReply='範本（AI 失敗）'}
    return $null
}
# Called once per secretary start. When the AI add-on pack is on this PC: keeps a Start menu shortcut
# 「AI語氣回信設定」, and the first time only (asked.txt), opens the setup screen. Never blocks the scan.
function Invoke-ToneFirstRun($base){
    $local=Join-Path $base 'local_ai'
    $pack=(Test-Path -Path (Join-Path $local 'models\*.gguf')) -or (Test-Path -LiteralPath (Join-Path $base 'AI Model\SHA256SUMS.txt')) -or (Test-Path -LiteralPath (Join-Path $base 'AI加購包\SHA256SUMS.txt'))
    $remembered=Join-Path $local 'tone\pack-source.txt'
    if(!$pack -and (Test-Path -LiteralPath $remembered)){
        $src=(Get-Content -LiteralPath $remembered -Raw -Encoding utf8).Trim()
        $pack=$src -and (Test-Path -LiteralPath (Join-Path $src 'SHA256SUMS.txt'))
    }
    if(!$pack){return}
    $cmd=Join-Path $local 'AI語氣回信設定.cmd'
    try{
        $lnk=Join-Path ([Environment]::GetFolderPath('Programs')) 'AI語氣回信設定.lnk'
        if(!(Test-Path -LiteralPath $lnk)){
            $s=(New-Object -ComObject WScript.Shell).CreateShortcut($lnk)
            $s.TargetPath=$cmd;$s.WorkingDirectory=$local;$s.WindowStyle=7;$s.Description='Outlook AI 秘書：AI 語氣回信設定'
            $ico=Join-Path $base 'assets\icons\secretary.ico'
            if(Test-Path -LiteralPath $ico){$s.IconLocation=$ico}
            $s.Save()
        }
    }catch{}
    $asked=Join-Path $script:toneDir 'asked.txt'
    if((Test-Path -LiteralPath $script:toneUser) -or (Test-Path -LiteralPath $asked)){return}
    [IO.File]::WriteAllText($asked,(Get-Date).ToString('s'))
    Start-Process -FilePath $cmd -WorkingDirectory $local -WindowStyle Hidden
}
