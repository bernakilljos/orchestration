# R375 4e032ad0424c35ff — 등록 대상별 capability → 실제 호출·로드 매핑 실행 (2026-12-23)

## 요구 원문 (state.json review_items_seen)
> 전체 적용 대상: 설치 EXE(Inno Setup)·install.bat/.sh·setup/modules·Git 신규 설치·/install-to·업데이트/repair·동적 전파·plugin 원본/생성물·skills/commands/agents/rules/templates/docs·Python/PowerShell/Bash/bat/JS 및 모든 lib/resource/import·Python/npm/CLI/Git/SVN/브라우저 런타임 및 실제 버전·Hook(이벤트/순서/중복/설정 소스)·statusline wrapper/모든 의존 모듈/실제 표시 및 성능·MODS/MCP/설치 플러그인 및 사용자/프로젝트 범위·settings/CLAUDE.md/env/권한/user profile·전역/프로젝트 DB와 schema/sql/index/seed·queue/lock/claim/fencing/worker config·스케줄러/watchdog/자동 보고·회귀 도구/테스트 설정·Git/원장 연동/웹 게이트/보안 정책·CLI provider별 연동·기타 현재 존재하는 모든 capability를 실제 호출과 매핑. 명시 열거 외 신규 자산도 동적 발견 대상. 사용자가 등록한 프로젝트 및 PC만 대상으로 동적 발견하고 사용자·솔루션별 설정/비밀/라이선스/권한을 보존.

리뷰 표 4098행: «기존 범위 증거 대조 대기 | 대상별 설치/로드/실행/복구 증거». 이 key 의 기존 증거 파일 없음 (evidence/R375 에 4e032ad0_* 0개 · 보고서 언급 2곳은 목록·판정대기뿐).

## 이번 범위 (Claude 몫 · 이 PC)
대상 = `.claude/state/merge-targets.txt` 에 등록된 C:\IFRS_PJT · C:\ICMAI_PJT (동적) + 기준 kit. 요구 열거 중 이 PC 에서 실행으로 확인 가능한 축만: 런타임 실제 버전 · Hook 등록(이벤트·중복·파일 존재·문법·kit 판 일치) · statusline wrapper · 자산(rules·skills·commands·agents·hooks·lib) 판 일치 · lib import 해결 · 프로젝트 DB schema · 비밀·사용자 설정 보존 · 스케줄러 · 업데이트/repair 미리보기 실행.
제외 [미확인]: 설치 EXE(Inno Setup)·install.bat 신규 설치 실제 실행(설치 쓰기·전역 설정 변경이라 금지 범위) · 브라우저 런타임 · MODS/MCP 실제 활성 · 다른 PC.

실행: `python -B .ai-collab/evidence/R375/4e032ad0_capability_map_20261223.py` → 같은 이름 `.json`
- 읽기 전용 (settings 파싱 · 해시 · `.py` 메모리 compile · `.sh` `bash -n` · DB `mode=ro` · 비밀 값은 읽지 않고 존재·해시만).
- kit 기준 = git HEAD 트리 (전파는 커밋된 판만 보냄 · 작업본 미커밋 편집과 구분 · 줄바꿈 차이는 따로 분리).
- 업데이트 미리보기: `merge-to-target.py <대상 복사본>` (`--apply` 없음) · 감사 훅이 kit `.claude/state`·실제 대상 아래 쓰기·삭제·이름 바꾸기를 **차단**(PermissionError)하고 기록.

## 결과 [확인]
### 런타임 실제 버전 (이 PC · PATH)
Python 3.14.2 · git 2.52.0.windows.1 · GNU bash 5.2.37 (msys) · node v24.14.1 · npm 10.6.0 · svn 1.14.2 · PowerShell 5.1.26100.10248 · Claude Code 2.1.357.

### Hook·상태줄
| | kit | IFRS_PJT | ICMAI_PJT |
|---|---|---|---|
| 등록 수 (이벤트 12종) | 54 | 59 | 58 |
| 참조 파일 (.claude·plugins) | — | 46 · 전부 존재 · 문법 ok | 45 · 전부 존재 · 문법 ok |
| kit HEAD 와 내용 일치 (줄바꿈 무시) | — | 전부 (kit 트리에 없는 `auto-clear-on-stop.sh` 1개 = 대상 고유 Stop 훅) | 전부 |
| 빈 `true` 훅 | 0 | **4** (SessionStart 1 · PostToolUse Edit\|Write 3) | **4** |
| 같은 이벤트·matcher 중복 | 0 | `PostToolUse:Edit\|Write:true` ×3 | 같음 |
| statusLine wrapper | 존재·문법 ok | 존재·문법 ok (실행 응답은 bcb8413c 문서 · 11줄 · 폴백 없음) | 같음 |

### 자산 판 (kit HEAD 대비)
| | rules | skills | commands | agents | hooks | scripts/lib |
|---|---|---|---|---|---|---|
| IFRS 내용 차이 (줄바꿈만 / 실제) | 3 / 0 | 98 / 0 | 34 / 0 | 0 / 0 | 22 / 0 | 8 / 0 |
| ICMAI 내용 차이 (줄바꿈만 / 실제) | 3 / 0 | 98 / 0 | 34 / 0 | 0 / 0 | 22 / 0 | 9 / 0 |
| 대상에만 있는 파일 (IFRS / ICMAI) | 1 / 1 | 18 / 18 | 0 | 0 | 1 / 0 | 1 / 1 |

- 실제 내용 차이 0 — 차이는 전부 CRLF↔LF (`tr -d '\r'` 후 sha256 동일 4건 표본 손확인 포함).
- skills 18개 차이: kit HEAD 에 추적되지 않는 생성물(sync 결과) [추정].
- lib import: 대상 .py 323개가 쓰는 kit lib 모듈 중 대상에 없는 것 0.

### 프로젝트 DB (orca.db · mode=ro)
kit 36표 · IFRS 28표 (kit 대비 없음 8: agent_budget_reservations·agent_dag_runs·planner_proposals·tech_* 5) · ICMAI 22표 (없음 14: 위 8 + hook_spool_applied·ping_pong_tracker·recurrence_* 3·verify_after_edit_patterns). 없는 표는 모두 그 기능 모듈이 처음 쓸 때 `CREATE TABLE IF NOT EXISTS` 로 만든다 (agent_registry.py·tech_discovery.py·planner.py·recurrence-tracker.py·state_db.py) → 해당 기능을 그 대상에서 아직 안 썼다는 뜻 [추정] · 결함 판정 안 함.

### 사용자·솔루션별 설정 보존
IFRS: `.env` 있음(kit 에 없음) · `settings.local.json` kit 과 다름 · `.mcp.json` 대상 고유(servers: excalidraw) · CLAUDE.md 대상 고유. ICMAI: `.env` 있음 · settings.local·.mcp.json 없음 · CLAUDE.md 대상 고유. 값은 읽지 않음.

### 스케줄러
작업 스케줄러에서 kit 경로를 참조하는 행 6 · IFRS·ICMAI 경로 참조 0 (대상 전용 예약 작업 없음).

### 업데이트/repair 미리보기 (IFRS 복사본 · 무거워 1곳만)
rc 0 · 13.2초 · **금지 경로 쓰기 시도 0건** · 출력 «[DRY-RUN] 변경 요약: +583 추가 ~1 수정 · 보류 0 (대상 파일 삭제 없음)» (+583 은 복사본에 .claude·CLAUDE.md 만 넣어 plugins/·setup 등이 없기 때문) · «settings.hooks 대체로 제거 0» · kit 미커밋·미추적 57개는 «커밋된 판만 전파» 로 보류 · «복구 계획: 이 실행이 쓴 파일을 실행 전 바이트로 되돌림».

## 발견 결함
**kit 에서 제거한 빈 `true` 훅이 대상에 남아 있고 다음 전파에서도 지워지지 않음.**
- kit 4f4a5b3b (2026-11-18 · R288 성능 P0) 가 `.claude/settings.json` 의 PostToolUse `true` 3개(+template SessionStart 1개) 제거 — 커밋 설명 «Edit/Write 마다 bash 3개만 띄우던 것».
- 대상: `C:\IFRS_PJT\.claude\settings.json:69` (SessionStart · `_disabled_command` install-sec-tools.sh) · `:300` · `:309` · `:318` (PostToolUse `Edit|Write`) — ICMAI 도 같은 4개 [확인].
- 미리보기 출력 «settings.hooks 대체로 제거 0» → 현재 merge-to-target 로는 제거되지 않음 [확인: 복사본 미리보기] · 원인 위치(대상 고유 훅 보존 규칙과 kit 제거분 구분 없음)는 [추정] · 코드 미확인.
- 재현:
```bash
cd C:\pjt\orchestration_v1
python -B -c "import json; d=json.load(open(r'C:\IFRS_PJT\.claude\settings.json',encoding='utf-8')); print(sum(1 for gs in d['hooks'].values() for g in gs for h in g.get('hooks',[]) if str(h.get('command')).strip()=='true'))"
```

출력: `4` (kit `.claude/settings.json` 으로 같은 명령 = `0`).

## 판정
**부분 (PARTIAL)** — 등록 대상 2곳의 Hook·상태줄·자산·import·DB·보존·스케줄러·업데이트 미리보기를 실제 실행으로 매핑 [확인] · 빈 훅 잔존 결함 1건 · 설치 EXE/install 신규 설치 실행·브라우저·MCP 실제 활성·다른 PC 는 [미확인] (설치 쓰기·전역 변경 금지 범위 · 사용자 PC 접근 필요).
