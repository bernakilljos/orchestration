# R375 e108e6c0 — 승인 비밀 문구 출력 금지 (2026-12-22)

승인어 값은 이 문서에도 없다. 위치·건수만 적는다.

## 1 확인 — 승인어 원문이 있던 곳 (해시 대조로 전수 · 값 미출력)

| 위치 | 건수 | 사용자에게 보이나 | 조치 |
|---|---|---|---|
| `.claude/hooks/prompt/user_approval.py` 상수 `APPROVAL_WORD` | 1 | 소스 | 삭제 → sha256 상수 `_DEFAULT_WORD_SHA256` |
| 같은 파일 안내 문구 161·163·169행 (`«{APPROVAL_WORD}»`) — 목록 오류·대기 없음·승인 기록/일부 실패 | 3 | **예 (UserPromptSubmit 안내)** | «승인어» 로 대체 |
| `.claude/hooks/tool/approval_gate_detect.py` 1145행 주석 | 1 | 소스 | 대체 |
| `.claude/rules/approval-gate-rules.md` (매 세션 자동 로드) | 2 | 지시문 | 대체 + 비밀 유지 규칙 추가 |
| `guide.txt` | 3 | 사람용 안내 | 대체 |
| 시험 3파일 (`test_approval_gate_p0` 문자열 조립·`test_0b0df31f`·`test_paste_origin`) | 3 | 소스 | 합성 승인어 + `ORCH_APPROVAL_WORD_SHA256` |
| `.claude/commands/approve.md`·`approvals.md`·skills·plugins·setup·agents·docs·메모리 | 0 | — | 없음 [확인] |
| `.ai-collab/reports`·`reviews`·evidence (감사 이력) | 있음 | 이력 | **수정 안 함** (감사 이력 보존 원칙) — 아래 교체 안내 |

## 2 수정 (최소 · 승인 정책 불변)

- 판정 `is_approval_word`: 앞뒤 공백·마침 부호를 뗀 글의 sha256 을 `hmac.compare_digest` 로 대조. 글 전체 일치·여러 줄 거부·세션·30분·1회 소비·범위 지문·AI 예약 문구 거부는 그대로.
- 교체(사용자만): `python .claude/hooks/prompt/user_approval.py set-word` — getpass(입력 안 보임) 2회 · 해시만 `.claude/state/approval-word.sha256`(git 제외) · 값 출력 없음. 또는 `ORCH_APPROVAL_WORD_SHA256`(64 hex).
- 덮어쓰기 형식이 틀리면 어떤 글도 승인어로 보지 않음 (fail closed).
- 새 승인·권한 추가 없음 · `/approve <id>` 계약 그대로.

## 3 시험

| 시험 | 결과 |
|---|---|
| `test_r375_approval_word_hash_20261222.py` 10 (정상·처리 실패·대기 없음·목록 오류 4 경로 누출 0 · 판정 형태 불변 · 형식 오류 fail closed · 로컬 교체 · set-word 해시만 · 문서 무원문) | 수정 후 10 passed · **수정 전 판 10 failed** |
| 기존 계약 `test_0b0df31f`(66) · `test_paste_origin`(16) · `test_approval_gate_p0`(bg·approval 묶음) | 합계 356 passed |
| 역검증 `test_b_reverse_substring…` | 새 구현 기준 변형(전체 일치 → 낱말 검색)으로 갱신 · 변형 판은 섞인 글 승인 / 정본은 거부 |
| 누출 검사 방식 | 실제 값을 시험에 두지 않고 출력의 모든 부분 문자열 해시 ≠ 기본 해시 |

## 4 남은 것

- 승인어는 git 이력·감사 보고에 이미 있다 → 사용자가 `set-word` 로 교체하는 것이 안전 (Claude 는 값을 알 필요·출력할 일 없음).
- 전체 회귀 = gate104.
