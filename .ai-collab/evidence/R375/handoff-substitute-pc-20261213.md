# 대체 PC 인계 기록 (2026-12-13 ~ ) — 다른 PC 에서 바로 이어받기용

기존 개발 PC 장애로 대체 PC 에서 R375 를 이어받음. ChatGPT↔Claude `.ai-collab` 프로토콜·작업 번호·원장·승인 이력 그대로 (신규 R376+ 시작 안 함).

## 이 PC 환경 (공통 저장소에 PC 전용 설정 반영 안 함)
| 항목 | 대체 PC | 비고 |
|---|---|---|
| Python | 3.11.9 (`where python` 동적 탐색) | 기존 PC 는 3.14.4 시험 이력 있음 (guide.txt 2863행) — 둘 다 통과한 시험 있음 |
| Node.js | v24.14.0 | |
| Git | 2.53.0.windows.1 | |
| Claude Code | 2.1.346 | 권한 모드 bypassPermissions (프로젝트·글로벌 설정 원래 값 · 변경 없음) |
| codex CLI | 0.172.0 | 워커 기본 OFF 정책 유지 (orca-stopped) |
| RAM | 31.9GB | 메모리 80% 규칙 그대로 |
| 경로 | 저장소 `C:\work\orchestration_v1` | 코드에 PC 절대경로 추가 없음 |
- `.claude/settings.local.json` (gitignore) 만 PC 전용 · 공통 파일 미변경

## 이 PC 에서 처리한 것 (코드 05fee056 · 수신 확인 6251ac4a · 보고서 R375 «12-13 대체 PC» 절)
1. CONNECTIVITY-PROBE-20261212 수신 확인 — `6251ac4a`
2. 12-11 기존 PC 미커밋 수정 묶음 (훅 입력 UTF-8 · 훅 timeout 보존 · 게이트 요약 · own-cleanup 등) 커밋
3. R375-P0-PROMPT-STALL — prompt-dispatch.py 전체 기한·필수 훅·ctx 격리·출력 뒤 상한 (`p0-prompt-stall-20261213.md`)
4. R375@5b3bc151 격리 반복 측정 (`5b3b_soak_result.md`)

## 보류 (삭제·완료 처리 아님)
- 사용자 지시 12-13: 네트워크 단절 모의·인터넷 차단·방화벽·어댑터 비활성·원격접속 차단·재부팅 시험 일시 보류
  - R375@02e1b556326e7d94 (장애/퍼징 중 네트워크 단절 모의 부분) — 네트워크 무관 부분은 진행 가능
  - R371@fd67a4f1f0ef34d2 B2 재부팅 지속성
- 사용자 승인 필요: 유료 CLI 실측 (R375@f9a2bb9b CLI 적용값 대조 등) — 승인 없이 실행 안 함
- 커밋 보류: `.claude/hooks/tool/pre_commit_secrets.py` 12-11 수정(커밋·push 아닌 명령에 프로세스 안 띄움) + 시험 `test_pre_commit_secrets_no_idle_spawn_20261211.py`
  — 파일 이름에 secret 이 있어 비밀값 검사기 이름 규칙이 막음 · 예외 목록(secret-scan.sh 119행) 추가는 자동 권한 판정이 거부 → 사용자 결정 대기 (작업본에만 있음 · 이 PC)
- 미추적 시험 `test_ai_collab_unanswered_redelivery_20261129.py` — `ai-collab-report.py receive` 미구현 기능 시험 (3 실패) · 커밋 안 함 · 게이트가 미추적 시험도 수집해 `.claude/state/parked-tests/` 로 옮겨 보존 (이 PC)
- 기존 PC 대상 프로젝트(C.ICM_Agent_Go 등) 실측 — 이 PC 에 없음

## 다른 PC 에서 이어받는 순서
1. `git pull` (로컬 미커밋 있으면 stash→pull→pop) · `python -X utf8 .claude/scripts/ai-collab-report.py queue` 로 남은 항목 확인
2. 대기 루프: `python -X utf8 .claude/scripts/ai-collab-report.py wait --interval 300` (백그라운드)
3. 위 «보류» 목록 확인 — 네트워크 시험 보류 해제는 사용자 지시가 있을 때만
