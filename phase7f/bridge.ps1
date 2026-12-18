$script:folder7f=$PSScriptRoot
$script:notice7f='7F 等待結算'
function Register-Evidence7F($r){
    $dates=@($r.caseEvidence.received)
    foreach($op in $r.actions){$dates+=@($op.started,$op.sentDay,$op.sentEvidence.time)}
    foreach($stamp in $dates){
        if($stamp -and $stamp.Length -ge 10 -and $state.settled7f -and $stamp.Substring(0,10) -lt $state.settled7f){
            $day7=$stamp.Substring(0,10)
            if($state.repair7f -and $state.repair7f.Substring(0,10) -lt $day7){$day7=$state.repair7f.Substring(0,10)}
            $state.repair7f=$day7+'-'+[guid]::NewGuid().ToString('N')
        }
    }
}
function Update-Daily7F {
    $today7=[datetime]::UtcNow.AddHours(8).ToString('yyyy-MM-dd')
    if($script:retry7f -and (Get-Date) -lt $script:retry7f){return}
    try{
        if($state.settled7f -eq $today7 -and !$state.repair7f){
            $script:notice7f='7F 已結算至 '+([datetime]$today7).AddDays(-1).ToString('MM/dd')
            return
        }
        if($state.scopeInfo.failed -or !$state.scopeInfo.checked -or $offline7 -or $state.learningDirty){return}
        foreach($r in $state.records.Values){if(!$r.caseIndexed -or $r.pending7d){return}}
        $args7=@()
        if($state.repair7f){$args7+=@($state.repair7f)}
        $answer7=& $python -B -I -X utf8 (Join-Path $script:folder7f 'summary.py') @args7
        if($LASTEXITCODE -ne 0){throw 'daily summary unavailable'}
        $result7=$answer7|ConvertFrom-Json -AsHashtable -DateKind String
        if(!$result7.next){throw 'incomplete'}
        if($result7.done -and $result7.next -eq $today7){
            $state.settled7f=$today7
            $state.repair7f=$null
            $script:notice7f='7F 已結算至 '+([datetime]$today7).AddDays(-1).ToString('MM/dd')
            Save-Progress
        }else{$script:notice7f='7F 分批補算中'}
    }catch{
        $script:retry7f=(Get-Date).AddMinutes(3)
        $script:notice7f='7F 結算待重試'
    }
}
function Set-DraftPreference7F($source,$instruction,$entry){
    try{
        $addr7=Get-Smtp $source
        if(!$addr7){return}
        if(!$entry.label7f){
            $name7=([string]$source.SenderName -replace '\S+@\S+','' -replace '[^一-鿿A-Za-z0-9 ._-]','').Trim()
            if($name7){$entry.label7f=$name7.Substring(0,[Math]::Min(36,$name7.Length))}
        }
        $prefFile=Join-Path $script:folder7f 'preferences.json'
        if(!(Test-Path -LiteralPath $prefFile)){return}
        $stamp7=[IO.File]::GetLastWriteTimeUtc($prefFile).Ticks
        if($stamp7 -ne $script:prefStamp7f){
            $script:prefs7f=Get-Content -Raw -LiteralPath $prefFile -Encoding utf8|ConvertFrom-Json -AsHashtable
            $script:prefStamp7f=$stamp7
        }
        $body7=[string]$instruction.text
        $kind7=if($instruction.kind -eq 'forward' -and $instruction.trigger7d){'chase'}else{$instruction.kind}
        $lang7=if($body7 -match '[一-鿿]'){'zh'}else{'en'}
        $lookup7=@((Get-Key $addr7.ToLowerInvariant()),$kind7,[string]$instruction.team,$lang7) -join '|'
        $phrase=$script:prefs7f[$lookup7]
        if(($lang7 -eq 'zh' -and $phrase -cin @('謝謝。','感謝。')) -or ($lang7 -eq 'en' -and $phrase -cin @('Thanks.','Thank you.'))){
            $instruction.text=$body7 -creplace '(?<=\n)(謝謝。|感謝。|Thanks\.|Thank you\.)\z',$phrase
        }
    }catch{}
}