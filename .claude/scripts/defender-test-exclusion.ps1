<#
defender-test-exclusion.ps1 - Windows Defender real-time scan exclusion for regression tests (R824 · 2026-12-14 user order)

  Need    (no admin) decide + record the paths for this PC, then
          exit 0 = needed · 10 = skip (Defender is not the active real-time scanner: cmdlets missing /
          AMRunningMode not Normal = another antivirus is primary / real-time off) · 11 = skip (same paths already applied)
  Add     (admin + approval) apply only recorded paths that are (a) the exact regression folders of the SoT rule,
          (b) listed in the user's approval record, (c) not already excluded. Never removes anything.
  Remove  (admin + approval) remove only paths this script owns NOW (log replay ADDNEW/REMOVE/ABSENT) and that the
          approval record lists - user exclusions and unlisted owned paths stay (HOLD)
  Status  (admin to read list) show current exclusions + real-time / tamper state + ownership
  Narrow  (no admin · test aid) print "<True|False> <path>" for each path in -TestPath "a|b|c" through the guard
  DEFENDER_EXCL_STATE_DIR (test aid) puts the log and recorded paths elsewhere so tests never touch this PC's records
  DEFENDER_EXCL_APPROVAL  (test aid) approval record path (default %USERPROFILE%\.claude\DEFENDER-TEST-EXCLUSION-APPROVED)

Approval (R375 review e9b87861 · existing contract, no new system):
  - Claude-run Add/Remove are caught by approval-gate.py (system category) -> /approve by the user.
  - This script itself refuses Add/Remove without the user's approval record; Add applies only paths listed in it
    (one per line). A recorded path that is not in the approval record -> refused as a whole (path changed = re-approve).
  - UAC consent is not approval.
Ownership (R375 review e9b87861): Add reads the current list first and adds only what is missing; ADDNEW = paths this
  script really added. Remove takes back only ADDNEW paths. Older "ADD" log lines recorded requests, not ownership
  -> reported as UNKNOWN ownership and never removed automatically. Existing user exclusions (e.g. whole TEMP) are
  reported, never changed.
Guard: a path is accepted only if it is exactly one of the SoT regression folders (gate-isolated.py --scan-paths:
  <gate worktree base>* and <TEMP>\pytest-of-*), written in canonical form, ending in "<5+ chars>*", and not under a
  drive root / user profile / Windows / Program Files folder. Repo root / whole TEMP / other prefixes are refused.
  No python -> no SoT -> nothing is accepted (the gate cannot run without python, so nothing to exclude).
Log: <repo>\.claude\logs\defender-exclusion.log · recorded paths: <repo>\.claude\state\defender-scan-paths.json (per PC, not in git)
#>
param(
  [ValidateSet('Add', 'Remove', 'Status', 'Need', 'Narrow')]
  [string]$Action = 'Status',
  [string]$TestPath = ''   # Narrow: paths joined by '|' (powershell -File cannot pass arrays)
)
$ErrorActionPreference = 'Stop'
$Kit = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Log = Join-Path $Kit '.claude\logs\defender-exclusion.log'
$Rec = Join-Path $Kit '.claude\state\defender-scan-paths.json'
if ($env:DEFENDER_EXCL_STATE_DIR) {
  $Log = Join-Path $env:DEFENDER_EXCL_STATE_DIR 'defender-exclusion.log'
  $Rec = Join-Path $env:DEFENDER_EXCL_STATE_DIR 'defender-scan-paths.json'
}
$Approval = if ($env:DEFENDER_EXCL_APPROVAL) { $env:DEFENDER_EXCL_APPROVAL } else { Join-Path $env:USERPROFILE '.claude\DEFENDER-TEST-EXCLUSION-APPROVED' }

function Write-Log([string]$m) {
  $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m
  New-Item -ItemType Directory -Force -Path (Split-Path $Log -Parent) | Out-Null
  Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
  Write-Output $line
}

$script:Sot = $null
function Get-SotPaths {
  if ($null -ne $script:Sot) { return $script:Sot }
  $script:Sot = @()
  $py = Get-Command python -ErrorAction SilentlyContinue
  if ($py) {
    try {
      $out = & $py.Source -X utf8 (Join-Path $PSScriptRoot 'gate-isolated.py') --scan-paths $Kit 2>$null
      if ($LASTEXITCODE -eq 0 -and $out) { $script:Sot = @((($out | Out-String) | ConvertFrom-Json)) }
    } catch { }
  }
  return $script:Sot
}

function Get-Canonical([string]$p) {
  # canonical form of "<folder>\<leaf>*" : full path of the part before '*' (resolves . and .. and / ) + '*'
  try { return ([IO.Path]::GetFullPath($p.Substring(0, $p.Length - 1)) + '*') } catch { return $null }
}

function Test-Narrow([string]$p) {
  if (-not $p -or -not [IO.Path]::IsPathRooted($p)) { return $false }
  if ($p.TrimEnd('\') -ieq $Kit.TrimEnd('\')) { return $false }              # repo root = outside approved scope
  if (-not $p.EndsWith('*') -or $p.Substring(0, $p.Length - 1).Contains('*')) { return $false }
  $canon = Get-Canonical $p
  if (-not $canon -or -not ($canon -ieq $p)) { return $false }   # no .. / mixed separators
  $leaf = Split-Path $p -Leaf
  $parent = (Split-Path $p -Parent).TrimEnd('\')
  if ($leaf.Length -lt 6) { return $false }                                  # "<5+ chars>*"
  $broad = @([IO.Path]::GetPathRoot($p), $env:USERPROFILE, $env:SystemRoot, $env:ProgramFiles, ${env:ProgramFiles(x86)}) |
    Where-Object { $_ } | ForEach-Object { $_.TrimEnd('\') }
  if ($broad -contains $parent) { return $false }
  # R375 e9b87861: any "<5 chars>*" prefix is not enough - must be exactly one of the regression folders of the SoT rule
  foreach ($s in (Get-SotPaths)) { if ((Get-Canonical "$s") -ieq $canon) { return $true } }
  return $false
}

function Get-Approved {
  if (-not (Test-Path -LiteralPath $Approval)) { return $null }
  return @(Get-Content -LiteralPath $Approval -Encoding UTF8 | ForEach-Object { $_.Trim() } |
    Where-Object { $_ -and -not $_.StartsWith('#') } | ForEach-Object { Get-Canonical $_ } | Where-Object { $_ })
}

function Get-AddedEver {
  # only paths this script really added (ADDNEW) - older "ADD" lines recorded requests (ownership unknown)
  if (-not (Test-Path -LiteralPath $Log)) { return @() }
  $all = foreach ($ln in (Get-Content -LiteralPath $Log -Encoding UTF8)) {
    if ($ln -match ' ADDNEW (.*?)( \| .*)?$') { $Matches[1] -split ' ; ' }
  }
  return @($all | Where-Object { $_ } | Sort-Object -Unique)
}

function Get-Owned {
  # R375 8397fe4c: ownership NOW, by replaying this script's own log in order - ADDNEW = owned · REMOVE = given back ·
  # ABSENT = an owned path was found missing (removed by someone else); if it shows up again it was re-added by
  # someone else -> not owned (unknown = keep). Older ADD lines never give ownership.
  $own = @{}
  if (-not (Test-Path -LiteralPath $Log)) { return @() }
  foreach ($ln in (Get-Content -LiteralPath $Log -Encoding UTF8)) {
    if ($ln -match ' (ADDNEW|REMOVE|ABSENT) (.*?)( \| .*)?$') {
      foreach ($q in ($Matches[2] -split ' ; ')) { if ($q) { if ($Matches[1] -eq 'ADDNEW') { $own[$q.ToLowerInvariant()] = $q } else { $own.Remove($q.ToLowerInvariant()) } } }
    }
  }
  return @($own.Values | Sort-Object -Unique)
}

function Get-UnknownOwned {
  if (-not (Test-Path -LiteralPath $Log)) { return @() }
  $all = foreach ($ln in (Get-Content -LiteralPath $Log -Encoding UTF8)) {
    if ($ln -match ' ADD (.+?)( \| drop broad .*)?$') { $Matches[1] -split ' ; ' }
  }
  $mine = @(Get-AddedEver)
  return @($all | Where-Object { $_ -and ($mine -notcontains $_) } | Sort-Object -Unique)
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

if ($Action -in @('Add', 'Remove')) {
  $appr = Get-Approved
  if ($null -eq $appr) { Write-Log ("REFUSE {0}: no user approval record ({1})" -f $Action, $Approval); exit 20 }
}

switch ($Action) {
  'Add' {
    $want = if (Test-Path -LiteralPath $Rec) { @((Get-Content -LiteralPath $Rec -Raw -Encoding UTF8) | ConvertFrom-Json) } else { @(Get-SotPaths) }
    $bad = @($want | Where-Object { -not (Test-Narrow $_) })
    $unapproved = @($want | Where-Object { $appr -inotcontains (Get-Canonical "$_") })
    if ($bad.Count) { Write-Log ("REFUSE not narrow: " + ($bad -join ' ; ')); exit 21 }
    if ($unapproved.Count) { Write-Log ("REFUSE not in approval record (path changed = re-approve): " + ($unapproved -join ' ; ')); exit 22 }
    $before = @((Get-MpPreference).ExclusionPath | Where-Object { $_ })
    $new = @($want | Where-Object { $before -inotcontains $_ })
    $present = @($want | Where-Object { $before -icontains $_ })
    if ($new.Count) { Add-MpPreference -ExclusionPath $new }
    Write-Log ("ADDNEW " + ($new -join ' ; ') + " | already present (not owned) " + ($present -join ' ; '))
  }
  'Remove' {
    $cur = @((Get-MpPreference).ExclusionPath | Where-Object { $_ })
    # R375 8397fe4c: each path must be owned NOW and listed in the approval record (per-target approval) - else hold
    $owned = @(Get-Owned | Where-Object { $cur -icontains $_ })
    $mine = @($owned | Where-Object { $appr -icontains (Get-Canonical "$_") })
    $hold = @($owned | Where-Object { $mine -inotcontains $_ })
    if ($hold.Count) { Write-Log ("HOLD not in approval record (kept): " + ($hold -join ' ; ')) }
    if ($mine.Count) { Remove-MpPreference -ExclusionPath $mine }
    Write-Log ("REMOVE " + ($mine -join ' ; ') + " | kept (not owned / unknown / not approved) " + ((@($cur | Where-Object { $mine -inotcontains $_ })).Count) + " entries")
  }
}
$s = Get-MpComputerStatus
$cur = @((Get-MpPreference).ExclusionPath | Where-Object { $_ })
$mine = @(Get-Owned)
$gone = @($mine | Where-Object { $cur -inotcontains $_ })
if ($gone.Count) { Write-Log ("ABSENT " + ($gone -join ' ; ') + " | owned path missing - ownership dropped") }
$mine = @($mine | Where-Object { $cur -icontains $_ })
$unk = @(Get-UnknownOwned | Where-Object { $cur -icontains $_ })
$broadNow = @($cur | Where-Object { -not (Test-Narrow $_) -and ($mine -notcontains $_) })
Write-Log ("STATUS realtime={0} tamper={1} excluded={2} | unknown-ownership={3} | other-not-narrow={4}" -f
  $s.RealTimeProtectionEnabled, $s.IsTamperProtected, (($cur | Where-Object { $mine -contains $_ }) -join ' ; '),
  ($unk -join ' ; '), $broadNow.Count)
