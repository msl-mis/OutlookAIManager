. (Join-Path $PSScriptRoot '..\drawings\check.ps1')
# No Office applications. Use generated paths; never interpret an attachment name as a path.
function Read-TechFile($file,$extension,$milliseconds){
    $dir=Join-Path (Join-Path $topDir 'work') ('rfq6b-'+[guid]::NewGuid().ToString('N'))
    $path=Join-Path $dir ('document'+$extension)
    $resultPath=Join-Path $dir 'document.json'
    $proc=$null
    $null=New-Item -ItemType Directory -Path $dir -ErrorAction Stop
    try{
        $file.SaveAsFile($path)
        if((Get-Item -LiteralPath $path).Length -gt 20MB){throw 'size'}
        $watch=[Diagnostics.Stopwatch]::StartNew()
        $passes=if($extension -eq '.dwg'){@('cad','reader')}else{@('reader')}
        foreach($pass in $passes){
        $info=[Diagnostics.ProcessStartInfo]::new()
        $info.FileName=$python
        $info.UseShellExecute=$false
        $info.CreateNoWindow=$true
        $info.WorkingDirectory=$dir
        $info.Environment['TMP']=$dir
        $info.Environment['TEMP']=$dir
        $info.RedirectStandardError=$true
        $info.RedirectStandardOutput=$true
        if($pass -eq 'cad'){
            $info.FileName=Join-Path $PSHOME 'pwsh.exe'
            $argv=@('-NoProfile','-NonInteractive','-File',(Join-Path $base 'drawings\extract.ps1'),$path)
        }else{$argv=@('-I','-B','-X','utf8',(Join-Path $base 'attachments\reader.py'),$path,'--ocr')}
        foreach($arg in $argv){
            $info.ArgumentList.Add($arg)
        }
        $proc=[Diagnostics.Process]::Start($info)
        $drain1=$proc.StandardError.BaseStream.CopyToAsync([IO.Stream]::Null)
        $drain2=$proc.StandardOutput.BaseStream.CopyToAsync([IO.Stream]::Null)
        while(!$proc.WaitForExit(100)){
            $proc.Refresh()
            if($watch.ElapsedMilliseconds -gt $milliseconds -or $proc.PrivateMemorySize64 -gt 512MB){
                throw 'reader limit'
            }
        }
        if($proc.ExitCode -ne 0){throw 'reader failure'}
        $proc.Dispose()
        $proc=$null
        }
        if((Get-Item -LiteralPath $resultPath).Length -gt 2MB){throw 'reader failure'}
        return ([IO.File]::ReadAllText($resultPath)|ConvertFrom-Json -AsHashtable -DateKind String)
    }finally{
        if($proc){
            if(!$proc.HasExited){$proc.Kill();$proc.WaitForExit()}
            $proc.Dispose()
        }
        foreach($p in @($path,$resultPath,(Join-Path $dir 'document.cad'))){if([IO.File]::Exists($p)){[IO.File]::Delete($p)}}
        [IO.Directory]::Delete($dir)
    }
}
function Add-TechSummary($plan,$mail,$entry){
    if(!$plan.techMode){return}
    $lines=[Collections.Generic.List[string]]::new()
    $count=0
    $hits=0
    $values=[Collections.Generic.List[object]]::new()
    $drawings=[ordered]@{}
    $cad=[ordered]@{}
    $deep=[Collections.Generic.List[object]]::new()
    $deepPartial=$false
    $pages=0
    $read=0
    $check=$false
    $clock=[Diagnostics.Stopwatch]::StartNew()
    $items=$mail.Attachments
    for($i=1;$i -le $items.Count;$i++){
        if($i -gt 50){$lines.Add('其餘附件超出檢查上限，待確認');$check=$true;break}
        try{
            $file=$items.Item($i)
            $name=([string]$file.FileName -replace '[\p{Cc}\p{Cf}]',' ').Trim()
            $ext=[IO.Path]::GetExtension($name).ToLowerInvariant()
            if($ext -notin '.pdf','.docx','.xlsx','.doc','.xls','.docm','.xlsm','.xlsb','.dotx','.dwg','.dxf','.step','.stp','.zip','.7z','.rar','.png','.jpeg','.jpg','.tif','.tiff','.bmp','.webp'){continue}
            $hidden=$false
            try{$hidden=[bool]$file.PropertyAccessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/0x7FFE000B')}catch{}
            if($hidden){continue}
            if($plan.techMode -eq 'filename' -and $name -notmatch '詢價|報價|圖面|圖紙|規格|線材|線束|圖號|CAS-|RFQ|BOM|spec|drawing|cable|harness|datasheet|DWG'){continue}
            if($ext -in '.png','.jpeg','.jpg','.tif','.tiff','.bmp','.webp' -and $name -match '^(logo|signature|outlook-)'){continue}
            $lines.Add('')
            $lines.Add("附件 $i ｜ $name")
            if($ext -eq '.dwg'){$drawings["a$i"]=@{i=$i;facts=@();ok=$false};$cad["a$i"]="附件 $i　DWG 尚無可核實的文字，請核對原圖。"}
            if($ext -notin '.dwg','.pdf','.docx','.xlsx','.png','.jpeg','.jpg','.tif','.tiff','.bmp','.webp'){
                $lines.Add('待確認 ｜ 格式未支援，請核對原件')
                $check=$true;continue
            }
            if($file.Size -gt 20MB){$lines.Add('待確認 ｜ 超過 20 MiB');$check=$true;continue}
            $remaining=30000-$clock.ElapsedMilliseconds
            if($count -ge 8 -or $remaining -lt 500){$lines.Add('待確認 ｜ 超過單封處理上限');$check=$true;continue}
            $count++
            $r=Read-TechFile $file $ext ([Math]::Min([long]12000,[long]$remaining))
            if($ext -eq '.dwg' -and $r.cadBrief){$cad["a$i"]="附件 $i　"+(Add-DrawingChecks $r.cadBrief $mail.Subject)}
            if($ext -eq '.dwg' -and $r.cadBrief){
                $drawings["a$i"]=@{i=$i;facts=@($r.evidence);shapes=$r.shapes;ok=[bool]($r.evidence.Count -or $r.shapes.Count)}
            }
            foreach($fact in $r.deepRows){
                if($deep.Count -ge 400){$deepPartial=$true;break}
                $fact.index=$i
                $deep.Add($fact)
            }
            foreach($e in $r.evidence){
                if($ext -eq '.dwg'){continue}
                if($values.Count -ge 1200){$plan.riskPartial=$true;break}
                $e.index=$i
                $values.Add($e)
            }
            $pages+=[int]$r.ocrPages
            $read+=[int]$r.ocrRead
            if($r.lines.Count -or $r.deepRows.Count){$hits++}
            foreach($line in $r.lines){$lines.Add([string]$line)}
            foreach($note in $r.notes){$check=$true;$lines.Add("待確認 ｜ $note")}
        }catch{
            $check=$true
            $lines.Add("附件 $i 待確認 ｜ 無法讀取、資源超限或暫存清理異常")
        }
    }
    if($cad.Count){
        $brief=(@($cad.Values|Select-Object -First 3) -join ([Environment]::NewLine+[Environment]::NewLine))
        if($cad.Count -gt 3){$brief+=[Environment]::NewLine+'其餘 DWG 請另核對原件。'}
        $lines.Add($brief)
        if($plan.smart){$plan.smart.cadBrief=$brief}
    }
    if($deep.Count -and ($plan.smart -or $plan.drafts.Count -or $plan.rfqSummary)){
        try{
            $OutputEncoding=[Text.UTF8Encoding]::new($false)
            $payload=@{rows=$deep.ToArray();partial=($deepPartial -or $check)}|ConvertTo-Json -Depth 6 -Compress
            $report=$payload| & $python -I -B -X utf8 (Join-Path $base 'review\review.py')
            if($LASTEXITCODE){throw '6H'}
            $review=($report|ConvertFrom-Json -AsHashtable).brief
            if(!$review -or $review.Length -gt 2300){throw '6H limit'}
            $lines.Add($review)
            if($plan.smart){$plan.smart.review6h=$review}
            if(!$cad.Count){
                foreach($op in $plan.drafts){
                    if($op.kind -eq 'forward' -and $op.team -eq '工程'){$op.text+=[Environment]::NewLine+[Environment]::NewLine+$review}
                }
            }
            $entry.review6h='待確認'
        }catch{$check=$true;$entry.review6h='解析失敗';$lines.Add('工程圖面交叉核對未完成，請核對原件。')}
    }
    if($drawings.Count -and ($plan.smart -or @($plan.drafts|Where-Object team -eq '工程').Count)){
        try{
            $OutputEncoding=[Text.UTF8Encoding]::new($false)
            $packet=@{fields=$plan.riskFields;docs=@($drawings.Values);rows=$deep.ToArray();other=$values.ToArray()}|ConvertTo-Json -Depth 8 -Compress
            $raw=$packet| & $python -I -B -X utf8 (Join-Path $base 'digest\brief.py')
            if($LASTEXITCODE){throw '6I'}
            $out=$raw|ConvertFrom-Json -AsHashtable
            if(!$out.text -or $out.text.Length -gt 4500){throw '6I length'}
            $lines.Add('6I 圖面比較，僅供本機核對')
            foreach($detail in $out.audit){$lines.Add($detail)}
            $entry.review6i='待確認'
            $intro=$out.text
        }catch{
            $entry.review6i='解析失敗'
            $intro='工程同仁好，請依附件原圖核對規格及各款差異，協助評估成本、模具需求、樣品及量產交期。謝謝。'
        }
        if($plan.smart){$plan.smart.engineering6i=$intro}
        foreach($op in $plan.drafts){if($op.kind -eq 'forward' -and $op.team -eq '工程'){$op.text=$intro}}
    }
    if(!$lines.Count){return}
    $heading='6B 技術附件文字線索 ｜ 待確認'
    if($pages){
        $entry.ocrPages=$pages
        $entry.ocrRead=$read
        $heading+=" ｜ 6C OCR 辨識到文字 $read / $pages 頁或張"
    }
    if(!$plan.rfqSummary){$heading+="（僅有附件或技術線索，未確認詢價意圖）"}
    else{
        $plan.rfqSummary=$plan.rfqSummary.Replace('有附件，6A 未解析圖面與附件，請對照原檔','附件文字線索見下方 6B，仍需對照原檔')
        $plan.rfqSummary+="`n`n"}
    $plan.rfqSummary+=$heading+"`n保留各文件原始單位。表列用量不等於採購量，OCR 不判讀尺寸標線及接腳對應。`n"+($lines -join "`n")
    $entry.techStatus=if($check -or !$hits){'待核對'}else{'已擷取'}
    $plan.riskEvidence=$values.ToArray()
    $entry.techFiles=$hits
}
