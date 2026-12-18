function Get-RiskDirectory {
    if($db -eq (Join-Path $base 'phase5\progress.json')){return (Join-Path $base 'phase6d\queue')}
    return (Join-Path $base 'work\mock6d')
}
function Add-RiskJob($plan,$entry,$day,$name){
    $dir=Get-RiskDirectory
    $null=[IO.Directory]::CreateDirectory($dir)
    $stem=[IO.Path]::GetFileNameWithoutExtension($name)
    if($stem -notmatch '^\d{6}-[a-f0-9]{16}$' -or $day -notmatch '^\d{4}-\d\d-\d\d$'){throw 'Invalid report key'}
    $path=Join-Path $dir ($day+'_'+$stem+'.json')
    $data=@{fields=$plan.riskFields;evidence=$plan.riskEvidence;rfq=[bool]$plan.riskRfq
            partial=($entry.techStatus -in @('待核對','解析失敗') -or $plan.riskPartial)}
    if($script:enable6F -and $plan.history){
        $data.history=$plan.history
        $data.historyStore=$settings.store
    }
    if($plan.historyError){$entry.historyIssue=$true}
    if($plan.smart -and $entry.draftTicket){
        $data.smart=$plan.smart
        $data.ticket=$entry.draftTicket
        $entry.jobName=[IO.Path]::GetFileName($path)
    }
    [IO.File]::WriteAllText("$path.tmp",($data|ConvertTo-Json -Depth 10 -Compress))
    [IO.File]::Move("$path.tmp",$path,$true)
}
function Start-RiskWorker {
    $dir=Get-RiskDirectory
    if($script:riskProc){
        if(!$script:riskProc.HasExited){return '背景核對中'}
        $script:riskCode=$script:riskProc.ExitCode
        $script:riskProc.Dispose()
        $script:riskProc=$null
    }
    $count=if(Test-Path -LiteralPath $dir){@(Get-ChildItem -LiteralPath $dir -Filter '*.json' -File).Count}else{0}
    if(!$count){if($script:riskCode){return '請核對 6D 狀態'};return '待命'}
    if($script:riskNext -and (Get-Date) -lt $script:riskNext){return "待處理 $count"}
    $script:riskNext=(Get-Date).AddSeconds(45)
    $info=[Diagnostics.ProcessStartInfo]::new()
    $info.FileName=$python
    $info.UseShellExecute=$false
    $info.CreateNoWindow=$true
    $info.WorkingDirectory=$dir
    foreach($arg in @('-I','-B','-X','utf8',(Join-Path $base 'phase6d\worker.py'))){$info.ArgumentList.Add($arg)}
    if($dir -eq (Join-Path $base 'work\mock6d')){$info.ArgumentList.Add('--mock')}
    $script:riskProc=[Diagnostics.Process]::Start($info)
    try{$script:riskProc.PriorityClass='BelowNormal'}catch{}
    return "已排程 $count"
}
