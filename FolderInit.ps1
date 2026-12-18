$ErrorActionPreference='Stop'
$base=Join-Path $PSScriptRoot 'app'  # 程式在 app 資料夾
. (Join-Path $base 'core\input.ps1')
. (Join-Path $base 'core\scope.ps1')
$guard=$null
# Only store identifiers. No scan, item access, draft creation or history startup.
function Save-Progress {
    $temp=$db+'.folder.tmp'
    [IO.File]::WriteAllText($temp,($state|ConvertTo-Json -Depth 12 -Compress))
    [IO.File]::Move($temp,$db,$true)
}
function Initialize-Destination($ctx){
    $inbox=$ctx.GetDefaultFolder(6)
    $sent=$ctx.GetDefaultFolder(5)
    $drafts=$ctx.GetDefaultFolder(16)
    if(!$inbox.StoreID -or $inbox.StoreID -ne $drafts.StoreID -or $inbox.StoreID -ne $sent.StoreID){return 12}
    $store=Get-Key $inbox.StoreID
    if(!@($ctx.Accounts|Where-Object {$_.SmtpAddress -match '@' -and $_.DeliveryStore.StoreID -eq $inbox.StoreID}).Count){return 12}
    $path=Join-Path $base 'core\settings.json'
    $settings=Get-Content -LiteralPath $path -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String
    if(!$settings.teamMode -or ($settings.store -and $settings.store -ne $store)){return 12}
    $db=Join-Path $base 'core\progress.json'
    if(Test-Path -LiteralPath $db){
        $state=Get-Content -LiteralPath $db -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String
        if($state.store -ne $store -or !$settings.store){return 12}
    }else{
        $now=(Get-Date).ToString('s')
        $state=@{start=$now;last=$now;store=$store;records=@{}}
    }
    if(!$settings.store){
        $settings.store=$store
        [IO.File]::WriteAllText("$path.tmp",($settings|ConvertTo-Json -Depth 5))
        [IO.File]::Move("$path.tmp",$path,$true)
    }
    try{
        $folder=Resolve-AiDestination
        $verified=$ctx.GetFolderFromID($folder.EntryID,$inbox.StoreID)
        if(!$verified.EntryID -or $verified.EntryID -ne $state.aiDraftFolder -or $verified.StoreID -ne $inbox.StoreID -or $verified.Name -cne 'AI秘書' -or $verified.DefaultItemType -ne 0){return 14}
        if($settings.caseTracking -and $settings.learning){
            $aiDrafts=$folder
            . (Join-Path $base 'briefing\morning.ps1')
            $brief=Resolve-BriefFolder
            if(!$brief.EntryID){return 14}
            Save-Progress
        }
        return 0
    }catch{if($_.Exception.Message -eq 'ambiguous'){return 13};return 14}
}
try{
    try{
        $guard=[IO.File]::Open((Join-Path $base 'habits\session.lock'),'OpenOrCreate','ReadWrite','ReadWrite')
        $guard.Lock(0,1)
    }catch{exit 15}
    $sid=(Get-Process -Id $PID).SessionId
    if(!(Get-Process OUTLOOK -ErrorAction SilentlyContinue|Where-Object SessionId -eq $sid)){exit 11}
    $app=New-Object -ComObject Outlook.Application
    $result=Initialize-Destination $app.Session
    exit $result
}catch{exit 16}finally{if($guard){$guard.Dispose()}}
