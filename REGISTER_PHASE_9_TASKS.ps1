<#
Register two local tasks after the Phase 9 demo passes:
Daily pipeline + health check; independent hourly watchdog.
The script does not install automatically and needs no stored password.
#>
param(
    [string]$At = "08:00",
    [string]$Source = "data/raw/dirty",
    [string]$TaskPrefix = "MarketingIntelligence-Phase9",
    [ValidateRange(1,8760)][int]$MaxAgeHours = 30,
    [ValidateRange(1,1440)][int]$MaxRunMinutes = 60,
    [switch]$Replace
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$sourcePath = if ([IO.Path]::IsPathRooted($Source)) { $Source } else { Join-Path $root $Source }
if (!(Test-Path -LiteralPath $sourcePath -PathType Container)) { throw "Source folder not found: $sourcePath" }
$sourcePath = (Resolve-Path -LiteralPath $sourcePath).Path
$time = [DateTime]::ParseExact($At, "HH:mm", [Globalization.CultureInfo]::InvariantCulture)
if (Get-Command py -ErrorAction SilentlyContinue) {
    $python = (& py -3 -c "import sys; print(sys.executable)").Trim()
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $python = (& python -c "import sys; print(sys.executable)").Trim()
} else { throw "Python 3.10+ is required." }
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw "Python executable not found." }
& $python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"
if ($LASTEXITCODE -ne 0) { throw "Python 3.10+ is required." }
$oldTask = Get-ScheduledTask -TaskName "MarketingIntelligence-Phase8" -ErrorAction SilentlyContinue
if ($oldTask -and $oldTask.State -ne "Disabled") {
    throw "A Phase 8 task is enabled. Disable it manually before registering Phase 9 to avoid duplicate runs."
}
$names = @("$TaskPrefix-Pipeline","$TaskPrefix-Watchdog")
foreach ($name in $names) {
    if ((Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) -and !$Replace) {
        throw "Task '$name' already exists. Use -Replace only if you want to update both tasks."
    }
}
$sharedArgs = "--workspace `"$root`" --max-age-hours $MaxAgeHours --max-run-minutes $MaxRunMinutes"
$pipelineArgs = "-m src.scheduled_run --source `"$sourcePath`" $sharedArgs"
$watchdogArgs = "-m src.monitor $sharedArgs"
$pipelineAction = New-ScheduledTaskAction -Execute $python -Argument $pipelineArgs -WorkingDirectory $root
$watchdogAction = New-ScheduledTaskAction -Execute $python -Argument $watchdogArgs -WorkingDirectory $root
$daily = New-ScheduledTaskTrigger -Daily -At $time
# Twenty-four explicit daily triggers provide an independent hourly check.
$hourly = @(foreach ($hour in 0..23) {
    New-ScheduledTaskTrigger -Daily -At ([DateTime]::Today.AddHours($hour))
})
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$pipelineSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes ($MaxRunMinutes+15))
$watchdogSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
$a = @{TaskName=$names[0];Action=$pipelineAction;Trigger=$daily;Settings=$pipelineSettings;Principal=$principal;Description="Daily marketing pipeline and monitoring"}
$b = @{TaskName=$names[1];Action=$watchdogAction;Trigger=$hourly;Settings=$watchdogSettings;Principal=$principal;Description="Hourly independent pipeline freshness and integrity watchdog"}
if ($Replace) { $a.Force=$true; $b.Force=$true }
Register-ScheduledTask @a | Out-Null
try { Register-ScheduledTask @b | Out-Null } catch {
    Write-Warning "Pipeline task was registered, but watchdog registration failed. Inspect both task names before retrying."
    throw
}
Write-Host "Registered '$($names[0])' daily at $At and '$($names[1])' hourly."
Write-Host "Start-ScheduledTask -TaskName '$($names[0])'"
Write-Host "Get-ScheduledTaskInfo -TaskName '$($names[0])'"
Write-Host "Both jobs run only while this user is logged in and the laptop is available."
