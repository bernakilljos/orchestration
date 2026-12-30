# sync-status-service.ps1 — kit 의 status-push.ps1 이 설치본(%USERPROFILE%\.claude)과 다르면 교체하고 상주 서비스를 재시작한다.
# R363 (2026-11-23): 사용자 지시 «git pull 받는 다른 PC 에도 자동 적용» — 설치본은 setup 모듈 05-services 가 복사하므로
#   kit 를 pull 해도 상주 프로세스는 옛 코드로 계속 돌았다. SessionStart(auto-install-deps)에서 하루 1번 이 스크립트를 부른다.
# 규칙: 설치본이 없으면(서비스 미설치 PC) 아무것도 안 함 · 해시가 같으면 아무것도 안 함 · 교체 시 기존 인스턴스만 종료 후
#   설치 모듈과 같은 숨김 시작(status-push-silent.vbs) · 결과는 .claude\logs\status-service-sync.log 에 한 줄
param([string]$Kit = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)))
$ErrorActionPreference = 'Stop'
$log = Join-Path $Kit '.claude\logs\status-service-sync.log'
function Write-Log([string]$m) {
  try { Add-Content -Path $log -Value ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) -Encoding utf8 } catch {}
}
try {
  $src = Join-Path $Kit 'status-push.ps1'
  $dst = Join-Path $env:USERPROFILE '.claude\status-push.ps1'
  $vbs = Join-Path $env:USERPROFILE '.claude\status-push-silent.vbs'
  if (-not (Test-Path $src) -or -not (Test-Path $dst)) { exit 0 }   # 서비스 미설치 PC
  $hs = (Get-FileHash $src -Algorithm SHA256).Hash
  $hd = (Get-FileHash $dst -Algorithm SHA256).Hash
  $mark = $dst + '.restart'      # 교체한 뒤 다시 띄우는 것까지 끝나야 지운다 — 남아 있으면 해시가 같아도 이어서 띄운다
  if ($hs -eq $hd -and -not (Test-Path -LiteralPath $mark)) { exit 0 }
  # 두 세션이 동시에 시작하면 서비스가 둘 뜬다 → 한 번에 하나만 (주인이 끝나면 Windows 가 푼다)
  $mx = New-Object System.Threading.Mutex($false, 'Local\orch-status-service-sync')
  try { $mine = $mx.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $mine = $true }      # 앞 주인이 강제 종료됨 = 내가 잡은 것
  if (-not $mine) { Write-Log '건너뜀: 다른 동기화가 실행 중'; exit 0 }
  # 이 파일을 -File 로 실행하는 것만 (경로를 글자로만 담은 다른 powershell 은 건드리지 않는다)
  $rx = '(?i)\s-File\s+"?' + [regex]::Escape($dst) + '("|\s|$)'
  function Get-Svc { @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -match $rx }) }
  $procs = @(Get-Svc)
  # 관리자 권한으로 뜬 것은 일반 권한에서 명령줄이 비어 보인다 → «안 돎» 으로 읽고 파일만 바꾸면 옛 코드가 계속 돈다
  $blind = @(Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { -not $_.CommandLine }).Count
  # 표식이 남았고 파일이 이미 같으면 미루지 않는다 — 다른 관리자 창이 떠 있는 동안 서비스가 계속 꺼져 있게 된다
  if ($procs.Count -eq 0 -and $blind -gt 0 -and $hs -ne $hd) { Write-Log ("교체 미룸: 명령줄을 볼 수 없는 powershell " + $blind + "개"); exit 0 }
  if ($hs -eq $hd) {      # 표식만 남음: 교체 뒤에 뜬 것이 이미 돌고 있으면 다시 띄우지 않는다
    $at = (Get-Item -LiteralPath $mark).LastWriteTime
    if ($procs.Count -gt 0 -and @($procs | Where-Object { $_.CreationDate -le $at }).Count -eq 0) { Remove-Item -LiteralPath $mark; Write-Log '재시작 확인 (표식 정리)'; exit 0 }
  }
  # 다시 띄울 수 없으면 멈추지도 바꾸지도 않는다 (바꾸면 다음 실행은 해시가 같아 끝나고 서비스는 꺼진 채 남는다)
  $want = $procs.Count -gt 0 -or (Test-Path -LiteralPath $mark)
  if ($want -and -not (Test-Path -LiteralPath $vbs -PathType Leaf)) { Write-Log ("교체 안 함: 시작 파일 없음 " + $vbs); exit 0 }
  # 새 파일을 옆에 다 쓴 뒤 바꿔치기하고 나서 종료 → 복사 도중 끊겨도 옛 서비스가 계속 돈다
  if ($want) { Set-Content -LiteralPath $mark -Value 'restart' -Encoding ascii }
  Copy-Item -LiteralPath $src -Destination ($dst + '.new') -Force
  [IO.File]::Replace(($dst + '.new'), $dst, [NullString]::Value)      # 한 번에 바뀜 (Move-Item -Force 는 지우고 옮겨, 그 사이 끊기면 설치본이 없어진다)
  if ($want) { Set-Content -LiteralPath $mark -Value 'restart' -Encoding ascii }      # 표식 시각 = 새 파일이 놓인 뒤 (그 뒤에 뜬 것만 새 코드)
  $old = @(Get-Svc)      # 확인과 교체 사이에 뜬 것도 옛 코드일 수 있다
  if ($old.Count -gt 0 -and -not $want) {      # 처음 볼 때는 없다가 그 사이 뜬 것 (로그온 자동 시작) — 끄기만 하고 끝내지 않는다
    if (-not (Test-Path -LiteralPath $vbs -PathType Leaf)) { Write-Log ("교체함 · 그 사이 뜬 서비스는 그대로 둠: 시작 파일 없음 " + $vbs); exit 0 }
    $want = $true
    Set-Content -LiteralPath $mark -Value 'restart' -Encoding ascii
  }
  foreach ($p in $old) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue }
  Start-Sleep -Milliseconds 800
  $restarted = $false
  if ($want) {
    $oldIds = @($old | ForEach-Object { $_.ProcessId })
    Start-Process wscript.exe -ArgumentList ('//B //NoLogo "' + $vbs + '"') -WindowStyle Hidden
    for ($i = 0; $i -lt 20 -and -not $restarted; $i++) {      # 띄웠다는 사실이 아니라 실제로 도는지 본다 (최대 10초)
      Start-Sleep -Milliseconds 500
      $now = @(Get-Svc)
      $restarted = $now.Count -gt 0 -and @($now | Where-Object { $oldIds -contains $_.ProcessId }).Count -eq 0      # 끝나지 않은 옛 것은 재시작이 아니다
    }
    if ($restarted) {      # 뜨자마자 끝난 것은 성공이 아니다
      Start-Sleep -Milliseconds 3000
      $ids = @($now | ForEach-Object { $_.ProcessId })
      $restarted = @(Get-Svc | Where-Object { $ids -contains $_.ProcessId }).Count -gt 0
    }
  }
  if ($restarted) { Remove-Item -LiteralPath $mark }
  Write-Log ("교체 {0} -> {1} · 종료 {2}개 · 재시작 {3}" -f $hd.Substring(0, 12), $hs.Substring(0, 12), $old.Count, $restarted)
} catch {
  Write-Log ("실패: " + $_.Exception.Message)
}
exit 0
