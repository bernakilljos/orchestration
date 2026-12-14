<#
defender-test-exclusion.ps1 - Windows Defender real-time scan exclusion for regression tests (R824 · 2026-12-14 user order)

  Need    (no admin) decide + record the paths for this PC, then
          exit 0 = needed · 10 = skip (Defender is not the active real-time scanner: cmdlets missing /
          AMRunningMode not Normal = another antivirus is primary / real-time off) · 11 = skip (same paths already applied)
  Add     (admin) apply the paths recorded by Need (each one re-checked as narrow) and drop the older broad TEMP entry
  Remove  (admin) remove every path this script ever added on this PC (read back from its log) - turns scanning back on
  Status  (admin to read list) show current exclusions + real-time / tamper state
  Narrow  (no admin · test aid) print "<True|False> <path>" for each path in -TestPath "a|b|c" through the narrow-only guard
  DEFENDER_EXCL_STATE_DIR (test aid) puts the log and recorded paths elsewhere so tests never touch this PC's records

Paths (single source = gate-isolated.py scan_paths, the same rule the gate uses to place its folders):
  <gate worktree base>* (follows ORCH_GATE_WORKTREE; covers snapshot -<tree> and .tmp folders) · <user TEMP>\pytest-of-*
  Need runs as the signed-in user so TEMP / ORCH_GATE_WORKTREE are that user's (an elevated admin account may have a different TEMP).
  No python -> same rule computed here (TEMP\orch-gate-* · TEMP\pytest-of-*).
  R375 review bd1da889: approved scope = regression temp folders only. Repo root / whole TEMP are refused (never added).
Narrow-only guard: a path is applied only if it ends in "<name of 5+ chars>*" under a folder that is not
  a drive root / user profile / Windows / Program Files folder. Anything else is refused and logged.
Why exclusion, not "turn off": Tamper Protection blocks Set-MpPreference -DisableRealtimeMonitoring; exclusions keep the rest protected.
Log: <repo>\.claude\logs\defender-exclusion.log · recorded paths: <repo>\.claude\state\defender-scan-paths.json (both per PC, not in git)
#>
param(
  [ValidateSet('Add', 'Remove', 'Status', 'Need', 'Narrow')]
  [string]$Action = 'Status',
  [string]$TestPath = ''   # Narrow: paths joined by '|' (powershell -File cannot pass arrays)
)
$ErrorActionPreference = 'Stop'
$Kit = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Tmp = [IO.Path]::GetTempPath().TrimEnd('\')
$Legacy = @($Tmp)   # broad entry added by the first version (12-14 14:35) - removed by Add and Remove
$Log = Join-Path $Kit '.claude\logs\defender-exclusion.log'
$Rec = Join-Path $Kit '.claude\state\defender-scan-paths.json'
if ($env:DEFENDER_EXCL_STATE_DIR) {
  $Log = Join-Path $env:DEFENDER_EXCL_STATE_DIR 'defender-exclusion.log'
  $Rec = Join-Path $env:DEFENDER_EXCL_STATE_DIR 'defender-scan-paths.json'
}

function Write-Log([string]$m) {
  $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m
  Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
  Write-Output $line
}

function Get-SotPaths {
  $py = Get-Command python -ErrorAction SilentlyContinue
  if ($py) {
    try {
      $out = & $py.Source -X utf8 (Join-Path $PSScriptRoot 'gate-isolated.py') --scan-paths $Kit 2>$null
      if ($LASTEXITCODE -eq 0 -and $out) { return @((($out | Out-String) | ConvertFrom-Json)) }
    } catch { }
  }
  return @((Join-Path $Tmp 'orch-gate-*'), (Join-Path $Tmp 'pytest-of-*'))
}

function Test-Narrow([string]$p) {
  if (-not $p -or -not [IO.Path]::IsPathRooted($p)) { return $false }
  # R375 리뷰 bd1da889: 저장소 루트 전체는 승인 범위 밖 (회귀 시험 전용 임시 폴더만) -> 거부
  if ($p.TrimEnd('\') -ieq $Kit.TrimEnd('\')) { return $false }
  if (-not $p.EndsWith('*') -or $p.Substring(0, $p.Length - 1).Contains('*')) { return $false }
  $leaf = Split-Path $p -Leaf
  $parent = (Split-Path $p -Parent).TrimEnd('\')
  if ($leaf.Length -lt 6) { return $false }                                  # "<5+ chars>*"
  $broad = @([IO.Path]::GetPathRoot($p), $env:USERPROFILE, $env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}) |
    Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') }
  return -not ($broad -contains $parent)
}

function Get-AddedEver {
  if (-not (Test-Path -LiteralPath $Log)) { return @() }
  $all = foreach ($ln in (Get-Content -LiteralPath $Log -Encoding UTF8)) {
    if ($ln -match ' ADD (.+?)( \| drop broad .*)?$') { $Matches[1] -split ' ; ' }
  }
  return @($all | Where-Object { $_ } | Sort-Object -Unique)
}

if ($Action -eq 'Narrow') {
  foreach ($p in ($TestPath -split '\|')) { Write-Output ('{0} {1}' -f (Test-Narrow $p), $p) }
  exit 0
}

if ($Action -eq 'Need') {
  if (-not (Get-Command Get-MpComputerStatus -ErrorAction SilentlyContinue)) { Write-Output 'skip: Defender cmdlets missing'; exit 10 }
  try { $st = Get-MpComputerStatus } catch { Write-Output ('skip: Defender status unreadable ' + $_.Exception.Message); exit 10 }
  if ("$($st.AMRunningMode)" -ne 'Normal' -or -not $st.RealTimeProtectionEnabled) {
    Write-Output ("skip: Defender not active scanner (mode={0} realtime={1})" -f $st.AMRunningMode, $st.RealTimeProtectionEnabled); exit 10
  }
  $paths = @(Get-SotPaths | Where-Object { Test-Narrow $_ })
  New-Item -ItemType Directory -Force -Path (Split-Path $Rec -Parent) | Out-Null
  Set-Content -LiteralPath $Rec -Value (ConvertTo-Json -InputObject $paths) -Encoding UTF8
  $last = if (Test-Path -LiteralPath $Log) { Get-Content -LiteralPath $Log -Encoding UTF8 | Where-Object { $_ -match ' (STATUS|REMOVE) ' } | Select-Object -Last 1 } else { $null }
  if ($last -and $last -match ' STATUS ' -and -not ($paths | Where-Object { $last -notlike "*$_*" })) { Write-Output 'skip: already applied'; exit 11 }
  Write-Output ('need: ' + ($paths -join ' ; ')); exit 0
}

switch ($Action) {
  'Add' {
    $want = if (Test-Path -LiteralPath $Rec) { @((Get-Content -LiteralPath $Rec -Raw -Encoding UTF8) | ConvertFrom-Json) } else { @(Get-SotPaths) }
    $ok = @($want | Where-Object { Test-Narrow $_ })
    $bad = @($want | Where-Object { -not (Test-Narrow $_) })
    if ($bad.Count) { Write-Log ("REFUSE not narrow: " + ($bad -join ' ; ')) }
    Remove-MpPreference -ExclusionPath $Legacy -ErrorAction SilentlyContinue
    if ($ok.Count) { Add-MpPreference -ExclusionPath $ok }
    Write-Log ("ADD " + ($ok -join ' ; ') + " | drop broad " + ($Legacy -join ' ; '))
  }
  'Remove' {
    $all = @(Get-AddedEver) + $Legacy
    Remove-MpPreference -ExclusionPath $all -ErrorAction SilentlyContinue
    Write-Log ("REMOVE " + ($all -join ' ; '))
  }
}
$s = Get-MpComputerStatus
$cur = (Get-MpPreference).ExclusionPath
$mine = @(Get-AddedEver) + $Legacy
Write-Log ("STATUS realtime={0} tamper={1} excluded={2}" -f $s.RealTimeProtectionEnabled, $s.IsTamperProtected, (($cur | Where-Object { $mine -contains $_ }) -join ' ; '))
