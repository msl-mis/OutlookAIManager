# Compare only the authored introduction with the matching sent copy.
function Start-LearningRecord($op,$source,$instruction){
    try{
        $op.team=[string]$instruction.team
        $address=Get-Smtp $source
        if(!$address){throw 'No sender'}
        $op.contact=Get-Key $address.ToLowerInvariant()
        $op.originalSubject=Get-Key ('s'+$source.Subject)
        $secret=ConvertTo-SecureString -String $instruction.text -AsPlainText -Force
        try{$op.initial=ConvertFrom-SecureString -SecureString $secret}finally{$secret.Dispose()}
    }catch{$op.comparison=@{status='初稿不可用'}}
}
function Record-SentDifference($op,$mail){
    $localTime=$mail.SentOn.ToUniversalTime().AddHours(8)
    $op.sentDay=$localTime.ToString('yyyy-MM-dd')
    $op.sentTime=$localTime.ToString('HH:mm:ss')
    if(!$op.initial){$op.comparison=@{status='沒有可核實的初稿'};return}
    try{
        if($mail.Sensitivity -ne 0 -or $mail.Permission -ne 0 -or $mail.MessageClass -ne 'IPM.Note'){
            $op.comparison=@{status='非一般郵件，略過'};return
        }
        $changed=$false
        if($op.kind -in @('reply','final')){
            $to=@()
            for($j=1;$j -le $mail.Recipients.Count;$j++){
                $person=$mail.Recipients.Item($j)
                if($person.Type -eq 1){$to+=$person}
            }
            if($to.Count -ne 1){$changed=$true}
            else{
                $addr=[string]$to[0].Address
                if($addr -notmatch '^[^/@\s]+@[^@\s]+$'){
                    $addr=[string]$to[0].PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x39FE001F')
                }
                $changed=(Get-Key $addr.ToLowerInvariant()) -ne $op.contact
            }
        }
        $secret=ConvertTo-SecureString $op.initial
        try{$original=ConvertFrom-SecureString -SecureString $secret -AsPlainText}finally{$secret.Dispose()}
        $text=[string]$mail.Body
        $packet=@{initial=$original;final=$text.Substring(0,[Math]::Min(12000,$text.Length));subjectChanged=((Get-Key ('s'+$mail.Subject)) -ne $op.originalSubject);addressChanged=$changed}
        $OutputEncoding=[Text.UTF8Encoding]::new($false)
        $answer=($packet|ConvertTo-Json -Compress)| & $python -I -B -X utf8 (Join-Path $PSScriptRoot 'daily.py') compare
        if($LASTEXITCODE -ne 0){throw 'Compare failed'}
        $op.comparison=ConvertFrom-Json -InputObject $answer -AsHashtable -DateKind String
    }catch{$op.comparison=@{status='無法核對，未用於學習'}}
    finally{$null=$op.Remove('initial')}
}
function Update-Learning {
    if($db -ne (Join-Path $PSScriptRoot 'progress.json')){return}
    $today=[datetime]::UtcNow.AddHours(8).ToString('yyyy-MM-dd')
    if($state.learningDay -eq $today -and !$state.learningDirty){return}
    try{
        & $python -I -B -X utf8 (Join-Path $PSScriptRoot 'daily.py') summarize
        if($LASTEXITCODE -ne 0){throw 'Daily report failed'}
        $state.learningDay=$today
        $state.learningDirty=$false
        Save-Progress
    }catch{Write-Host '每日摘要尚未完成，下次掃描重試。'}
}