# Q11 VLA 승인된 행동·전후 검증·복구 — 기존 Capability Baseline

**목표**: VLA 루프(perceive → plan → approval → dry-run → execute → post-verify → recover) 에 기존 인프라 매핑  
**상태**: 기존 capability 조사만 (신규 구현 없음)  
**근거**: `.claude/rules/approval-gate-rules.md` · `smoke-test-screen.sh` · `rollback.sh` · `merge-to-target.py` · 2026-12-14 현황

---

## VLA Loop Mapping

### 1️⃣ Perceive (상황 감지)

| VLA 단계 | 기존 Capability | 위치 | 상태 | 근거 |
|---------|----------------|------|------|------|
| **UI/화면 캡처** | Playwright MCP + `capture-window.ps1` · `capture-browser-errors.py` | `.claude/scripts/capture-*.py` · `.claude/hooks/block_screen_capture.py` | [확인] exists · 활성 중 | render-screens.py · smoke-test-screen.sh 호출 |
| **API 응답 수집** | `curl` · smoke-test-screen.sh `--api` 모드 | `.claude/scripts/smoke-test-screen.sh:36` | [확인] exists | HTTP status · body capture |
| **DB 상태** | smoke-test-screen.sh `--db` 모드 · NULL 컬럼 감지 | `.claude/scripts/smoke-test-screen.sh:54~80` | [확인] exists | SELECT·grep 조사 |
| **로그 모니터링** | `.claude/logs/` capture-browser-errors.py JSON 저장 | `.claude/scripts/capture-browser-errors.py` | [확인] exists | console.error 등 그룹화 |
| **상태 DB 쿼리** | `.claude/state/orca.db` SQLite (session·tasks·metrics·approval_requests) | `.claude/state/orca.db` | [확인] 활성 · SoT lib/state_db.py | request-ledger 등 사용 |

---

### 2️⃣ Plan Action (행동 계획)

| VLA 단계 | 기존 Capability | 위치 | 상태 | 근거 |
|---------|----------------|------|------|------|
| **위험 패턴 감지** | approval-gate.py `detect_risk()` — 5가지 범주 (data_loss·security·cost·system·irreversible) | `.claude/scripts/approval-gate.py:197~216` | [확인] 55개 패턴 등록 | CLAUDE.md § 7-23 · rules/approval-gate-rules.md |
| **같은 작업 판정** | approval-gate.py `operation_key()` — 범주+행위+대상 경로 지문 | `.claude/scripts/approval-gate.py:281~290` | [확인] R374/R375 반영 | 같은 작업 같은 승인 재사용 |
| **범위 불변성** | approval-gate.py `scope_key()` — 명령·폴더 지문 | `.claude/scripts/approval-gate.py:223~227` | [확인] SHA256 16자 | request 고유 번호 기준 |
| **dry-run 플래그** | add-timeouts-to-http.py · cleanup-on-demand.sh · audit-install-dryrun.py `--dry-run`/`--dryrun-skip` | `.claude/scripts/add-timeouts-to-http.py:def process_file` · cleanup-on-demand.sh:DRY_RUN | [확인] exists · 활성 | 기본=dry-run · --apply 로 실행 |

---

### 3️⃣ Approval (승인 게이트)

| VLA 단계 | 기존 Capability | 위치 | 상태 | 근거 |
|---------|----------------|------|------|------|
| **위험 감지 → 대기 등록** | approval-gate.py `request` · DB insert | `.claude/scripts/approval-gate.py:request <task_id> ...` | [확인] HITL flow exist | 사용자 프롬프트 `/approve <id>` 까지 대기 |
| **승인 소유권** | 사용자 프롬프트 `prompt/user_approval.py` 만 가능 (approval-gate.py 는 execute 불가) | `.claude/scripts/approval-gate.py:148 USER_APPROVER = 'user-prompt'` | [확인] 강제 · no self-approval | approval-gate-rules.md § 금지 · 자기 승인 차단 패턴 |
| **승인 만료** | 24시간 후 expired (기본값) | `.claude/scripts/approval-gate.py:146 REQUEST_TTL_SEC` | [확인] lib/config.py 정본 | 대기 1시간→warn · 24h expired |
| **승인 취소** | approval-gate.py `withdraw <id>` — 대기→만료 (승인 아님) | `.claude/scripts/approval-gate.py:withdraw` | [확인] R258 (11-16) 반영 | 자기 임시 폴더 정리 자동 취소 |
| **복합 조건 푸시** | is_plain_push() — 일반 push는 자동 · 강제·삭제·다른 원격은 대기 | `.claude/scripts/approval-gate.py:181~194 _PLAIN_PUSH_RE` | [확인] R250·R253 반영 | 2026-11-13 사용자 위임 |

---

### 4️⃣ Dry-Run (실행 전 검증)

| VLA 단계 | 기존 Capability | 위치 | 상태 | 근거 |
|---------|----------------|------|------|------|
| **설치 스크립트 dry-run** | audit-install-dryrun.py — destructive 명령을 echo로 wrap 후 실행 | `.claude/scripts/audit-install-dryrun.py:52~80 DESTRUCTIVE` | [확인] exists · stamp 캐시 (R288) | install.bat 3개 모두 검사 · max 60초 |
| **smoke test 자동 실행** | smoke-test-screen.sh — DB·API·UI 모드 자동 | `.claude/scripts/smoke-test-screen.sh:46~80` | [확인] exists · 활성 | NULL 컬럼·null-check·endpoint 추적 |
| **screen render (headless)** | render-screens.py + Playwright async context | 호출 체인: smoke-test → render-screens.py | [확인] exists · async cleanup | Playwright 1.58.0 · `async with async_playwright()` |
| **hook 범위 검증** | verify-hook-scope.py — 등록된 hook이 지정 폴더만 건드렸는지 | `.claude/scripts/verify-hook-scope.py` | [확인] exists | hook 범위 isolation 검증 |

---

### 5️⃣ Execute (실행)

| VLA 단계 | 기존 Capability | 위치 | 상태 | 근거 |
|---------|----------------|------|------|------|
| **블록: 보이는 창 차단** | block-visible-windows.sh (PreToolUse Bash) | `.claude/hooks/block-visible-windows.sh` | [확인] R297 (10-14) · 화면 창 금지 | `start /b` · `Hidden` · `-WindowStyle Hidden` 강제 |
| **블록: no-force 작업 차단** | approval-gate.py 패턴 — git push --force 등 irreversible | `.claude/scripts/approval-gate.py:RISK_PATTERNS['irreversible']` | [확인] 10개 패턴 | npm publish·docker push·terraform apply 등 |
| **표준 실행** | Bash · PowerShell 직접 · 백그라운드 허용 | 사용자 지시 & run_in_background=true | [확인] normal path | 대부분 위험 없음 |

---

### 6️⃣ Post-Verify (사후 검증)

| VLA 단계 | 기존 Capability | 위치 | 상태 | 근거 |
|---------|----------------|------|------|------|
| **화면 캡처 비교** | pre-snapshot + capture-window.ps1 + post-snapshot diff | `.claude/scripts/capture-window.ps1` · verify-after-edit-logger.py | [확인] exists · manual invoke | CLAUDE.md § 7-B6 "변경 전후 diff + 육안" |
| **mojibake 검증** | verify-no-mojibake.py — 6가지 패턴 (U+FFFD·꿇룷·?곸 등) | `.claude/scripts/verify-no-mojibake.py` | [확인] exists | hook-09-ocr-verify.py 연계 · output 파일 검증 |
| **문서 구조 검증** | verify-docx-structure.py · verify-ppt-overflow.py · verify-image-fit.py | `.claude/scripts/verify-*.py` (10+ 도구) | [확인] exists · hook-09 연계 | docx/pptx/pdf 페이지 fit · 테이블 overflow |
| **커맨드 체인 검증** | verify-improved.py — 같은 패턴 recurrence 감시 | `.claude/scripts/verify-improvement.py` | [추정] exists · db 기반 | improvement.db 조회 · 같은 종류 반복 감지 |
| **frontend 검증** | verify-frontend.py · smoke-test-screen.sh `--ui` | `.claude/scripts/verify-frontend.py` | [확인] exists | console.error 없음 · 렌더 완료 |
| **대역폭 체크** | health check (rollback.sh line 72 `curl -s -o /dev/null -w "%{http_code}"`) | `.claude/scripts/rollback.sh:72~75` | [확인] exists | HTTP 200/302 OK · 503 FAIL |

---

### 7️⃣ Recover / Rollback (복구)

| VLA 단계 | 기존 Capability | 위치 | 상태 | 근거 |
|---------|----------------|------|------|------|
| **자동 백업** | merge-to-target.py `.claude/backups/kit-merge-<ts>/` · rollback.sh line 44 | `.claude/scripts/merge-to-target.py:25` · rollback.sh | [확인] exists · 교체 전만 | timestamp 디렉토리 |
| **현재 버전 긴급 백업** | rollback.sh `dist_pre_rollback_$(date)` · jar `rollback_from_$(date).jar` | `.claude/scripts/rollback.sh:44~47·62` | [확인] 실행 순서 보장 | rollback 전 대상 보존 |
| **병합 판정 (3-way)** | merge-to-target.py `three_way()` — 대상 수정본에 kit 새 수정 얹기 | `.claude/scripts/merge-to-target.py:91~195` | [확인] R374/R375 반영 · git merge-file | 충돌 0이면 병합·아니면 보존 |
| **파일 판정** | identical·stale-kit·target-custom·kit-only·target-only | `.claude/scripts/merge-to-target.py:9~12` | [확인] 5가지 판정 | content 기준 · 추측 X |
| **Health Check** | curl HTTP status · pm2 status · nginx -t | rollback.sh `line 72`·`line 56` | [확인] exists | 200/302 OK · 실패면 manual review |

---

## 안전 경계 (이미 강제)

### Approval-Gate 5가지 위험 범주 (CLAUDE.md § 7-23)

```python
# .claude/scripts/approval-gate.py:RISK_PATTERNS
1. data_loss      — DROP TABLE, DELETE FROM, rm -rf, git reset --hard, svn revert -R
2. security       — sudo, curl|bash, 비밀 파일 전송, 자기 승인, 프롬프트 훅 직접 호출
3. cost           — Batch API 1000+, 일일 예산 변경, 유료 모델 직접 호출
4. system         — setx 영구 환경변수, registry 변경, 보호 설정 파일 덮어쓰기
5. irreversible   — npm publish, docker push, gh release, git push --force, terraform apply
```

### No-Visible-Windows Rule (CLAUDE.md § 7-27)

- PreToolUse hook `block-visible-windows.sh` 가 창 띄우는 명령 차단
- `start /b` · `Hidden` · `-WindowStyle Hidden` 강제
- 테스트 창은 `run_in_background` 로 종료 까지 추적
- 사용자 명시 `ALLOW_VISIBLE_WINDOW=1` 로만 우회

### No-Force Ops (approval-gate 강제)

- git push --force · git reset --hard · rm -rf / · DROP TABLE — 모두 대기 등록
- 사용자 `/approve <id>` 없이 실행 불가
- is_plain_push() 로 일반 push는 자동 · 강제·삭제·다른 원격은 차단

---

## 현재 미확인·제약사항

| 항목 | 현황 | 근거 |
|------|------|------|
| **VLA perceive 완성도** | [미확인] — 화면·API·DB 감지는 있되, 복합 센서(실시간 모니터링·이상 탐지) 부재 | smoke-test 는 단순 PASS/FAIL |
| **plan action 자동화** | [추정] 위험 감지만 있고, 자동 행동 계획(어떤 복구?) 로직 부재 | 대기만 하고 사용자가 `/approve` 명시 필요 |
| **dry-run 완성도** | [확인] install.bat 등은 존재 · [미확인] 애플리케이션 로직 dry-run (rollback 모의?) 없음 | 애플리케이션 단위 dry-run framework 미확인 |
| **post-verify 자동화** | [확인] smoke-test·verify-*.py 많음 · [미확인] fail case 자동 복구 로직 | 검증 fail은 보고만 · 자동 rollback 없음 |
| **recover autonomy** | [확인] rollback.sh health check 있음 · [미확인] 실패 판정 후 자동 복구 선택 | health check fail은 "manual review" 로 끝남 |
| **컨텍스트 추론** | [미확인] — VLA가 perceive 결과로부터 root cause 추론 (why fail?) 기능 | 현재는 fail fact 만 · why는 사용자 판단 |

---

## 다음 슬라이스 (Q11 구현 대상)

1. **VLA perceive 센서 확대** — 실시간 메트릭·로그 스트림·이상 탐지 추가
2. **자동 행동 계획** — fail case 분류 → 복구 액션 맵핑 (3-way merge·rollback·retry·escalate)
3. **dry-run framework** — 앱 로직 모의 실행 (신규 · task-instruction 패턴 재사용)
4. **실패 자동 복구** — health check fail → 조건부 rollback 자동 실행
5. **컨텍스트 추론** — log·error·metric 조합으로 root cause 추정 (Claude 판단)

---

**작성 일시**: 2026-12-14  
**상태**: baseline · 신규 코드 없음  
**다음**: Q11 구현 roadmap (사용자 승인 후)
