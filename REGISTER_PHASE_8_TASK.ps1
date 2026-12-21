<#
Optional: register a daily local run in Windows Task Scheduler.
The task uses the current logged-in user and needs no stored password.
Run this script manually from the extracted project, after the demo passes.
#>
param(
    [string]$At = "08:00",
    [string]$Source = "data/raw/dirty",
    [string]$TaskName = "MarketingIntelligence-Phase8",
    [switch]$Replace
)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$sourcePath = if ([IO.Path]::IsPathRooted($Source)) { $Source } else { Join-Path $root $Source }
if (!(Test-Path -LiteralPath $sourcePath -PathType Container)) {
    throw "Source folder not found: $sourcePath"
}
$sourcePath = (Resolve-Path -LiteralPath $sourcePath).Path
$time = [DateTime]::ParseExact($At, "HH:mm", [Globalization.CultureInfo]::InvariantCulture)
if (Get-Command py -ErrorAction SilentlyContinue) {
    $python = (& py -3 -c "import sys; print(sys.executable)").Trim()
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $python = (& python -c "import sys; print(sys.executable)").Trim()
} else {
    throw "Python 3.10+ is required."
}
if (!(Test-Path -LiteralPath $python -PathType Leaf)) { throw "Python executable not found." }
& $python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)"
if ($LASTEXITCODE -ne 0) { throw "Python 3.10+ is required." }
$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing -and !$Replace) { throw "Task already exists. Use -Replace only if you want to update it." }
$argsString = "-m src.orchestrate --source `"$sourcePath`" --workspace `"$root`""
$action = New-ScheduledTaskAction -Execute $python -Argument $argsString -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At $time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 1)
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
$register = @{
    TaskName = $TaskName
    Action = $action
    Trigger = $trigger
    Settings = $settings
    Principal = $principal
    Description = "Daily local marketing data ingestion, quality gate, warehouse and dashboard refresh."
}
if ($Replace) { $register.Force = $true }
Register-ScheduledTask @register | Out-Null
Write-Host "Scheduled '$TaskName' daily at $At (local time)."
Write-Host "To run immediately: Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "To inspect: Get-ScheduledTaskInfo -TaskName '$TaskName'"
Write-Host "Runs only when this user is logged in; laptop must be available."
