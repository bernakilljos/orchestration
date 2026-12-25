# R375@3490ba71 (검토 N4) ORCH 명칭 단일화 — 진행 단계별 보고 (2026-12-24)

- 지시 원문: «진행 단계별 보고: 자산 원문/목표 mapping, 총 발견/변경/미변경/이행용 alias/최종 제거/외부 차단/감사·백업 제외 건수와 실제 근거, 직접/간접 호출 검증, 최신 remote SHA»
- 생성기(재사용 · 읽기 전용): `orch_naming_inventory_20261218.py C:/pjt/orchestration_v1 a8d0f166 <out>` — 12-18 문서와 같은 규칙·같은 base(`a8d0f166`)로 지금 작업 트리를 다시 셈
- 최신 remote SHA: `1cb715b2` (= 로컬 HEAD · 작업 트리 = 그 위 미커밋 B3 스테이징 52파일 + 작업본 변경)
- 자산 원문/목표 mapping: 12-18 문서 § 2 경로 이름 13개 표 그대로 (이번 재집계에서 rename 0 · 목표 이름 변경 없음)

## 1. 위치별 (토큰 · base → 12-18 → 지금) [확인]

| 위치 | base 자사 명칭 | 12-18 | 지금 | base 대비 변경 | 수정 금지 파일 안 |
|---|---|---|---|---|---|
| 스크립트 | 592 | 481 | 439 | 153 | 65 |
| 시험 | 443 | 371 | 355 | 88 | 0 |
| 훅 | 46 | 45 | 46 | 0 | 0 |
| 플러그인 원본 | 128 | 128 | 129 | 0 | 0 |
| sync 결과물 | 108 | 108 | 108 | 0 | 0 |
| manifest·settings | 22 | 22 | 22 | 0 | 0 |
| 설치·배포 | 78 | 76 | 71 | 7 | 0 |
| 문서·안내 | 305 | 306 | 331 | 0 | 121 (guide.txt) |
| 기타 설정 | 7 | 7 | 64 | 0 | 0 |
| alias 정의 (`lib/orch_names.py`) | 0 | 31 | 31 | — | — |
| 감사 이력 `.ai-collab/` (제외) | 1,559 | 1,559 | 3,381 | 0 | — |
| 과거 기록 (제외) | 191 | 191 | 192 | 0 | — |

- 이행용 alias 31 (변동 없음) · 외부 차단(승인 단계 (e) 물리 이름) = 종류별 활성 토큰 state_db 645 · flag_or_config_file 224 · global_queue 76 · scheduler_or_os_name 54 (12-18: 619·202·83·52)
- 감사 이력 1,559 → 3,381 = 이후 리뷰·보고 문서 누적 (지시대로 소급 수정 대상 아님)

## 2. 12-18 이후 늘어난 몫의 출처 [확인 · 파일별 차이]

| 종류 | 늘어난 파일 (증가 토큰) | 판단 |
|---|---|---|
| python_identifier 66→105 | `.claude/backups/…/uncommitted_5files.patch` 19 · 시험 6파일 20 (`test_batch_plugin_env_leak` 8 등) | 백업 패치 = 미추적 소음 · 시험은 물리 이름(orca.db 등) 대조 = 단계 (e) 전까지 정상 |
| script_name 90→125 | guide.txt 8 · 시험 5파일 19 · hook-worker-failure.sh 1 · install.sh 1 | 시험·안내의 기존 스크립트 이름 인용 (rename 전) |
| product_mention 179→202 | codex/gemini/haiku-auto.bat 각 4 · 시험 4 · `hs_err_pid9288.log` 2 · agent_registry.py 1 | **재발 후보 1** (아래 · bat 3개 같은 꼴) · agent_registry = 단독 사본 대체 값(재발 아님) · hs_err 로그 = 미추적 소음 |

### 재발 후보 (새 코드가 옛 이름을 새로 씀)

1. `.claude/scripts/codex-auto.bat` (3ac3e174) 임시 파일 `%TEMP%\orca-claim-codex-%CHILD_ID%.txt` 신설 — gemini/haiku-auto.bat 같은 꼴 · **수정 금지 파일**(인벤토리 FORBIDDEN) → 보고만
- (재발 아님 · 확인 후 제외) `.claude/scripts/lib/agent_registry.py:36` `return "orca.db"` = `orch_names` 를 import 못 하는 단독 사본용 대체 값 (R375 1c068c37 · 32행 주석 «정본 lib/orch_names 와 같은 값») · 정상 경로는 27·31행 정본 import
- 생성기가 미추적 파일(백업 패치·JVM 오류 로그)도 세어 활성 수치가 부풀려짐 → 생성기에 `.claude/backups/`·`*.log` 미추적 제외 추가(12-24 · 12-18 판 수치 불변) · 제외 뒤 재집계 [확인]: python_identifier 105→**86** · product_mention 202→**199** · env_or_const 75→**35** (나머지 종류 동일)

## 3. 직접/간접 호출 검증

- 직접: `test_orch_names_20261218.py` 26 passed [확인] (env_lookup 정본·옛 접두사 alias·충돌·물리 이름 함수)
- 간접(동적 조립 후보): 생성기 JSON `dynamic_or_indirect_sites` (12-18 252건 기준 목록) — 이번에 새로 확인한 호출 경로 없음 [미확인: 동적 조립 사이트 개별 재대조는 하지 않음]

## 4. 단계 상태

| 단계 | 상태 |
|---|---|
| (a) 인벤토리 | 완료 (12-18 · 이번 재집계) |
| (b) 정본 맵·adapter·환경변수 전환 | 부분 (alias 31 유지 · env_or_const 활성 201→35 · 소음 제외 기준) |
| (c) 시험 | 부분 (orch_names 26 passed) |
| (d) 파일 rename | 0 (미착수) |
| (e) 물리 이름(DB·큐·표식 파일) 이동 | 승인 대기 (외부 차단) |

## 12-25 07:4x 재집계 (생성기 읽기 전용 실행 · base aa7b7159 · 출력은 scratchpad)
- active_by_kind: state_db 661 · flag_or_config_file 224 · product_mention 203 · script_name 125 · command_skill 87 · python_identifier 86 · global_queue 76 · scheduler_or_os_name 54 · **env_or_const 35** · orcl_orcr 3
- env_or_const 35 = 이름 18종: `guide.txt` 25곳(옛 ORCA_GATE_WORKERS·ORCA_GATE_MEM_*·ORCA_HOOK_DB_TIMEOUT·ORCA_IMPACT_INDEX·ORCA_TEST_MODE 등 17종 표기) · `lib/orch_names.py` 4곳(옛 이름 호환층 · 이행용 유지) · 접두 목록 4곳(broker.py:49 · repair_sandbox.py:40 · state_db.py:27 · request-ledger.py:58 · 호환용 여부 [미확인]) · 시험 2곳
- 다음 (b) 한 단위: guide.txt 25곳을 새 이름(ORCH_*)으로 적고 «옛 ORCA_* 도 읽음» 한 줄 · 접두 목록 4곳 본문 확인 · guide.txt 는 B6 게이트 스테이징에 있어 B6 커밋 뒤

## 12-25 11:5x 재집계 (R375@4a1c8d29·9e99f0da · 생성기 읽기 전용 · base aa7b7159 · 작업 트리 기준 · 출력 scratchpad)
- 07:4x 판이 남긴 다음 단위(guide.txt 옛 ORCA_ 25곳) 실행: 21곳 → ORCH_ (옛 이름을 일부러 설명하는 3136·3205·3254 줄 유지) · 시험 `test_9e99f0da_guide_env_names_20261225.py` (고치기 전 1 fail → 후 2 passed · ② guide 가 안내하는 ORCH_ 이름이 코드에 실제로 있음 검사)
- active_by_kind env_or_const **35 → 19** [확인] · 남은 19 내역 = 전부 의도된 자리:
  | 자리 | 줄 | 성격 |
  |---|---|---|
  | `lib/orch_names.py` | 4·5·26·56 | 옛 접두 alias 정의 정본 (`LEGACY_ENV_PREFIX`) |
  | `lib/broker.py:49` · `lib/repair_sandbox.py:40` · `lib/state_db.py:27` · `request-ledger.py:58` | 각 1 | orch_names 를 import 못 하는 단독 사본용 대체 함수 (ORCH_ 우선 · ORCA_ 예비) |
  | guide.txt | 3136·3205·3254 | 옛 이름 설명 줄 (이행 기록) |
  | 시험 2파일 | — | 옛 이름 거부·호환 검사 자체 |
- 활성 실행 경로에서 옛 ORCA_ 이름만 읽는 곳 0 (모두 ORCH_ 우선 + 이행용 예비) · 남은 단계 (d) 파일 rename · (e) 물리 이름 이동(승인 대기)은 그대로
