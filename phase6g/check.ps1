function Add-DrawingChecks([string]$brief,[string]$subject){
    if(!$brief -or !$brief.Contains('・') -or $brief.Contains('報價前請協助確認')){return $brief}
    $q=[Collections.Generic.List[string]]::new()
    $draw=[regex]::Match($brief,'(?m)^・圖號　([^\r\n]+)')
    $id=[regex]::Match($subject,'(?i)\b(?:inquiry|enquiry|rfq)\s+(?:for\s+)?([a-z0-9]+(?:[-_][a-z0-9]+)+)(?=\s|$)')
    if($draw.Success -and $id.Success){
        $ref=$id.Groups[1].Value
        $drawingIds=($draw.Groups[1].Value -replace ' #[A-Fa-f0-9]+','').Split('、')
        $same=@($drawingIds|Where-Object {($_ -replace '[^a-zA-Z0-9]','').EndsWith(($ref -replace '[-_]',''),[StringComparison]::OrdinalIgnoreCase)})
        if(!$same.Count){$q.Add("主旨編號 $ref 與摘錄圖號未直接對上，請核對兩者的對應關係及適用版次。")}
    }elseif(!$draw.Success){$q.Add('請確認本次報價適用的圖號及版次。')}
    if($brief -match '(?m)^・線長候選　([^\r\n]+)' -and $Matches[1] -notmatch '±|\+/-'){
        $q.Add('線長摘錄未帶公差，請確認是否為成品全長、量測起訖及適用公差。')
    }elseif($brief.Contains('・尺寸') -and !$brief.Contains('・線長候選')){$q.Add('請核對各尺寸所指部位，並確認成品長度及公差。')}
    if($brief.Contains('・接腳標示')){$q.Add('請依原圖逐腳核對兩端接頭、腳位與線色，不依文字排列推定接線。')}
    if($brief.Contains('・屏蔽')){$q.Add('請確認屏蔽結構、兩端接地及端接方式。')}
    if(!$q.Count){return $brief}
    $intro=$brief -replace '請依原圖核對版次、尺寸起訖、公差、各零件用量與接線對應。文字標示無法單獨確認組裝關係。',''
    $questions=for($i=0;$i -lt $q.Count;$i++){"$($i+1). $($q[$i])"}
    return ($intro.TrimEnd()+[Environment]::NewLine+[Environment]::NewLine+'報價前請協助確認'+[Environment]::NewLine+($questions -join [Environment]::NewLine))
}