# R375 7eeb42a1 Decision Replay (Q06/Q13) 최소 구현 증거 (2026-12-18)

## 실측 (읽기)
- 정본 `.claude/scripts/log-decision.py`: `decisions` 테이블(orca.db) 기존 컬럼 id/ts/user_msg/ai_classified/memory_hits/keywords/status. 호출부 `hooks/prompt/user_prompt_auto_planner.py:242-250` (`ld.log(msg, ai, mem_count)`), `hooks/user-prompt-auto-planner.sh:112`, `smoke-test.sh:25`.
- 기존 자산 재사용: 비밀 가림 `lib/redact.py:28 mask` (trace.py:253 `_mask` 와 같은 정본), 지문 방식 `lib/trace.py:343 _fp` (sha256 앞부분)와 동일 규칙. 새 테이블·새 가림 함수 없음.
- 결정 ID = 기존 행 `id` (lastrowid 를 반환값 `decision_id` 로 노출).

## 변경 (log-decision.py 1개 파일)
- `ensure_table`: 선택 컬럼 `replay_json TEXT` 를 ALTER 로 하위 호환 추가 (옛 DB·옛 행 NULL).
- `log(..., replay=None)`: replay 없으면 옛 동작 그대로. 있으면 알려진 필드만(policy_version, env, executor_version, input_fp, rationale, candidates[선택/거절 사유], result_sha, verification_sha, external_side_effect) 마스킹 후 JSON 저장. input_fp(sha256[:16])·env 는 자동 보충. 원문 비밀 저장 금지.
- `replay(id)` + CLI `log-decision.py replay <ID>`: `sqlite3 mode=ro` 읽기 전용, 모델·네트워크·승인·쓰기 없음. verdict = identical / reevaluate(환경 다름) / legacy(옛 형식) / missing / corrupt / unreadable. 비밀 키 필드·문자열 출력 마스킹. 외부 부작용 기록은 note 만(재실행 안 함).
- CLI 선택 옵션 `--replay-json '<json>'` (잘못된 JSON 이면 선택 필드만 생략).

## 시험
- 신규 `tests/test_decision_replay_20261218.py` 6건: 옛 스키마·옛 행 호환 / 동일→환경 변경 재평가 / 누락·손상·읽기불가 / 마스킹(원문 비밀 미저장·api_key 가림) / 읽기 전용(행·mtime·size·journal 불변, 소켓·Popen 차단) / CLI 종료코드. 임시 DB 만 사용.
- 영향 기존 시험 `test_high_risk_points_20261217.py` (decisions 사용): 수정 후 42 passed. 수정 전 실행은 하지 못함(아래 남은 것).

## 남은 것
- 수정 전 기존 시험 실행 미수행(의도: 변경이 하위 호환 추가뿐이라 후 통과로 대체) — [미확인] 수정 전 기준선.
- 호출부(auto-planner hook)가 replay 필드를 채워 넘기지는 않음 — 결과 SHA·후보 기록은 호출부 연결이 후속 과제(Request Ledger/trace 연결은 decision_id 를 trace evidence 로 넘기는 방식 가능).
- hook 관련 기존 시험(test_hooks, test_phase20_v10_safety) 별도 실행 결과는 최종 보고 참조.
