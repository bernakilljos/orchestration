# _task-run-hidden.ps1 -TaskName <name> -Vbs <path to run-hidden.vbs> [-Revert]
#
# Wraps every action of an already-registered scheduled task with the shared hidden
# launcher (.claude/scripts/run-hidden.vbs) so scheduled runs never open a console window.
# Same post-registration pattern as _task-allow-battery.bat: the module registers the task
# with schtasks as before (schedule, account, run level, enabled state untouched), then
# calls this once. Only the action's Execute/Arguments change.
#   - idempotent: an action that already runs wscript.exe is left as is (no double wrap)
#   - -Revert restores the original Execute/Arguments (rollback)
#   - missing run-hidden.vbs -> task left unchanged (still runs, just visible), exit 4
# Exit: 0 changed or nothing to do · 3 task not found · 4 vbs missing · 5 update failed
# ASCII only on purpose (PowerShell 5.1 reads BOM-less .ps1 in the ANSI code page).
param(
  [Parameter(Mandatory = $true)][string]$TaskName,
  [string]$Vbs = "",
  [switch]$Revert
)
$ErrorActionPreference = "Stop"

# NO-SCHTASKS killswitch: no scheduler change at all (rollback with -Revert still allowed)
if (-not $Revert -and (Test-Path (Join-Path $env:USERPROFILE ".claude\NO-SCHTASKS"))) { exit 0 }

try { $t = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop } catch {
  Write-Host "  [run-hidden] task not found: $TaskName"
  exit 3
}

$wrapRx = '^//B //NoLogo "(?<vbs>[^"]*run-hidden\.vbs)" "(?<exe>[^"]+)"(?: (?<rest>.*))?$'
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
  if ($isWscript) { continue }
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
