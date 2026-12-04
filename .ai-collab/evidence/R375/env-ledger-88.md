# R375 88·89차 — 형상관리 환경 의존성 원장 (2026-12-04)

조사: git 전제 후보 87개 파일(시험 제외) — `.claude/scripts` 43 · `.claude/hooks` 44. 결론은 각 함수 본문과 등록 경로
(settings.json · tool-dispatch.py PRE/POST/STOP 표 · prompt-dispatch.py 표 · SessionStart)를 읽고 냄 (읽기 전용 조사 2건 병렬).
대상 4곳 실제 환경 [확인]: INotification·AiTokenDash = git · IFRS_PJT = SVN · ICMAI_PJT = 형상관리 없음 —
merge-to-target 이 `.claude/hooks`·`.claude/scripts` 전체를 복사하므로 kit 훅·스크립트가 네 환경 모두에서 돈다.

판정 범주: 멈춤 / 조용히 건너뜀 / 검사 누락(보안·검증 공백) / 틀린 값 / 정직 표기(미측정·SKIP) / 정상(가드)

## 이번 회차에 고친 것 (88차 수직 경로)

| # | 위치 | 종전 (git 없는 대상) | 지금 | 시험 |
|---|---|---|---|---|
| 1 | save_solution._capture_session · `_session_commits` | git log 직접 실행 · SVN/무형상관리 = 해결책 빈 값 | `_session_evidence` — git = 해시 확정 커밋 · svn = 저장소 UUID+리비전+경로+파일 해시 · none = manifest · 둘 다 = 파일별 가장 가까운 루트 · 같은 깊이 = 모호(제외+사유) · 탐지 실패·도구 없음 = 근거 없음+사유 | test_r375_88 (실제 svnadmin 저장소) |
| 2 | 새 공통 모듈 lib/vcs_capability.py | 형상관리 판별 공통 계약 없음 (independent_verifier._svn_changed 1곳뿐) | detect/owner/wc_identity/svn_modified/manifest · none ≠ unknown · 표식 있음+도구 없음 = tool_ok False · 읽기 전용 | 위 |
| 3 | hooks/tool/pre_commit_full_check `_svn_syntax_gate` | 루트에 .svn 없으면 검사 없이 통과 | capability 로 위쪽 탐지 · 하위 폴더 = 사유 표시 차단 · 도구 실행 불가 = 차단 | test_r256 40 passed |
| 4 | svn commit 비밀값 검사 | secret_scan·pre-commit-secrets 가 git 문자열에만 반응 → svn commit(= 중앙 반영) 검사 0 | `_svn_secret_scan` — 작업본 수정·추가 파일 · 정본 패턴(secret-scan.sh 를 실행 때 읽음) · 확인 불가 = 차단 | test_r256 |
| 5 | sync-to-team.sh (Stop 비동기) | 대상에서도 돌아 형제 폴더 팀 저장소를 대상 내용으로 덮을 위험 (git 없으면 전체 복사) | 전파받은 대상(kit-merge-manifest 있음)이면 종료 | test_r375_88 |
| 6 | ai-collab-report.prompt_notice (매 프롬프트) | 협업 폴더 없는 대상에도 «UNKNOWN · 루프 꺼짐» + 백그라운드 fetch | 그 프로젝트에 .ai-collab 이 있을 때만 | test_r375_88 |
| 7 | verify-fresh-clone refers | `fname in 값` 부분 문자열 = 접두사·접미사·다른 폴더도 YES | 끝 경로 조각 정확 일치 + 폴더가 적혀 있으면 state | test_verify_fresh_clone 30 passed |

## 잔여 (위험 순 · 미수정 · 다음 회차)

| # | 위치 | git 없는 대상에서 | 범주 |
|---|---|---|---|
| R1 | independent_verifier.collect_evidence/judge | 변경 목록 빈 값 → 범위 위반 0 → «VERIFIED · scope OK» | 틀린 값 (거짓 검증) |
| R2 | independent_verifier.codex_check | 영향 시험 0개 → 보고서 PASS 인정 | 검증 공백 |
| R3 | plugins/review_qa/hooks/post-impl-verify.sh (PostToolUse 등록본) | 변경 목록 빈 값 → 모든 검사 건너뛰고 «All checks passed» | 틀린 값 (거짓 통과) |
| R4 | drift-detect `_gated_clean_head` (상태줄) | 기준선 갱신 불가 → DRIFT·FREEZE 위반 영구 표시 (IFRS 실측) | 틀린 값 |
| R5 | svn commit 회귀 시험·문서 동반 검사 | git 경로의 regression-gate 확인에 해당하는 SVN 분기 없음 | 검증 공백 |
| R6 | stop-six-guards 골든 지문 · RPA 변경 감지 | 코드 변경이 지문에 반영 안 됨 → 옛 골든 결과 재사용 · RPA 증거 요구 미발동 | 틀린 값 · 공백 |
| R7 | request-ledger scope-check | 변경 0 → 범위 이탈 0 통과 · git 미설치 = 예외 | 틀린 값 · 멈춤 |
| R8 | repair_sandbox.create → supervisor safe_mode · worker_git → codex-auto | worktree 생성 실패 → 영구 pending · 30초 무한 재시도 | 멈춤 |
| R9 | prompt/inject_compact_reminder `_safe_to_clear_git` | .git 없으면 «/clear 해도 안전» 단정 (SVN 미커밋 무시) | 틀린 값 |
| R10 | session_write_guard `_dirty` | 판정 불가 = 통과 → 다른 세션 미커밋 파일 보호 공백 | 검사 누락 |
| R11 | sync-plugins `_uncommitted_paths` | 커밋 안 된 .claude 수정본 보호 사라짐 | 검사 누락 |
| R12 | Stop 스냅샷(stop-snapshot·session-stop-snapshot·session-snapshot-save) | 변경 목록 빈 값 · 오류 문자열 기록 | 틀린 값 |
| R13 | resume-last-24h 협업 지시 | 대상 세션에도 «첫 동작으로 ai-collab wait» 지시 | 대상 오염 |
| R14 | run-language-tests shell · cleanup-on-demand plugins | 검사 0건을 실행으로 집계 · 전부 폐기 후보 | 틀린 값 |
| R15 | 형상관리 없는 대상 | 커밋 시점 관문 자체 없음 (문법·비밀값·회귀) | 설계 공백 — 편집 시점 검사·file_audit 근거로 대체 필요 |
| R16 | svn 명령줄 도구 + 한글 경로 (2026-12-04 회귀 게이트 재현) | svnadmin·svn checkout 이 한글 경로를 콘솔 코드페이지 상태에 따라 다른 이름으로 만듦(같은 시험이 단독 성공·묶음 실패 · E180001) — 우리 코드가 아닌 도구 환경 | 환경 의존 — 시험은 영문+공백 경로로 · 실제 대상 IFRS 경로는 영문이라 현재 영향 없음 · 한글 경로 svn 대상이 생기면 재검증 |

## 정당한 kit 자체 의존 (보존)

ai-collab-report 의 `_git`·`_remote_ref`·wait·report·ack (.ai-collab ↔ GitHub origin) · quality-baseline (evidence 기록·mutate) ·
merge-to-target 의 kit 쪽(이력 해시·3-way·HEAD 스냅샷·archive) · install-git-hooks post-merge · lib/broker.py (push 게이트웨이 ·
git 없으면 의도된 BLOCKED) · regression_gate·precommit-encoding-check (git commit 때만) · ab-compare·adaptive/integrated/hourglass-audit ·
sandbox-integrity-baseline · test-phase1-vertical-poc.

## 정직 표기·가드로 정상인 것

session-start-git-fetch (rev-parse 실패 = 조용히 종료) · cleanup-orphans · update_notice («확인 불가») · approval_gate_detect
(`_kit_script_unchanged` manifest 대체·fail-closed · SVN 위험 명령 별도) · statusline git ⏳ · quality-gate SKIP · request-ledger resume
«확인 불가» · merge-to-target 대상 --force 보류.

## 89차 4환경 합격 행렬 (이번 회차 실제 실행분만)

| 기능 \ 환경 | git only | SVN only | 둘 다 (중첩·같은 깊이) | 없음 |
|---|---|---|---|---|
| 형상관리 탐지 | PASS | PASS (실제 svn) | PASS | PASS · unknown 구분 PASS |
| 세션 변경 근거 수집 | PASS (해시 확정) | PASS (UUID+r+해시) | 파일별 소유 PASS · 모호 제외 [시험: 탐지만] | PASS (manifest) |
| 도구 없음 | PASS (tool_ok False · 근거 미확인) | 미검증 (svn 제거 시험 없음) | 미검증 | 해당 없음 |
| 커밋 전 비밀값 | 기존 PASS | PASS (신규) | 미검증 | 해당 없음 (커밋 시점 없음 = R15) |
| 커밋 전 문법 | 기존 PASS | PASS · 하위 폴더 차단 | 미검증 | 해당 없음 (R15) |
| 협업 안내·팀 동기화 | kit 만 PASS | 대상 무출력 PASS | — | 대상 무출력 PASS |
| 검증·영향·스냅샷·범위 | 기존 | R1~R12 미수정 | 미수정 | 미수정 |

미검증: 다른 PC 실행 · offline·권한 거부 실제 재현 · 읽기 전용 작업본 · 동시 세션 · 환경 전환/재시작 · CI.
