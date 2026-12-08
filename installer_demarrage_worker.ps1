$ErrorActionPreference = 'Stop'
$racine = $PSScriptRoot
$python = Join-Path $racine '.venv\Scripts\pythonw.exe'
foreach ($f in @($python, (Join-Path $racine 'demarrer_worker_auto.py'), (Join-Path $racine 'liaison_video.py'), (Join-Path $racine 'worker_video.py'))) {
    if (-not (Test-Path -LiteralPath $f)) { throw "Fichier absent : $f" }
}
$action = New-ScheduledTaskAction -Execute $python -Argument ('"' + (Join-Path $racine 'demarrer_worker_auto.py') + '"') -WorkingDirectory $racine
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'Agence-Worker-Video-Local' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'File et worker video locaux, aucun serveur Cloud configure.' -Force | Out-Null
Start-ScheduledTask -TaskName 'Agence-Worker-Video-Local'
Write-Host 'Demarrage automatique configure a chaque ouverture de session Windows.'
Write-Host 'Journal : resultats_worker\demarrage.log'
Write-Host 'Le PC doit rester allume et hors veille pour travailler. Le Cloud n est pas encore connecte.'
