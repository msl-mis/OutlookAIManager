$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
[Console]::InputEncoding=[Text.UTF8Encoding]::new($false)
function Get-Key([string]$Value) {
    if(!$Value){throw 'Missing key'}
    [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($Value)))
}
function Get-Smtp($Item) {
    try {
        $s=[string]$Item.SenderEmailAddress
        if($s -match '^[^/\s@]+@[^@\s]+$'){return $s.ToLowerInvariant()}
        $s=[string]$Item.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x5D01001F')
        if($s -match '^[^/\s@]+@[^@\s]+$'){return $s.ToLowerInvariant()}
    } catch {}
    return ''
}
function Get-DecisionInput($mail,$row,$own) {
    $info=@{id=$row.id;thread=$row.thread;time=$row.time;subject=$row.subject;sender=$row.sender;address=$row.address;blocked=$true;direct=$false;origin='unknown'}
    try {
        if($mail.MessageClass -ne 'IPM.Note' -or $mail.Sensitivity -ne 0 -or $mail.Permission -ne 0){return $info}
        if(!$own.Count -or !$row.address){return $info}
        $domains=@($own | ForEach-Object { $_.Split('@')[-1] })
        $info.origin=if($row.address.Split('@')[-1] -in $domains){'internal'}else{'external'}
        $info.toCount=0
        $info.selfNames=@()
        foreach($person in $mail.Recipients){
            if($person.Type -ne 1){continue}
            $info.toCount++
            $addr=[string]$person.Address
            if($addr -notmatch '^[^/@\s]+@[^@\s]+$'){
                try {$addr=[string]$person.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x39FE001F')}catch{continue}
            }
            if($addr.ToLowerInvariant() -in $own){
                $info.direct=$true
                $info.selfNames+=@($addr.Split('@')[0])
                try{if($person.Name){$info.selfNames+=@([string]$person.Name)}}catch{}
            }
        }
        if(!$info.direct){$info.blocked=$false;return $info}
        $info.attachments=$mail.Attachments.Count
        $info.flagged=($mail.FlagStatus -ne 0 -or $mail.Importance -eq 2)
        $body=[string]$mail.Body
        $info.truncated=$body.Length -gt 20000
        if(!$info.truncated){$info.body=$body}
        $info.blocked=$false
    } catch {$info.blocked=$true}
    return $info
}
