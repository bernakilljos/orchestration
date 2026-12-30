# _svc-start.ps1 -- register a logon Run entry for a silent .vbs launcher and start it once (R375 fc9d6559).
#   Shared by install.bat and 05-services.bat. ASCII only.
#   Missing / empty / folder path = nothing is registered and nothing is started ([WARN], rc 2).
#   Before this, an unset variable reached wscript as "" and Windows Script Host showed an error dialog.
#   rc: 0 = registered and launcher ended normally, 1 = registration or start failed or not confirmed, 2 = script file unusable
#   The launcher ending normally does not prove that the service itself keeps running.
param(
  [string]$Name = "",
  [string]$Vbs = "",
  [string]$Exe = "wscript.exe",
  [string]$RunKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run",
  [int]$WaitSec = 30
)
$ErrorActionPreference = "Stop"
$path = $Vbs.Trim().Trim('"').Trim()
if (-not $Name.Trim() -or -not $path -or -not (Test-Path -LiteralPath $path -PathType Leaf)) {
  Write-Output "[WARN] $Name script file not found - not registered, not started: '$path'"
  exit 2
}
$path = (Get-Item -LiteralPath $path).FullName
$service = ""
# The launcher X-silent.vbs runs %USERPROFILE%\.claude\X.ps1 (normally the one next to it) and hides its errors: without X.ps1 nothing would run and nobody would know.
if ($path -match '-silent\.vbs$') {
  $service = $path -replace '-silent\.vbs$', '.ps1'
  if (-not (Test-Path -LiteralPath $service -PathType Leaf)) {
    Write-Output "[WARN] $Name service file not found - not registered, not started: '$service'"
    exit 2
  }
}
$argLine = "//B //NoLogo `"$path`""
$rc = 0
try {
  New-ItemProperty -Path $RunKey -Name $Name -Value "$Exe $argLine" -PropertyType String -Force | Out-Null
  Write-Output "      $Name registered"
} catch {
  Write-Output "[WARN] $Name registration failed: $($_.Exception.Message)"
  $rc = 1
}
# One instance: stop the copy already running (same user folder, exact -File path) so that a reinstall runs the new code.
# Left alone (then two copies may run): a window opened by hand with -NoExit, and a copy that belongs to another user or whose owner is unknown.
if ($service) {
  try {
    $rx = '(?i)-File\s+"?' + [regex]::Escape($service) + '"?(\s|$)'
    $old = @(Get-CimInstance Win32_Process -ErrorAction Stop | Where-Object { $_.ProcessId -ne $PID -and $_.Name -match '^(powershell|pwsh)\.exe$' -and $_.CommandLine -match $rx -and $_.CommandLine -notmatch '(?i)\s"?([-\u2013-\u2015]{1,2}|/)noe(x|xi|xit)?"?\s' })
    $me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $seen = $old.Count
    $old = @($old | Where-Object { (Invoke-CimMethod -InputObject $_ -MethodName GetOwnerSid -ErrorAction SilentlyContinue).Sid -eq $me })
    # Ask the opened process object whether it ended. Get-Process still lists a stopped process for a moment, so the old check
    # reported "still running" and started nothing after the copy had already been stopped (8 of 12 runs).
    $left = @(); $stopped = 0; $kept = $seen - $old.Count
    foreach ($o in $old) {
      try { $q = [Diagnostics.Process]::GetProcessById([int]$o.ProcessId) } catch { continue }   # already gone
      try { $null = $q.Handle; $gap = ($q.StartTime - $o.CreationDate).TotalSeconds } catch {
        $gone = $false
        try { $gone = $q.HasExited } catch { }
        if (-not $gone) { $left += $o }   # access denied is not "ended"
        continue
      }
      if ([Math]::Abs($gap) -gt 2) { continue }   # the pid was reused by another program
      try { $q.Kill() } catch { }
      if ($q.WaitForExit(10000)) { $stopped++ } else { $left += $o }
    }
  } catch {
    Write-Output "[WARN] $Name running copy could not be checked - not started: $($_.Exception.Message)"
    exit 1
  }
  if ($left.Count) {
    Write-Output "[WARN] $Name previous copy is still running (pid $($left.ProcessId -join ',')) - not started"
    exit 1
  }
  if ($stopped) { Write-Output "      $Name previous copy stopped" }
  if ($kept) { Write-Output "[WARN] $Name another copy was left running (other user or unknown owner)" }
}
try {
  $p = Start-Process -FilePath $Exe -ArgumentList $argLine -WindowStyle Hidden -PassThru
  $null = $p.Handle
} catch {
  Write-Output "[WARN] $Name start failed: $($_.Exception.Message)"
  exit 1
}
if (-not $p.WaitForExit($WaitSec * 1000)) {
  Write-Output "[WARN] $Name launcher still running after $WaitSec s - start not confirmed"
  exit 1
}
if ($p.ExitCode -ne 0) {
  Write-Output "[WARN] $Name launcher ended with code $($p.ExitCode)"
  exit 1
}
Write-Output "      $Name start requested (service itself not verified)"
exit $rc
