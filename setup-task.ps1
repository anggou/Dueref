# duoref_ui auto-revive task (no battery restrictions)
# Every 5 min: run-ui-hidden.vbs -> no-op if server alive, restart if dead
# Uses $PSScriptRoot so the repo can live at any path.
$ErrorActionPreference = 'Stop'
$vbs = Join-Path $PSScriptRoot 'run-ui-hidden.vbs'
$a = New-ScheduledTaskAction -Execute 'wscript.exe' -Argument ('"' + $vbs + '"')
$t = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'duoref_ui' -Action $a -Trigger $t -Settings $s -Force | Out-Null
$task = Get-ScheduledTask -TaskName 'duoref_ui'
Write-Output ("registered: " + $task.TaskName)
Write-Output ("DisallowStartIfOnBatteries: " + $task.Settings.DisallowStartIfOnBatteries + " (want False)")
Write-Output ("StopIfGoingOnBatteries: " + $task.Settings.StopIfGoingOnBatteries + " (want False)")
$info = Get-ScheduledTaskInfo -TaskName 'duoref_ui'
Write-Output ("NextRunTime: " + $info.NextRunTime)
