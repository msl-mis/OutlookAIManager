function Test-ForwardRecipients($draft,$team){
    return ($team -in @('工程','生管','品保') -and $draft.Recipients.Count -eq 0)
}
function Set-ForwardRecipients($draft,$team){
    if(!(Test-ForwardRecipients $draft $team)){throw 'Review forward recipients'}
}
