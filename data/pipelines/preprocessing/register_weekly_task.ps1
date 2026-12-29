<#
주 1회 자동 수집(collect_weekly.py)을 Windows 작업 스케줄러에 등록한다. DB는 고치지 않는다.

  powershell -ExecutionPolicy Bypass -File register_weekly_task.ps1 -DataDir <데이터 폴더> -Python <python.exe>

지우기: Unregister-ScheduledTask -TaskName "FITCH 주간 수집"
한 단계는 30분까지(collect_weekly.py), 전체는 3시간까지 기다린다.
컴퓨터가 꺼져 있어 놓친 실행은 다음에 켰을 때 한다. 로그인한 상태에서만 돈다.
#>
param(
    [Parameter(Mandatory)][string]$DataDir,
    [Parameter(Mandatory)][string]$Python,
    [string]$Day = "Monday",
    [string]$At = "10:00",
    [string]$TaskName = "FITCH 주간 수집"
)
$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "collect_weekly.py"
$data = (Resolve-Path $DataDir).Path.TrimEnd("\")
$exe = (Resolve-Path $Python).Path
$action = New-ScheduledTaskAction -Execute $exe -WorkingDirectory $PSScriptRoot `
    -Argument "-X utf8 `"$script`" --data-dir `"$data`""
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $Day -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings
