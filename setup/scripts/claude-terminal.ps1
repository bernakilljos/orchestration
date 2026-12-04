<#
claude-terminal.ps1 — VS Code 없이 Windows Terminal / PowerShell 에서 Claude Code 를 연다 (R375 91차 P1 PowerShell 독립 실행).

사용:  powershell -NoProfile -ExecutionPolicy Bypass -File setup\scripts\claude-terminal.ps1 [-Project <폴더>] [-DryRun]
  -Project  기본 = 이 파일 기준 두 단계 위(kit 루트) · 대상 프로젝트 폴더를 줄 수 있음
  -DryRun   찾은 도구와 실행할 명령만 JSON 으로 출력 (창을 띄우지 않음 · 시험용)

모두 실행할 때마다 찾는다 (경로·사용자명·버전 하드코딩 없음):
  claude      : Get-Command claude
  Git Bash    : CLAUDE_CODE_GIT_BASH_PATH 가 있으면 그대로 · 없으면 git.exe 위치에서 ..\bin\bash.exe 역산 (Claude Code 가 Windows 에서 쓰는 셸)
  셸          : pwsh(PowerShell 7) 있으면 그것 · 없으면 Windows PowerShell
  터미널      : wt.exe(Windows Terminal) 있으면 새 탭 · 없으면 셸 새 창
한글 출력: 새 셸에서 콘솔 입출력 인코딩을 UTF-8 로 맞춘 뒤 claude 실행.
VS Code 는 편집용으로 그대로 둔다 (설정·확장 변경 없음 · 실행 중인 VS Code·세션을 건드리지 않음).
#>
param(
  [string]$Project = "",
  [switch]$DryRun
)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8   # 캡처되는 출력(-DryRun JSON·안내)의 한글 보존 (PS 5.1 기본 = cp949)

if (-not $Project) { $Project = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path }
$Project = (Resolve-Path $Project).Path

function Find-Cmd([string]$name) {
  $c = Get-Command $name -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($c) { return $c.Source } else { return $null }
}

$claude = Find-Cmd "claude"
$bash = $env:CLAUDE_CODE_GIT_BASH_PATH
if (-not $bash -or -not (Test-Path $bash)) {
  $bash = $null
  $git = Find-Cmd "git"
  if ($git) {
    foreach ($rel in @("..\bin\bash.exe", "..\..\bin\bash.exe")) {
      $p = Join-Path (Split-Path $git -Parent) $rel
      if (Test-Path $p) { $bash = (Resolve-Path $p).Path; break }
    }
  }
}
$shell = Find-Cmd "pwsh"
if (-not $shell) { $shell = Find-Cmd "powershell" }
$wt = Find-Cmd "wt"

# 새 셸에서 실행할 명령 (작은따옴표 경로 이스케이프 · 한글 인코딩 · Git Bash 경로 전달)
$q = { param($s) "'" + ($s -replace "'", "''") + "'" }
$inner = "[Console]::InputEncoding=[Console]::OutputEncoding=[Text.Encoding]::UTF8; Set-Location -LiteralPath $(& $q $Project);"
if ($bash) { $inner += " `$env:CLAUDE_CODE_GIT_BASH_PATH=$(& $q $bash);" }
$inner += " claude"

$reason = $null
if (-not $claude) { $reason = "claude 명령을 찾지 못함 (PATH)" }
elseif (-not $shell) { $reason = "PowerShell 실행 파일을 찾지 못함" }

$plan = [ordered]@{
  project  = $Project
  claude   = $claude
  gitBash  = $bash
  shell    = $shell
  terminal = $(if ($wt) { "wt" } else { "새 셸 창" })
  command  = $inner
  launch   = (-not $reason)
  reason   = $reason
}

if ($DryRun) {
  $plan | ConvertTo-Json -Compress
  if ($reason) { exit 1 } else { exit 0 }
}
if ($reason) {
  Write-Host "[claude-terminal] 실행 불가: $reason"
  exit 1
}
if ($wt) {
  & $wt -w 0 new-tab -d $Project $shell -NoExit -Command $inner
} else {
  Start-Process -FilePath $shell -WorkingDirectory $Project -ArgumentList @("-NoExit", "-Command", $inner)
}
Write-Host "[claude-terminal] $($plan.terminal) 에서 Claude 실행: $Project"
exit 0
