# Local AI reply text in the owner's tone. Read-only on Outlook. Any failure keeps the rule template.
Add-Type -AssemblyName System.Security
$script:toneDir=$PSScriptRoot
$script:tonePool=Join-Path $PSScriptRoot 'pool.bin'
function Get-ToneConfig {
    return Get-Content (Join-Path $script:toneDir 'config.json') -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable
}
function Invoke-TonePython($mode,$data){
    $OutputEncoding=[Text.UTF8Encoding]::new($false)
    $out=(ConvertTo-Json -InputObject $data -Compress -Depth 6)| & $python -B -I -X utf8 (Join-Path $script:toneDir 'reply.py') $mode
    if($LASTEXITCODE -ne 0){throw 'Tone script failed'}
    return ($out|ConvertFrom-Json -AsHashtable -DateKind String)
}
function Update-TonePool($cfg){
    if((Test-Path -LiteralPath $script:tonePool) -and ((Get-Item -LiteralPath $script:tonePool).LastWriteTime -gt (Get-Date).AddDays(-1))){return}
    $since=(Get-Date).AddDays(-[int]$cfg.poolDays).ToString('yyyy/MM/dd HH:mm')
    $items=$sent.Items.Restrict("[SentOn] >= '$since'")
    $items.Sort('[SentOn]',$true)
    $rows=[Collections.Generic.List[object]]::new()
    foreach($m in $items){
        if($rows.Count -ge [int]$cfg.poolMax){break}
        try{
            if($m.Class -ne 43 -or $m.Sensitivity -ne 0 -or $m.Permission -ne 0){continue}
            $to=@()
            foreach($r in $m.Recipients){
                if($r.Type -ne 1){continue}
                $addr=[string]$r.Address
                if($addr -notmatch '^[^/@\s]+@[^@\s]+$'){try{$addr=[string]$r.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x39FE001F')}catch{}}
                $to+=$addr
            }
            $body=[string]$m.Body
            if($body.Length -gt 8000){$body=$body.Substring(0,8000)}
            $rows.Add(@{subject=[string]$m.Subject;to=$to;time=$m.SentOn.ToString('s');conv=[string]$m.ConversationID;body=$body})
        }catch{}
    }
    $pool=Invoke-TonePython 'pool' $rows.ToArray()
    $bytes=[Text.Encoding]::UTF8.GetBytes(($pool|ConvertTo-Json -Compress -Depth 4))
    $enc=[Security.Cryptography.ProtectedData]::Protect($bytes,$null,'CurrentUser')
    [IO.File]::WriteAllBytes("$($script:tonePool).tmp",$enc)
    [IO.File]::Move("$($script:tonePool).tmp",$script:tonePool,$true)
}
function Read-TonePool {
    $enc=[IO.File]::ReadAllBytes($script:tonePool)
    $json=[Text.Encoding]::UTF8.GetString([Security.Cryptography.ProtectedData]::Unprotect($enc,$null,'CurrentUser'))
    return @($json|ConvertFrom-Json -AsHashtable -DateKind String)
}
# Returns AI text, or $null to keep the template. Never throws.
function Get-AiReply($mail,$entry){
    try{
        $cfg=Get-ToneConfig
        if(!$cfg.enabled){return $null}
        if($mail.MessageClass -ne 'IPM.Note' -or $mail.Sensitivity -ne 0 -or $mail.Permission -ne 0){$entry.aiReply='範本（機密信不送 AI）';return $null}
        $body=[string]$mail.Body
        if($body.Length -gt 20000){$entry.aiReply='範本（來信過長）';return $null}
        Update-TonePool $cfg
        $job=@{subject=[string]$mail.Subject;name=[string]$mail.SenderName;address=(Get-Smtp $mail);time=$mail.ReceivedTime.ToString('s');
               conv=[string]$mail.ConversationID;attachments=$mail.Attachments.Count;body=$body;pool=(Read-TonePool)}
        $r=Invoke-TonePython 'reply' $job
        if($r.text){$entry.aiReply="AI（$($r.seconds) 秒）";return [string]$r.text}
        $entry.aiReply='範本（'+$(if($r.skip){$r.skip}else{'AI 未完成：'+$r.error})+'）'
    }catch{$entry.aiReply='範本（AI 失敗）'}
    return $null
}
