# a3137f0e (환경 의존성 원장) — 고위험 47지점 ↔ 시험 연결표 (2026-12-17)

판정 5ec74d3b 3항의 요구: 등급만으로는 미충족 → 위험별 시험 연결 · 원본/사본은 하나의 계약으로 묶기 · 진짜 시험이 없는 곳만 표적 격리 시험.
등급·행 번호의 출처 = `a3137f0e_closure_20261217.md` 부록 B (생성기 `a3137f0e_closure_classify_20261217.py` · BASE 6f8a3447).
시험 파일: `T` = `.claude/scripts/tests/test_high_risk_points_20261217.py` (새로 만듦) · `S` = `.claude/scripts/tests/test_setup_scheduler_rollback_20261217.py` (기존).
모두 임시 폴더·로컬 서버·가짜 명령으로만 실행한다. 실제 설치·전송·게시·레지스트리·프로세스 종료는 하지 않았다.

## 1. 연결표 (계약 14묶음 = 47지점)

| # | 계약 (실제 작업 경계) | 지점 (파일:원장 행) | 수 | 시험 |
|---|---|---|---:|---|
| 1 | AI 도구 등록 정리: 정해진 이름만 해제 · 이미 맞으면 변경 0 · 실패해도 계속 | `auto-install-deps.sh` 111·112·122·131·140·161 (`.claude/hooks` 사본 + `plugins/exec_orch/hooks` 원본 = 6쌍) | 12 | T `test_autoinstall_*` 5건 (사본 = 원본 내용 일치 시험 포함) |
| 2 | 외부 알림: 서버가 받았을 때만 성공 · 실패면 대기 파일 보존 | `outbox-write.sh` 88 · `hook-06-notify.sh` 41·51 | 3 | T `test_outbox_*` · `test_notify_*` |
| 3 | 원격 게시: 자기가 만든 파일만 · 사용자의 가지·스테이징·작업 폴더 불변 | `external-trends-sync.sh` 185 | 1 | T `test_trends_*` |
| 4 | 예약 작업 등록 실패 때 기존 작업 보존 | `external-watchdog-register.bat` 39·43 · `15-auto-dev.bat` 48·51 | 4 | S `test_failed_register_*` · `test_successful_*` · `test_killswitch_*` |
| 5 | 편집기 강제 재시작은 명시 설정 + 오래된 신호일 때만 | `external-watchdog.py` 109 | 1 | T `test_watchdog_kills_editor_only_*` |
| 6 | 워커 종료는 지정한 번호(PID) 하나의 하위만 | `lib/watchdog_helpers.py` 327 | 1 | T `test_watchdog_helper_kill_fallback_*` |
| 7 | 자동 시작 등록·종료는 자기 이름만 · 실패를 성공으로 알리지 않음 | `05-services.bat` 45·52·55 | 3 | T `test_services_touch_only_own_autostart_names` |
| 8 | 필수 도구: 없는 것만 설치 · 실패는 실패로 | `06-prereqs.bat` 25·41·52·74·94 | 5 | T `test_prereqs_*` 4건 |
| 9 | 프로젝트 의존성 설치 결과 · Claude 실행 | `09-finalize.bat` 50·126 | 2 | T `test_finalize_*` |
| 10 | 문자 인식 프로그램 설치 결과 | `11-media-enhance.bat` 50 | 1 | T `test_media_tesseract_*` |
| 11 | AI 도구 설정 추가: 한 번만 · 모든 항목 실행 | `14-mcp-figma.bat` 38 · `17-community-standards.bat` 12·18·24 | 4 | T `test_figma_*` · `test_community_standards_*` |
| 12 | 작업 워커: 작업 1건 = 실행 1회 · 실패는 완료 폴더로 가지 않음 | `claude-auto.bat` 170·182·189 | 3 | T `test_claude_worker_*` (182·189 = 사용량 소진 뒤 재시도 경로: 대기 진입까지만) |
| 13 | 자동 개발 래퍼 | `auto-dev-wrapper.bat` 33 | 1 | 기존 `test_agent_counts_by_memory.py` (가짜 CLI 분기) |
| 14 | DB 쓰기: 선점 1회 · 추가만 · 중간 실패 때 옛 값 유지 · 다시 돌려도 중복 0 | `lib/task_state.py` 31 · `log-activation.py` 37 · `log-decision.py` 59 · `track-determinism.py` 56 · `rag-graph.py` 56 · `sync-assistant-from-jsonl.py` 35 | 6 | T `test_task_state_*` · `test_activation_*` · `test_determinism_*` · `test_graph_*` · `test_assistant_sync_*` |
| | **합계** | | **47** | |

## 2. 연결하면서 찾은 실제 결함 (재현 → 수정)

| 결함 | 고치기 전 재현 | 수정 |
|---|---|---|
| 알림 유실: 서버가 500 으로 답해도 `curl` 은 성공으로 끝나 대기 파일을 지움 | 로컬 서버 500 → 남은 대기 파일 0 | `-f` 추가 → 1개 남음 (`outbox-write.sh` · `hook-06-notify.sh` · `notify.bat`) |
| 외부 동향 스크립트가 사용자 작업을 게시: 현재 폴더에서 가지 전환 → 커밋 → push → 복귀 | 스테이징한 미완성 `work.py` 가 원격 가지에 올라가고 작업 폴더는 옛 내용이 됨 | 임시 작업 폴더에서 자기 파일만 커밋 · 시작점 = 원격 main |
| 같은 스크립트가 오류 페이지(500)를 «변경» 으로 봄 | 500 → `[changed]` 기록 | `-f` |
| 설치 실패를 성공으로 안내 | `06-prereqs` Claude Code · `09-finalize` npm install | 종료 코드 확인 |
| Windows 에서 한글 알림이 깨진 바이트로 전송 (명령 인자로 넘기면 UTF-8 이 아님) | «작업 실패» → `c0 db be f7…` (CP949) 로 도착 | 본문을 표준 입력으로 → UTF-8 그대로 도착 |
| 작업 워커가 작업을 마친 뒤 완료 처리 전에 죽음: `for (…)` 블록 안의 `set /a X=(크기)/4` 닫는 괄호가 블록을 끝냄 | «/4 was unexpected at this time» · 종료 255 · 완료 폴더로 안 감 | 따옴표로 묶음 (워커는 기본 꺼짐) |
| 실패 안내 문구가 안 보임: 지연 확장에서 `[!]` 가 지워짐 | «Some services failed» 대신 «[» 만 출력 | `[X]` (01·05·15 모듈) |
| npm 설치본(`claude.cmd`)이면 첫 호출에서 배치가 끝나 뒤 항목 미실행 | `17-community-standards` 3개 중 1개만 실행 | `call` 추가 (`claude-auto.bat` · `09-finalize` 동일) |

역검증: 고치기 전 커밋(046be70a)에 이 시험만 얹으면 15건 실패, 고친 뒤 전부 통과.

외부 동향 스크립트는 **이 PC 예약 작업에 등록돼 있지 않다**(12-17 22:40 조회). 이 PC 에서 실제 사고가 있었다는 뜻이 아니다.

## 3. 나머지 등급과 미확인

| 구분 | 수 | 처리 |
|---|---:|---|
| 중간 | 17 | 시험 없음 유지. 그 줄을 고칠 때 게이트의 영향 시험 선택으로 재검토 |
| 낮음 | 172 | 실행 안 되는 줄·읽기 전용·경로 정의 — 부록 B 의 줄별 근거로 비해당/낮음 |
| 미확인(위험) | 1 | 유지 |
| 미확인(실행 경로, 179지점 중) | 33 | 유지 — 실행하는 곳을 찾지 못함. 외부 예약 등록 상태는 다른 PC 에서 관측하지 않음 |

한계: 격리 시험은 «그 줄의 동작 계약» 을 확인한 것이며, 운영에서 실제로 실행됐다는 증거가 아니다.
