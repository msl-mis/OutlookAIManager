# 早報讀取主旨的回歸測試。全部使用假的 Outlook 物件與虛構資料，不會連線 Outlook。
# 執行：runtime\pwsh\pwsh.exe -NoProfile -NonInteractive -File tests\briefing.tests.ps1
$ErrorActionPreference='Stop'
$app=Join-Path (Split-Path $PSScriptRoot -Parent) 'app'
. (Join-Path $app 'core\input.ps1')
. (Join-Path $app 'core\actions.ps1')
. (Join-Path $app 'briefing\morning.ps1')
class FakeSession {
    [hashtable]$items=@{}
    [bool]$Busy=$false
    [object] GetItemFromID([string]$id,[string]$store){
        if($this.Busy){throw [Runtime.InteropServices.COMException]::new('busy',-2147417846)}  # 0x8001010A
        if(!$this.items.ContainsKey($id)){throw 'Not found'}
        return $this.items[$id]
    }
}
$script:fail=0
function Check([string]$name,[scriptblock]$test){
    $ok=$false
    try{$ok=(& $test) -eq $true}catch{Write-Host $_}
    if($ok){Write-Host "  通過  $name"}else{$script:fail++;Write-Host "  失敗  $name"}
}
$ctx=[FakeSession]::new()
$inbox=@{StoreID='STORE'}
$state=@{records=@{}}
function New-Case([string]$eid,[string]$subject){
    $k=Get-Key $eid
    $state.records[$k]=@{eid=$eid;subjectHash=(Get-Key ('s'+$subject));actions=@()}
    $ctx.items[$eid]=@{Subject=$subject}
    return $k
}
function Mark($k){return "<!--mail:$k-->讀不到<!--/mail-->"}

$a=New-Case 'A' 'RE: Valve <DN50> & $1 詢價'
$b=New-Case 'B' '交期確認'
Check '多封信各自填入主旨，特殊符號正確顯示' {(Add-BriefSubjects ('頭'+(Mark $a)+'|'+(Mark $b)+'尾')) -ceq '頭RE: Valve &lt;DN50&gt; &amp; $1 詢價|交期確認尾'}
$ctx.items.Remove('B')
Check '原信不見時顯示說明' {(Add-BriefSubjects (Mark $b)) -ceq '讀不到'}
$state.records[$b].actions=@(@{kind='reply';item7d='DRAFT'})
$ctx.items['DRAFT']=@{Subject='交期確認'}
Check '原信不見時改讀草稿的主旨' {(Add-BriefSubjects (Mark $b)) -ceq '交期確認'}
$ctx.items['DRAFT']=@{Subject='別封信'}
Check '主旨和紀錄對不上就不採用' {(Add-BriefSubjects (Mark $b)) -ceq '讀不到'}
Check '沒有紀錄的信顯示說明' {(Add-BriefSubjects (Mark ('0'*64))) -ceq '讀不到'}
$e=New-Case 'E' ''
Check '原信沒有主旨時註明' {(Add-BriefSubjects (Mark $e)) -ceq '（無主旨）'}
$ctx.Busy=$true
Check 'Outlook 忙碌時整份稍後重試' {try{$null=Add-BriefSubjects (Mark $a);$false}catch{$true}}
if($script:fail){exit 1}
Write-Host '全部通過'
exit 0
