param([Parameter(Mandatory)][string]$Path)
$ErrorActionPreference='Stop'
[Diagnostics.Process]::GetCurrentProcess().PriorityClass='BelowNormal'
$lib=Join-Path $PSScriptRoot 'lib\ACadSharp.dll'
if((Get-FileHash -LiteralPath $lib).Hash -ne '35DD60D4F18AC6EEDF5CAF70E279EC572B34548993AAF2B50C8A2BDEAA4EF1F5'){throw 'library'}
Add-Type -Path $lib
$bytes=[IO.File]::ReadAllBytes($Path)
if($bytes.Length -lt 128 -or $bytes.Length -gt 20MB -or [Text.Encoding]::ASCII.GetString($bytes,0,6) -notmatch '^AC10(12|14|15|18|21|24|27|32)$'){throw 'format'}
$stream=[IO.MemoryStream]::new($bytes,$false)
$cfg=[ACadSharp.IO.DwgReaderConfiguration]::new()
$cfg.IgnoreProxyGraphics=$true
$cfg.KeepUnknownEntities=$false
$cfg.KeepUnknownNonGraphicalObjects=$false
$cfg.ReadSummaryInfo=$false
try{$doc=[ACadSharp.IO.DwgReader]::Read($stream,$cfg,$null)}finally{$stream.Dispose()}
$rows=[Collections.Generic.List[object]]::new()
$visited=[Collections.Generic.HashSet[uint64]]::new()
$script:shapes=@{}
$script:n=0
$script:cut=$false
function Read-Space($block,$depth){
    if(!$block -or !$visited.Add($block.Handle)){return}
    if($depth -gt 8 -or $block.IsUnloaded -or $block.Source -or ([int]$block.Flags -band 12)){$script:cut=$true;return}
    # Compare named block definitions only. Never link external references or infer a part from proximity.
    $role=switch -Regex ([string]$block.Name){
        '彈片|弹片|leaf[ _-]*spring|spring[ _-]*(?:contact|tab|finger|plate)' {'彈片';break}
        '外殼|外壳|housing|shell' {'外殼';break}
        '接頭|连接器|connector' {'接頭';break}
        '模具|mould|mold' {'模具';break}
    }
    $segments=[Collections.Generic.List[string]]::new()
    foreach($e in $block.Entities){
        if((++$script:n) -gt 50000 -or $rows.Count -ge 1500){$script:cut=$true;return}
        if($e.IsInvisible -or !$e.Layer.IsOn -or ([int]$e.Layer.Flags -band 1)){continue}
        if($role -and $segments.Count -lt 256){
            try{
                if($e.GetType().Name -eq 'Line'){
                    $v=$e.EndPoint-$e.StartPoint
                    $segments.Add(('L{0:F5},{1:F5},{2:F5}' -f [Math]::Abs($v.X),[Math]::Abs($v.Y),[Math]::Abs($v.Z)))
                }elseif($e.GetType().Name -in 'Circle','Arc'){
                    $segments.Add(('{0}{1:F5}' -f $e.GetType().Name,$e.Radius))
                }
            }catch{$script:cut=$true}
        }
        $val=''
        $kind='文字'
        if($e -is [ACadSharp.Entities.Insert]){
            $tags=[Collections.Generic.List[string]]::new()
            foreach($a in $e.Attributes){
                if($rows.Count -ge 1500){$script:cut=$true;break}
                if($a.IsInvisible -or ([int]$a.Flags -band 1) -or !$a.Layer.IsOn){continue}
                $text=([string]$a.Tag+' '+[string]$a.Value)
                if($a.Tag -match '^(PART_?NO|P/?N|MPN|料號|品號|QTY|QUANTITY|用量|數量)$' -and $a.Value -match '^[A-Za-z0-9_./-]{1,48}(?:\s*(?:PCS|EA|個|件))?$'){$tags.Add($text)}
                if($text.Length -le 500){$rows.Add(@{h=$a.Handle.ToString('X');k='屬性';v=$text})}
            }
            if($tags.Count -eq 2 -and $rows.Count -lt 1500){
                $rows.Add(@{h=$e.Handle.ToString('X');k='圖塊';v=($tags -join ' | ')})
            }
            Read-Space $e.Block ($depth+1)
            continue
        }elseif($e -is [ACadSharp.Entities.MText]){$val=$e.PlainText}
        elseif($e.GetType().Name -eq 'TextEntity'){$val=$e.Value}
        elseif($e -is [ACadSharp.Entities.Dimension]){
            $kind='標註'
            $val=$e.Text
            if(!$val -or $val -eq '<>'){
                if($e.GetType().Name -in 'DimensionLinear','DimensionAligned'){
                    try{
                        $distance=[double]$e.Measurement
                        if($distance -gt 0 -and $distance -lt 1e9){
                            $rows.Add(@{h=$e.Handle.ToString('X');k='量測';v=$distance.ToString('0.######',[Globalization.CultureInfo]::InvariantCulture)})
                        }
                    }catch{$script:cut=$true}
                }
                $script:cut=$true;continue
            }
        }
        if($val -and $val.Length -le 500){$rows.Add(@{h=$e.Handle.ToString('X');k=$kind;v=$val})}
        elseif($val){$script:cut=$true}
    }
    if($role -and $segments.Count -gt 0 -and $segments.Count -lt 256){
        $segments.Sort([StringComparer]::Ordinal)
        $key=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes(($segments -join '|'))))
        if(!$script:shapes[$role]){$script:shapes[$role]=@()}
        if($script:shapes[$role].Count -lt 32){$script:shapes[$role]+=$key}
    }
}
foreach($b in $doc.BlockRecords){if($b.Name -match '^\*(Model_Space|Paper_Space\d*)$'){Read-Space $b 0}}
[IO.File]::WriteAllText([IO.Path]::ChangeExtension($Path,'cad'),(@{rows=$rows.ToArray();partial=$script:cut;shapes=$script:shapes}|ConvertTo-Json -Compress -Depth 5))