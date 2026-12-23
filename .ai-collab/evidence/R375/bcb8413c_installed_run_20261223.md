# R375 bcb8413c0a48b0ca 잔여 — 설치판 실제 FTS 검색·상태줄 응답·broker gc 실행 (2026-12-23)

## 요구 원문 (state.json review_items_seen)
> 공식 원문 및 해외 사례 실제 확인 근거: https://www.sqlite.org/fasterthanfs.html (작은 blob의 open/close 비용, 크기·OS별 결과 차이), https://www.sqlite.org/fts5.html (외부 콘텐츠 동기화 및 integrity-check), https://git-scm.com/docs/git-maintenance (Git 유지보수), https://code.claude.com/docs/en/best-practices (컨텍스트·규칙 범위), … CFFS … TABLEFS … NTFS … 설치 버전 및 국내 사례 추가 검증, 타사 수치 전용 금지.

최신 부분 판정 잔여 (리뷰 5148행): «대상 실제 검색/상태줄 응답·broker 실행 및 국내 사례 미확인; --help를 실행 합격으로 보지 않음.»

## 이번 범위
e7621c39 `bcb8413c_installed_paths_20261222.md` 의 경로·해시 대조는 재제출하지 않는다. 그때 `--help` 수준으로만 돌렸던 세 경로를 **설치본 코드 그대로 실제 실행**했다. 국내 사례는 조사하지 않음 [미확인].

실행: `python -B .ai-collab/evidence/R375/bcb8413c_installed_run_20261223.py` → 같은 이름 `.json`
- 대상 = `.claude/state/merge-targets.txt` 의 C:\IFRS_PJT · C:\ICMAI_PJT (설치본 모듈을 그 위치에서 import · 모듈 경로가 대상 안인지 assert).
- 데이터는 전부 임시 폴더 · 모든 자식 python 에 감사 훅(sitecustomize)을 넣어 대상 root·kit `.claude/state` 아래 쓰기 open·쓰기 sqlite 연결을 기록 → 6개 묶음 모두 0 [확인]. 감사 훅 자가 확인: 같은 sitecustomize 로 금지 폴더에 일부러 쓰면 기록이 남음 (`{"ev": "open", "path": ".../forbid/x.txt"}`) [확인].
- 1차 실행 실패 2건은 계측 스크립트 문제(아래)였고 고친 뒤 재실행 — 대상 코드는 그대로.

## 1. FTS 검색 실제 응답 (설치본 improvement_db · 스키마 6) [확인]
| | IFRS_PJT | ICMAI_PJT |
|---|---|---|
| 한글 질의 «회귀 시험 중 메모리 압박이면 병렬을 줄여야 하나» | #1 «회귀 시험 메모리 압박 시 병렬 축소» · 35.7ms | 같은 결과 · 46.2ms |
| 영어 질의 «git maintenance prefetch» | #3 · 5.9ms | #3 · 8.9ms |
| 무관 질의 (요리 레시피) | 추천 0 · 5.3ms | 추천 0 · 6.6ms |
| FTS5 `integrity-check` (improvements_fts · 3행) | ok | ok |
| 설치 훅 `inject_experience._improvement_lines` (임시 root) | 3줄 주입 («🔧 검증된 개선» 머리 · #1 · 적용 기록 안내) · 42.9ms | 같은 3줄 · 69.2ms |
| 같은 훅을 **실제 대상 root** 로 | 주입 0줄 · 1.4ms · DB 새로 만들지 않음 | 0줄 · 1.0ms · 만들지 않음 |

사실 [확인]: 두 대상 모두 `.claude/state/improvement/improvement.db` 가 없다 → 지금 설치판에서 매 프롬프트 FTS 경로는 «DB 없음 → 즉시 생략» 으로 끝난다 (connect_light 가 생성하지 않는 설계대로). 실제 대상 데이터로 검색 결과를 본 것은 아니다 — 검색 응답은 임시 DB 에 넣은 [예시] 3건 기준.

## 2. 상태줄 실제 응답 (대상 .claude 복사본 · Claude Code 와 같은 명령) [확인]
호출 = 복사본 settings.json 의 `statusLine.command` 그대로 (`bash "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh"` · `CLAUDE_PROJECT_DIR`=복사본 Windows 경로 · stdin JSON).
| | 1회 | 2회 | 3회 | 줄 수 | `[FIX] kit` 폴백 | U+FFFD |
|---|---|---|---|---|---|---|
| IFRS_PJT | 7,962ms | 9,269ms | 1,936ms | 11 | 없음 | 0 |
| ICMAI_PJT | 6,676ms | 3,566ms | 4,620ms | 11 | 없음 | 0 |

- 시간은 다른 세션의 회귀 시험이 도는 중 측정 (CPU 경쟁) → 성능 수치로 쓰지 않음 [확인: 측정값 · 성능 판단 불가].
- 복사본은 20MB 넘는 파일(IFRS sessions.db 82MB 등)·worktrees 제외 → 그 파일을 읽는 줄은 실제 대상과 값이 다를 수 있음 [추정].
- 계측 1차 실패 원인: wrapper 를 `bash C:\…\statusline-wrapper.sh` (역슬래시만) 로 부르면 `${BASH_SOURCE[0]%/*}` 가 디렉터리를 못 잘라 `[FIX] kit` 폴백 — Claude Code 는 `$CLAUDE_PROJECT_DIR/.claude/...` (슬래시 섞임) 로 부르므로 실제 경로에선 안 생김 [확인: 같은 명령으로 재실행 시 정상].

## 3. broker gc 실제 실행 (설치본 broker.py · 임시 broker_root) [확인]
임시 bare 미러에 `refs/incoming/RPROBEOLD`(처리 기록 GC_KEEP_SEC+1일 전) · `RPROBENEW`(방금) · `refs/remote-tip/x` · 2시간 지난 작업 사본 1개.
| | IFRS_PJT | ICMAI_PJT |
|---|---|---|
| `gc(force=True)` | ran · removed_refs 1 · removed_work 1 · 4.05초 | ran · 1 · 1 · 3.12초 |
| 남은 ref | `refs/incoming/RPROBENEW` 만 (remote-tip 삭제) | 같음 |
| 바로 다시 `gc()` | ran False · interval (하루 1회 stamp) | 같음 |
| commit 85% 로 `gc(force=True)` | ran False · «memory 85.0%» (압박 시 미룸) | 같음 |
| Broker 승인 DB 위치 | `ORCHESTRATION_ROOT`=임시 broker_root (kit·대상 승인 DB 미사용) | 같음 |

## 4. 이 PC 의 broker 실행 여부 [확인]
- 실행 중 프로세스 명령줄에 `broker.py` 0건.
- 작업 스케줄러(1차 실행 `schtasks /query /fo csv /nh`): «broker» 를 포함한 행은 Windows 기본 `\Microsoft\Windows\BrokerInfrastructure\BgTaskRegistrationMaintenanceTask` 1건뿐 — kit broker 와 무관. 2차 실행은 schtasks 60초 시간 초과(다른 시험 부하)로 조회 실패.
- → 이 PC 에서 kit broker 는 상시 실행되지 않는다 · 대상 settings.json 등록 0 (e7621c39 기록과 일치).

## 발견 결함
없음 (대상 코드 기준). 참고: 대상 2곳에 개선 DB 가 없어 FTS 주입이 설치판에서 실제로 작동한 적이 없다 [확인] — 결함인지(설치 시 생성 누락) 설계인지(명시 실행 때만 생성)는 판정하지 않음.

## 판정
**부분 (PARTIAL)** — 잔여 3개(대상 실제 검색·상태줄 응답·broker 실행)는 설치본 코드 실제 실행으로 충족 [확인] · 국내 사례 [미확인] · 실제 대상 데이터 검색은 DB 부재로 불가 · 상태줄 성능은 부하 중이라 판단 불가.
