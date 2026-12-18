# Use only messages already in the authorized RUN_5 scan and sent-copy verification.
function Get-LocalAssessment($packet){
    $OutputEncoding=[Text.UTF8Encoding]::new($false)
    $answer=($packet|ConvertTo-Json -Compress) | & $python -I -B -X utf8 (Join-Path $base 'analysis\analyze.py')
    if($LASTEXITCODE -ne 0){throw 'Local assessment unavailable'}
    return ($answer|ConvertFrom-Json -AsHashtable -DateKind String)
}
function Get-ForwardQuestions($m){
    if($m.Class -ne 43 -or $m.Sensitivity -ne 0 -or $m.Permission -ne 0 -or $m.MessageClass -ne 'IPM.Note'){return}
    $text=[string]$m.Body
    Get-LocalAssessment @{request=$true;text=$text.Substring(0,[Math]::Min(20000,$text.Length))}
}
function Test-DirectFollowup($meta){
    if(!$meta.direct -or !$meta.internal -or !$meta.parent -or !$meta.sender){return $false}
    $matches7=@(foreach($r in $state.records.Values){
        foreach($op in $r.actions){
            if($op.phase -eq 'sent' -and $op.sentEvidence.mid -ceq $meta.parent){$op}
        }
    })
    if($matches7.Count -ne 1){return $false}
    $candidate=$matches7[0]
    return ($candidate.kind -eq 'forward' -and $candidate.sentEvidence.time -and $meta.received -ge $candidate.sentEvidence.time -and $meta.sender -cin $candidate.sentEvidence.people)
}
function Read-DepartmentReply($mail,$entry){
    $entry.status='待確認'
    try{
        $text=[string]$mail.Body
        $packet=@{with7c=[bool]$script:enable7C;files=($mail.Attachments.Count -gt 0);truncated=($text.Length -gt 20000);text=''}
        if(!$packet.truncated){$packet.text=$text}
        $entry.reply7b=Get-LocalAssessment $packet
    }catch{$entry.reply7b=@{flags=@('回信待判讀');items=@()}}
    if($script:enable7D){$entry.pending7d=$true}
    $entry.caseIndexed=$false
    Save-Progress
}