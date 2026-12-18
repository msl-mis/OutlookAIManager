# The allow-list is created from the existing live scan. No additional Outlook folders.
function Start-HistoryScan($tree,$today){
    $root=Join-Path $base 'archive'
    $list=Join-Path $root 'scope.json'
    $progress=Join-Path $root 'progress.json'
    if(!(Test-Path -LiteralPath $list)){
        if(!$tree.boxes.Count -or $tree.errors){return '等候確認資料夾範圍'}
        $targets=@($tree.boxes | ForEach-Object {Get-Key $_.EntryID})
        $scope=@{store=$settings.store;folders=$targets;since=$today.AddYears(-1).ToString('s');until=$today.ToString('s')}
        [IO.File]::WriteAllText("$list.tmp",($scope|ConvertTo-Json -Depth 4 -Compress))
        [IO.File]::Move("$list.tmp",$list,$false)
    }
    $msg='準備分批回查'
    if(Test-Path -LiteralPath $progress){
        $h=Get-Content -LiteralPath $progress -Raw -Encoding utf8|ConvertFrom-Json -AsHashtable -DateKind String
        if($h.store -ne $settings.store){return '信箱待確認'}
        $msg="$($h.status) $($h.done)/$($h.total) 夾，詢價 $($h.indexed)，需核對 $($h.issues)"
        if($h.finished -or $h.blocked){return $msg}
    }
    if($script:historyProcess -and !$script:historyProcess.HasExited){return $msg}
    if($script:historyRetry -and (Get-Date) -lt $script:historyRetry){return '背景回查等待重試'}
    $script:historyRetry=(Get-Date).AddMinutes(3)
    $info=[Diagnostics.ProcessStartInfo]::new()
    $info.FileName=(Get-Process -Id $PID).Path
    $info.UseShellExecute=$false
    $info.CreateNoWindow=$true
    $info.WorkingDirectory=$root
    foreach($a in @('-NoLogo','-NoProfile','-NonInteractive','-STA','-File',(Join-Path $root 'backfill.ps1'),'-OwnerId',[string]$PID)){$info.ArgumentList.Add($a)}
    $script:historyProcess=[Diagnostics.Process]::Start($info)
    try{$script:historyProcess.PriorityClass='BelowNormal'}catch{}
    return $msg
}
