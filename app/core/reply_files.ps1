function Get-VisibleSmtp($person){
    $smtp=[string]$person.Address
    $format='^[^/@\s,;<>]+@[^@\s,;<>]+$'
    if($smtp -notmatch $format){
        try{$smtp=[string]$person.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x39FE001F')}catch{$smtp=''}
        if($smtp -notmatch $format){$smtp=[string]$person.AddressEntry.GetExchangeUser().PrimarySmtpAddress}
    }
    if($smtp -notmatch $format){throw 'Check SMTP address'}
    return $smtp.ToLowerInvariant()
}
function Assert-ReplyPeople($draft,$expected){
    $people=$draft.Recipients
    if($people.Count -ne $expected.Count){throw 'Reply recipient count'}
    $seen=@{}
    for($i=1;$i -le $people.Count;$i++){
        $person=$people.Item($i)
        $smtp=Get-VisibleSmtp $person
        if(!$person.Resolved -or $seen.ContainsKey($smtp) -or $expected[$smtp] -ne [int]$person.Type){throw 'Review reply recipients'}
        $seen[$smtp]=$true
    }
}
function Set-ReplyPeople($draft,$source){
    $sender=Get-Smtp $source
    if(!$sender -or $sender -in $own -or $sender -match '[,;<>]'){throw 'Review sender'}
    $expected=@{}
    $expected[$sender]=1
    $domain=$sender.Split('@')[-1]
    if($domain -in @($own|ForEach-Object {$_.Split('@')[-1]})){
        if(!$draft.Recipients.ResolveAll()){throw 'Unresolved internal reply address'}
        Assert-ReplyPeople $draft $expected
        return $expected
    }else{
        foreach($person in $source.Recipients){
            if($person.Type -notin 1,2){continue}
            $smtp=Get-VisibleSmtp $person
            if($smtp -ne $sender -and $smtp -notin $own){$expected[$smtp]=2}
        }
    }
    # Only modify the unsaved Reply object. Do not inherit Reply-To or BCC.
    $people=$draft.Recipients
    for($i=$people.Count;$i -gt 0;$i--){$people.Remove($i)}
    foreach($smtp in $expected.Keys){
        $person=$people.Add([string]$smtp)
        $person.Type=$expected[$smtp]
    }
    if(!$people.ResolveAll()){throw 'Unresolved reply address'}
    Assert-ReplyPeople $draft $expected
    return $expected
}

# Work with one local file at a time. Never open the attachment in its application.
function Get-FileCounts($mail,$missingFromDraft=$null,$target=$null){
    $counts=@{}
    $files=$mail.Attachments
    if($null -eq $files){throw 'Missing attachments collection'}
    $total=$files.Count
    for($i=1;$i -le $total;$i++){
        $file=$files.Item($i)
        $hidden=$false
        try{$hidden=[bool]$file.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x7FFE000B')}catch{}
        if($hidden){continue}
        $cid=''
        try{$cid=[string]$file.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x3712001F')}catch{}
        if($cid -and $mail.BodyFormat -eq 2 -and ([string]$mail.HTMLBody).Contains(('cid:'+$cid.Trim('<','>')),[StringComparison]::OrdinalIgnoreCase)){continue}
        $name=[string]$file.FileName
        if(!$name -or $name.IndexOfAny([IO.Path]::GetInvalidFileNameChars()) -ge 0 -or
           $name -match '[. ]$|^(?:CON|PRN|AUX|NUL|COM\d|LPT\d)(?:\.|$)'){throw 'Review attachment name'}
        $dir=Join-Path (Join-Path $topDir 'work') ('att-'+[guid]::NewGuid().ToString('N'))
        $path=[IO.Path]::Combine($dir,$name)
        $null=New-Item -ItemType Directory -Path $dir -ErrorAction Stop
        try{
            $file.SaveAsFile($path)
            $digest=(Get-FileHash -LiteralPath $path -Algorithm SHA256 -ErrorAction Stop).Hash
            if(!$digest){throw 'Attachment verification unavailable'}
            $key=$digest+'|'+$name
            $counts[$key]=1+[int]$counts[$key]
            if($null -ne $target -and $counts[$key] -gt [int]$missingFromDraft[$key]){
                $null=$target.Attachments.Add($path,1)
            }
        }finally{
            if([IO.File]::Exists($path)){[IO.File]::Delete($path)}
            [IO.Directory]::Delete($dir)
        }
    }
    if($files.Count -ne $total){throw 'Source attachments changed'}
    return $counts
}
function Assert-DraftFiles($draft,$expected){
    # Both directions: nothing missing, nothing extra, same count for every file.
    $actual=Get-FileCounts $draft
    if($null -eq $expected){throw 'Review attachment content or count'}
    if($actual.Count -ne $expected.Count){throw 'Review attachment content or count'}
    foreach($key in $expected.Keys){
        if(!$actual.ContainsKey($key) -or [int]$actual[$key] -ne [int]$expected[$key]){throw 'Review attachment content or count'}
    }
    foreach($key in $actual.Keys){
        if(!$expected.ContainsKey($key) -or [int]$expected[$key] -ne [int]$actual[$key]){throw 'Review attachment content or count'}
    }
}