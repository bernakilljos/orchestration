# review1052 — 작업 트리 미커밋 변경 검증 (2026-12-23)

검증자 관점(결함 찾기). 근거 = 코드 + 실제 실행. 소스 수정·git add/commit 없음. 임시 파일 = scratchpad `review1052\`.
표적 시험 실행(파일 묶음별): 31 passed · 5 passed · 6 passed · 14 passed · 4 passed · **1 failed (supervisor 시험 · 아래 S1)**.

## 결함 표

| # | 파일:줄 | 결함 | 재현 명령 | 실제 출력 | 심각도 | 권고 수정 |
|---|---|---|---|---|---|---|
| V1 | `.claude/scripts/verify-change.py:164` | 거짓 PASS 경로 — 현재 판에서 새 시험이 **전부 skipped** 여도 `new_after_ok` 참 (`v != "failed"` 만 봄) → 기준 판 fail 이면 «역검증 fail→pass» PASS | scratchpad `repro_vc.py` 사례 A (기준 판 new=failed · 현재 판 new=skipped · 계약 passed) | `A skip-only after: ('PASS', '역검증 fail→pass · 계약 회귀 0')` | 중 | 현재 판 새 시험 중 passed 가 1건 이상 + 기준 판에서 failed 였던 시험이 현재 판에서 passed 인지(시험별 짝) 확인 |
| V2 | `verify-change.py:153-155` (`_pick`) | JUnit classname 마지막 마디로 파일을 고름 → 클래스 안 시험(`…test_x.TestA`)은 마지막 마디가 `TestA` 라 새 시험·계약 어디에도 안 잡힘 → 정상 fail→pass 도 FAIL(code 2), 클래스 안 기존 실패가 «기존 실패» 로 안 빠져 FAIL, 계약 건수 0 표시 | ① 실제 pytest junitxml: classname 확인 ② `repro_vc.py` 사례 B·C·D | ① `'.claude.scripts.tests.test_cls_x.TestA' test_b` ② `B class new test: ('FAIL', …)` · `C class preexisting: ('FAIL', …)` | 중 (거짓 FAIL · tests/ 중 `class Test` 쓰는 파일 11개) | nodeid 를 JUnit `file` 속성 또는 classname 에서 시험 파일 stem 이 포함된 마디로 매칭 |
| V3 | `verify-change.py:136-139` | `--new` 경로가 저장소에 없으면 `shutil.copy2` 예외가 잡히지 않아 traceback · 종료 코드 1 = 문서상 «역검증 실패» 와 같은 값 (BLOCKED 3 이어야) | `repro_vc.py` 첫 실행 (없는 새 시험 경로) | `FileNotFoundError: [WinError 2] 지정된 파일을 찾을 수 없습니다` (verify-change.py:139) | 낮음 | 새 시험 존재 확인 → 없으면 BLOCKED code 3 |
| M1 | `.claude/hooks/tool/msys_pathconv_fix.py:57` + `_SEG` | heredoc 본문을 git 구간으로 봄 → 문서·파일을 쓰는 heredoc 이 차단되고, 안내된 «고친 명령» 을 그대로 실행하면 **파일 내용에 `MSYS_NO_PATHCONV=1 ` 이 끼어 들어감** | `fix_command("cat > notes.md <<'EOF'\ngit show origin/main:a/b.py\nEOF")` | `"cat > notes.md <<'EOF'\nMSYS_NO_PATHCONV=1 git show origin/main:a/b.py\nEOF"` | 중 | `<<` 이후 종료 표지까지(heredoc 본문)는 판정 제외 · 판정 불가면 통과(보수적) |
| M2 | `msys_pathconv_fix.py:57` | push 제외가 `args[1]=="push"` 만 봄 → `git -C x push …`·`git -c k=v push …`·`git --no-pager push …` 는 제외 안 되고 접두사 붙인 push 를 안내 (docstring «git push 구간 제외» 위반 · 승인 판정 형태 변경) | scratchpad `msys_probe.py` | `'MSYS_NO_PATHCONV=1 git -C sub push origin refs/heads/a:refs/heads/b'` 외 2건 | 낮음 (재실행 시 승인 게이트는 그대로 판정 → 보안 약화 아님) | 전역 옵션(`-C <x>`·`-c <k=v>`·`--…`)을 건너뛴 첫 하위 명령으로 push 판정 |
| S1 | `.claude/scripts/tests/test_supervisor_sandbox_apply_20261223.py:58-60` | 시험이 메모리 admission 에 의존 — 자식 env 에서 `REPAIR_SANDBOX*` 를 지우고 admission 을 고정하지 않아, 가상 메모리(commit) 87.5%↑ 면 `create` 가 deferred → `KeyError: 'path'` 로 실패 (회귀 게이트 간헐 실패 원인) | `pytest -q .claude/scripts/tests/test_supervisor_sandbox_apply_20261223.py` | `KeyError: 'path'` · `1 failed` · acquire 결과 `'admission': 'blocked', 'reason': '가상 메모리(commit) 부족: 22.52/25.69GB (87.7%)…'` | 중 (게이트 불안정) | 자식에서 `sb.admission_now`·commit admission 을 다른 시험처럼 고정 (예: `monkeypatch.setattr(sb, "admission_now", …)` 와 같은 효과) 또는 deferred 면 skip 아닌 재시도 |
| S2 | `.claude/scripts/lib/supervisor.py:_apply_goal_sandbox` (+ `repair_sandbox.apply_merge` 1781-1800) | **후보(실 저장소 미실행)** — 종전엔 커밋 없이 병합해 사실상 no-op 이던 경로가 이제 실제로 `ROOT` 에서 `git checkout main` → `merge --ff-only` → 실패 시 `merge --no-ff` (병합 커밋) 를 수행. 호출 경로 `self_healing.py:487 execute_goal` (제안 자동 승인 `approved_by="self-healing-auto"`) · `orca-10min-loop.py:438` · safe_mode 작업. 공유 작업 트리·기본 인덱스를 다른 세션·게이트가 쓰는 중에도 막는 장치(더러운 작업 트리·인덱스 검사, 승인) 없음 — 실행 계약 § 3 «Git 병합 = 승인 유지» 와 충돌 | 임시 저장소 재현 시도 `sv_driver.py` (main 전진 + 인덱스에 다른 변경) | sandbox 생성 자체가 메모리 admission 으로 보류(`deferred`) → 병합 단계 재현 못 함. 짝 시험(admission 통과 시)은 `main_has_fix` = 임시 저장소 main 에 실제 반영됨을 단언 | 높음(후보) | 병합 전 ROOT `git status --porcelain`·`diff --cached` 비어 있음 확인 · `--no-ff` 대신 ff 실패 = 중단 · 자동(self-healing) 경로는 approval-gate 요청으로 |
| L1 | `.claude/scripts/statusline_context.py:875` `_GATE_MEASURED` | `skip`(변경 코드 없음 = 회귀 시험 안 돎)을 측정 완료로 보고 «신규실패 0» 초록 표시 — 정본 `independent_verifier.py:5141` 은 `skip` 을 `ran` 에서 뺀다 (원칙 9 미측정 ≠ 정상) | 코드 대조 + 실기록 분포 `regression-gate*.json` | `{'pass': 215, 'blocked': 38, 'regression': 35, …, 'skip': 1}` · `_gate_regress_text({"status":"skip"})` → `신규실패 0` | 낮음 | `skip` 은 «해당 없음(시험 안 돎)» 회색 등 별도 표기 |
| L2 | `request-ledger.py:4418` `_MUTATING` | 종료 코드 3 규칙이 `hold-next`·`dispatch-start/beat/end`·`closure-submitted` (상태를 쓰는 명령) 에는 적용 안 됨 → 그 명령이 예외로 죽어도 0 (이번 변경이 고친 결함의 같은 종류 · 집합은 종전부터) | 코드 대조 (`sub.add_parser` 목록 vs `_MUTATING`) | `_MUTATING = {"add","add-batch","complete","out-of-scope","invalid-registration","item","item-add","cx","clear"}` | 낮음 | 쓰기 명령 전부 포함 (호출부 rc 영향은 아래 «결함 아님» 참고) |
| L3 | `supervisor.py:203-212` (R795) | **후보(미재현)** — FAILED goal 의 pending 을 `goal_tasks` 로 골라 cancelled 처리. PK 가 `(goal_id, task_id)` 라 한 task 가 여러 goal 에 걸릴 수 있음 (`agent_registry.py:831 INSERT OR IGNORE`) → 다른 진행 중 goal 의 task 까지 닫을 수 있음 | 운영 DB 읽기 전용 조회 (여러 goal 에 걸린 task 수) | `(0,)` — 실데이터 0건 | 낮음 | `AND task_id NOT IN (다른 비종결 goal 소속)` 조건 |

## 결함 아님으로 확인한 것

- request-ledger 인자 strip: 원장 문장 인자(`desc`·`--evidence`·`--reason`·`--user-approved`)는 앞뒤 공백만 잘리고 안쪽은 그대로 · 멱등 키 `_idempotency_key` 가 원래 `strip().lower()` 정규화라 중복 판정 영향 없음 · `--user-approved` 는 `.strip()` 비어 있음 검사 뒤 `[:300]` 저장이라 의미 변화 없음. 시험 5 passed.
- 종료 코드 3 확대: 훅이 셸로 부르는 원장 명령은 `gate`(stop-request-ledger-gate.sh:20 · stop-six-guards.sh:63)·`compact-brief`(`|| true`) 뿐 → 읽기 명령은 0 유지라 훅 rc 계약 불변. 변경 명령은 훅에서 import 로 호출(ledger_auto_register) → CLI 종료 코드 무관.
- trace `_test_writes_operational`: `ORCH_RUN_CONTEXT=test` 를 설정하는 곳은 `tests/conftest.py:26` 뿐 (운영 훅·설정 0곳) + 보호 DB 경로가 대상 kit DB 와 같을 때만 참 → 운영 맥락에서 켜지지 않음. 게이트 worktree 시험은 DB 경로가 달라 기록 그대로.
- trace `_lines_containing`·`_scan`: 무작위 300회(LF·CRLF·끝 줄바꿈 유무·덩어리 1~17바이트) 단순 split 결과와 **불일치 0**.
- record_call.estimate_cost → 정본 위임: `codex`·`gemini-2-0-flash`·`claude-opus-4-7`·`claude-haiku-4-5` 모두 정본에 행이 있어 None 아님(2.5·0.075·5.0·1.0) → `test-metrics.py` 의 `cost1+cost2+cost3` 합산 깨지지 않음 · None 경로는 종전 `usage_known and not cost_known` 과 같은 기록 방식.
- pricing/official-pricing/sot-drift: `sot-drift-check.py --no-register` → 어긋남 0 · 사본 신선 · rc 0. `usage_cost` 1시간 몫 = 입력×2 (opus-5-5 1M → $8.0) · 토큰 None 은 0 처리.
- independent_verifier `w`·`_fail_context`: 일꾼 id 는 xdist 컨트롤러 보고의 `node.gateway.id`, 직렬은 `main` · 결과 행 읽기 검사(`_read_node_sets`)는 추가 키를 거부하지 않음 · upstream_skip 은 사유 문구만 바꾸고 상태는 불변. 시험 통과.
- own-cleanup·compact-policy 닫힘 집합 = `request-ledger.GATE_PASS_STATUS` 와 같음 (실원장 상태 분포 `completed 398 · verified 243 · deferred 72 · invalid_registration 36 · pending 15 · out_of_scope 6` — 종전 `cancelled`·`superseded` 는 실재 0) · own-cleanup 은 보존 쪽으로만 바뀜(삭제 확대 없음).
- ai-collab-report `cmd_ack @_locked`: 같은 프로세스 중첩은 `_LOCK_DEPTH` 로 통과 · cmd_ack 안에 같은 잠금을 잡는 자식 프로세스 호출 없음 → 교착 없음.
- msys 훅 정상 사례: 따옴표 안 git 글자 제외 · URL·`HEAD:경로`·`/c/…` 인자 제외 · 실제 Git Bash 에서 `git show refs/heads/main:.claude/scripts/lib/pricing.py` → `fatal: ambiguous argument 'refs\heads\main;.claude\scripts\lib\pricing.py'` rc 128 (변환 결함 실재 확인).
- statusline 1시간 캐시 단가·캐시 키 v3: `t1h = min(…, tw)` 로 음수 없음 · 모르는 모델 0.

## 한계

- verify-change 의 실제 worktree 역검증 경로는 실 저장소에 worktree 를 만들게 되어 실행하지 않음 (판정 로직만 함수 단위 재현). 짝 시험도 그 경로를 mock 으로만 시험.
- S2 는 메모리 admission 으로 sandbox 생성이 보류돼 병합 단계 실행 재현 못 함 → 후보.
