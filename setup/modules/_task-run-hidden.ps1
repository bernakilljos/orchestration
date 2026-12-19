# _task-run-hidden.ps1 -TaskName <name> -Vbs <path to run-hidden.vbs> [-Revert]
# _task-run-hidden.ps1 -TaskName <name> -Vbs <vbs> -Expect <wrapper> [-ExpectInterval PT10M] [-Snapshot <json>]
#
# Wraps every action of an already-registered scheduled task with the shared hidden
# launcher (.claude/scripts/run-hidden.vbs) so scheduled runs never open a console window.
# Same post-registration pattern as _task-allow-battery.bat: the module registers the task
# with schtasks as before (schedule, account, run level, enabled state untouched), then
# calls this once. Only the action's Execute/Arguments change.
#   - idempotent: an action that already runs wscript.exe is left as is (no double wrap)
#   - -Revert restores the original Execute/Arguments (rollback)
#   - missing run-hidden.vbs -> task left unchanged (still runs, just visible), exit 4
#   - a wscript action wrapping an OLD run-hidden.vbs path is re-wrapped with -Vbs (R375 65272410);
#     a wscript action that is not our launcher pattern is left as is (wscript opens no console)
#   - -Expect: read-only check, no change. Pass only if the task has exactly ONE action and that
#     action is either <wrapper> with no arguments, or wscript.exe //B //NoLogo "<Vbs>" "<wrapper>"
#     with nothing after it (exact path match, case-insensitive · not a substring search), and,
#     with -ExpectInterval, a trigger repeats at that interval. -Snapshot <json> reads
#     {"Actions":[{"Execute","Arguments"}],"Triggers":[{"Interval","Enabled"}]} instead of the scheduler (tests).
#     12-19 follow-up (review c2dcf188): -ExpectInterval = exactly ONE enabled trigger and it repeats at that interval
#     (a disabled PT10M or an extra enabled trigger = mismatch) · wscript host must be bare wscript.exe or the one in
#     %SystemRoot%\System32 / SysWOW64 (same file name elsewhere = mismatch) · -ExpectHidden = only the wrapped form passes
#     (after the hidden post step a direct wrapper action means the console window may show).
# Exit: 0 changed or nothing to do (or -Expect matched) · 3 task not found · 4 vbs missing
#       5 update failed · 6 -Expect mismatch
# ASCII only on purpose (PowerShell 5.1 reads BOM-less .ps1 in the ANSI code page).
param(
  [Parameter(Mandatory = $true)][string]$TaskName,
  [string]$Vbs = "",
  [switch]$Revert,
  [string]$Expect = "",
  [string]$ExpectInterval = "",
  [string]$Snapshot = "",
  [switch]$ExpectHidden
)
$ErrorActionPreference = "Stop"

function Get-NormPath([string]$p) {
  $p = ([string]$p).Trim().Trim('"')
  if (-not $p) { return "" }
  try { return [System.IO.Path]::GetFullPath($p).TrimEnd('\').ToLowerInvariant() } catch { return $p.ToLowerInvariant() }
}
$wrapRx = '^//B //NoLogo "(?<vbs>[^"]*run-hidden\.vbs)" "(?<exe>[^"]+)"(?: (?<rest>.*))?$'

if ($Expect) {
  if ($Snapshot) {
    try { $snap = Get-Content -LiteralPath $Snapshot -Raw -Encoding UTF8 | ConvertFrom-Json } catch { Write-Host "  [run-hidden] snapshot unreadable"; exit 3 }
    $acts = @($snap.Actions)
    $trigs = @($snap.Triggers | ForEach-Object { [pscustomobject]@{ Interval = [string]$_.Interval; Enabled = ($_.Enabled -ne $false) } })
  } else {
    try { $tq = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop } catch { Write-Host "  [run-hidden] task not found: $TaskName"; exit 3 }
    $acts = @($tq.Actions)
    $trigs = @($tq.Triggers | ForEach-Object { [pscustomobject]@{ Interval = [string]$_.Repetition.Interval; Enabled = [bool]$_.Enabled } })
  }
  if ($acts.Count -ne 1) { Write-Host "  [run-hidden] $TaskName has $($acts.Count) actions (expected 1)"; exit 6 }
  $want = Get-NormPath $Expect
  $ex = ([string]$acts[0].Execute).Trim().Trim('"')
  $ar = ([string]$acts[0].Arguments).Trim()
  $ok = $false
  if ((Split-Path $ex -Leaf) -ieq "wscript.exe") {
    $hosts = @((Get-NormPath (Join-Path $env:SystemRoot "System32\wscript.exe")), (Get-NormPath (Join-Path $env:SystemRoot "SysWOW64\wscript.exe")))
    $hostOk = ($ex -ieq "wscript.exe") -or ($hosts -contains (Get-NormPath $ex))
    if ($hostOk -and $ar -match $wrapRx -and -not $Matches['rest'] -and (Get-NormPath $Matches['exe']) -eq $want -and (-not $Vbs -or (Get-NormPath $Matches['vbs']) -eq (Get-NormPath $Vbs))) { $ok = $true }
  } elseif ((Get-NormPath $ex) -eq $want -and -not $ar -and -not $ExpectHidden) { $ok = $true }
  if (-not $ok) { Write-Host "  [run-hidden] $TaskName action does not match ${Expect}: $ex $ar"; exit 6 }
  if ($ExpectInterval) {
    $on = @($trigs | Where-Object { $_.Enabled })
    if ($on.Count -ne 1 -or $on[0].Interval -ne $ExpectInterval) {
      Write-Host "  [run-hidden] $TaskName needs exactly one enabled $ExpectInterval trigger (enabled: $(@($on | ForEach-Object { $_.Interval }) -join ','))"; exit 6
    }
  }
  exit 0
}

# NO-SCHTASKS killswitch: no scheduler change at all (rollback with -Revert still allowed)
if (-not $Revert -and (Test-Path (Join-Path $env:USERPROFILE ".claude\NO-SCHTASKS"))) { exit 0 }

try { $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop } catch {
  Write-Host "  [run-hidden] task not found: $TaskName"
  exit 3
}

$changed = $false
foreach ($a in @($t.Actions)) {
  $exe = ([string]$a.Execute).Trim().Trim('"')
  $isWscript = ((Split-Path $exe -Leaf) -ieq "wscript.exe")
  if ($Revert) {
    if ($isWscript -and ([string]$a.Arguments) -match $wrapRx) {
      $a.Execute = $Matches['exe']
      $a.Arguments = [string]$Matches['rest']
      $changed = $true
    }
    continue
  }
  if ($isWscript) {
    # our launcher pattern but an old/other run-hidden.vbs path -> re-wrap with the current one
    if ($Vbs -and (Test-Path -LiteralPath $Vbs) -and ([string]$a.Arguments) -match $wrapRx -and (Get-NormPath $Matches['vbs']) -ne (Get-NormPath $Vbs)) {
      $new = '//B //NoLogo "' + $Vbs + '" "' + $Matches['exe'] + '"'
      if ($Matches['rest']) { $new = $new + ' ' + $Matches['rest'] }
      $a.Arguments = $new
      $changed = $true
    }
    continue
  }
  if (-not $Vbs -or -not (Test-Path -LiteralPath $Vbs)) {
    Write-Host "  [run-hidden] launcher missing: $Vbs -- $TaskName left unchanged"
    exit 4
  }
  $args0 = ([string]$a.Arguments).Trim()
  $new = '//B //NoLogo "' + $Vbs + '" "' + $exe + '"'
  if ($args0) { $new = $new + ' ' + $args0 }
  $a.Execute = "wscript.exe"
  $a.Arguments = $new
  $changed = $true
}

if (-not $changed) { exit 0 }
try {
  Set-ScheduledTask -InputObject $t -ErrorAction Stop | Out-Null
} catch {
  Write-Host "  [run-hidden] update failed for ${TaskName}: $($_.Exception.Message)"
  exit 5
}
if ($Revert) { Write-Host "  [run-hidden] $TaskName restored" } else { Write-Host "  [run-hidden] $TaskName runs hidden" }
exit 0
