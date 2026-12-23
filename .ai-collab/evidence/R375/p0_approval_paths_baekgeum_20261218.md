# 기존 (승인어) P0 — 사용자 승인 의미 정정·전체 승인 경로 대조 (2026-12-18)

- 지시: `.ai-collab/reviews/R375.md` bc65836e «사용자 직접 승인 의미 정정 및 전체 승인 경로 긴급 대조»
- 기준: main 89f826b4 · `approval_gate_detect.py` aec6246a · `approval-gate.py` c96d0e30 · `prompt/user_approval.py` (같은 HEAD)
- 생산 코드 변경 없음 · 자체 조사(구현자) = 독립 판정 아님 · 직전 조사 `p0_publish_cleanup_gate_20261218.md` 에 이어짐

## 1. 등록 Hook (`.claude/settings.json` 실측)

승인과 관련된 진입점은 둘뿐이다 [확인]:
- `UserPromptSubmit` → `prompt-dispatch.py` → `prompt/user_approval.py` (승인 **생산**)
- `PreToolUse` (Edit|Write|Bash|PowerShell|Agent|Yield) → `pre-dispatch-guard.py` → `tool/approval_gate_detect.py` (승인 **요청·소비**)
- 그 밖 `broker.py`·`planner.py`·`tech_discovery.py`·`self_healing.py` 의 approve 는 각자 별도 표(제안·후보)의 상태값이며 위험 명령 실행 승인과 무관 [확인 · 함수 본문 grep]

## 2. 승인 생산자 (사용자 입력 → 승인 상태) [확인]

| # | 경로 | 조건 | (승인어) |
|---|---|---|---|
| P1 | `user_approval.run` `_CMD.fullmatch` | 프롬프트 전체가 `/approve <appr-id>` 한 줄 · 뒤에 글 없음 · AI 예약 문구 아님 | 해당 없음 |
| P2 | `natural_approval_target` | 80자 이하 한 줄 · 삭제 명령형 끝 · 같은 세션 대기 1건 · data_loss · 30분 안 · 말한 대상 = 명령 대상 | 해당 없음 |
| P3 | `trusted_intent` (게이트 안 · 기록 없이 통과) | kind ∈ {push, temp_delete} 만 · 같은 세션 사람 입력 30분 · 행위 단어+실행형 · 대상 명시(75차) | «(승인어)» 는 행위 단어 아님 → False |
| P4 | `trusted_bypass` | `permission_mode == bypassPermissions` · kind ∈ {push, temp_delete} 만 | 무관 |

→ **«(승인어)» 를 승인 의사로 읽는 코드는 0곳** [확인 · hooks·scripts grep: `approval_gate_detect.py:1088` 주석 1건뿐].

## 3. 승인 소비자 (게이트 `_run` 1194~1358) [확인]

1. `detect_risk(cmd)` → 없으면 `_scan_scripts` (실행 스크립트 본문)
2. **1237행: 스크립트 안에서 위험이 나오면(nested) `kind = ""`** → P3·P4 평가 자체를 건너뜀 → bypass 세션에서도, 사용자가 직접 지시해도 /approve 필수
3. kind 있으면 `routine_checks` → P4/P3 → 통과면 기록 없이 실행
4. 범위 지문(`scope_key`: 명령·폴더·스크립트 해시·HEAD·브랜치) 이 같은 «approved» 행 + `human_approval_seen`(이 세션 기록에 사람이 `/approve <id>` 입력) → `consume_approval` 1회
5. 아니면 같은 작업(op) 재사용 안내 또는 새 대기 요청 → 차단
6. 범위를 확정할 수 없는 형태(`_ArtifactRefused`) → **승인 요청조차 만들지 않고 거부**

## 4. 실제 발생 빈도 (이 PC `.claude/logs/approval-gate.log` · 12-11~12-18) [확인]

| 판정 | 건수 | 비고 |
|---|---|---|
| BLOCK (/approve 요구) | 58 | irreversible 24 · data_loss 20 · security 6 · cost 6 · system 2 |
| REFUSED (승인으로도 실행 불가) | 40 | «cd + 상대 경로 스크립트» 28 · «cd + push» 9 · 해시/--all 3 |
| ALLOW-ROUTINE (자동) | 15 | bypassPermissions 14 · user_intent 1 |
| ALLOW-ONCE (/approve 뒤 1회) | 3 | |

이번 세션 실측 오판 1건: 읽기 전용 `grep` 검색어 안의 «approve(» 글자를 «자기 승인 — 승인 함수 직접 호출»(security) 로 차단 (appr-4c3468a98593 · withdraw) — 실행 아닌 언급(R256) 처리에서 이 패턴만 빠져 있음.

## 5. 기존 승인 의미 vs 사용자 최신 요구

| 항목 | 현재 계약 | 사용자 요구 («(승인어)는 무조건 승인») | 차이 |
|---|---|---|---|
| 승인 수단 | `/approve <id>` 정확 입력 · 삭제 자연어(조건부) | «(승인어)» 입력 = 명시 승인 의사 | 미구현 |
| 범위 | 요청 1건 · 범위 지문 · 30분 · 1회 | [미확인] — 유효 범위·기간·철회 미정의 | 판정 필요 |
| 스크립트 안 위험 | bypass·사용자 지시 무시, /approve 만 | 승인 대상 | 1237행 분기 |
| 범위 확정 불가 (REFUSED) | 승인 요청 없음 | 승인으로 풀리기를 기대 [추정] | 안전 계약 충돌 — 명령을 절대 경로·단독 형태로 바꾸는 것이 정상 경로 |

## 6. 최소 보완안 (기술 수정 발행 아님 · 독립 판정 요청)

기존 정본(`approve`·`scope_key`·`human_approval_seen`·`consume_approval`·`scheduled_by_agent`) 재사용 · 새 Hook·새 표 없음.

| # | 보완 | 재사용 | 보호 유지 |
|---|---|---|---|
| S1 | `user_approval.run`: 프롬프트가 «(승인어)» 단독(공백·문장부호 제외) 이면 **이 세션이 만든 30분 안 대기 요청 전부**를 `approve(tid, USER_APPROVER)` | P1 의 `scheduled_by_agent`·세션 필터(P2) | 범위 지문·1회 소비·30분 그대로 · 다른 세션·옛 요청 X · 붙여 넣은 글·AI 예약 문구 X |
| S2 | `human_approval_seen`: 승인 근거로 «/approve <id>» 외에 «(승인어)» 사람 입력(같은 세션·요청 생성 뒤·30분)도 인정 | 기존 transcript 대조 | 승인 기록 위조 차단 그대로 (사람 입력만) |
| S3 | 1237행: nested 위험도 범위 지문에 스크립트 해시가 이미 들어가므로, «(승인어)»·`/approve` 로 승인된 같은 해시면 실행 (현재도 4단계 소비는 가능 — S1·S2 만으로 해결되는지 시험으로 확인) | `scan:` 해시 | 승인 뒤 스크립트가 바뀌면 재승인 |
| S4 | 승인 대기 없이 «(승인어)» 를 먼저 말한 경우: 다음 차단 시 같은 세션 30분 안 «(승인어)» 를 S2 근거로 인정할지 | — | **판정 필요** (선승인 = 범위 미정 → 기본은 인정 안 함) |
| S5 | REFUSED 형태는 승인 대상이 아님 — 차단 안내에 «절대 경로로 다시 실행» 을 먼저 보이고 Claude 가 스스로 형태를 바꿈 | 기존 안내 문구 | 범위 확정 불가 = 실행 안 함 유지 |
| S6 | 4절 grep 오판: 검색 도구 인자 속 «approve(» 를 R256 «실행 아닌 언급» 처리에 포함 | `_mask_search_segment` | 실제 호출(python -c·import) 은 그대로 차단 |

반례 시험(기존 `test_approval_gate_p0.py` 에 추가할 것): 다른 세션의 «(승인어)» · 붙여 넣은 문서 속 «(승인어)» · AI 예약(CronCreate) 문구 «(승인어)» · «(승인어) 하지 마» · 요청 생성 전 입력 · 30분 경과 · 승인 뒤 스크립트 변경 · 승인 뒤 HEAD 변경 · REFUSED 형태 · 전파본(구버전) 판정 차이.

## 7. 외부 근거 (본문 읽음)

- https://code.claude.com/docs/en/hooks (2026-12-18 확인 · 설치 버전 일치 [미확인])
  - 2145행 «When multiple PreToolUse hooks return different decisions, precedence is `deny` > `defer` > `ask` > `allow`.» → kit 게이트의 deny 는 다른 hook·권한 모드로 풀리지 않음 = 사용자 정의 승인은 kit 게이트 안에서만 풀 수 있음
  - 787행 `permission_mode` 공통 입력 (`bypassPermissions` 포함) → P4 의 근거
- https://code.claude.com/docs/en/permissions — 리뷰가 인용 · 이번에 본문 재확인 안 함 [미확인]

## 8. 미확인

- 실제 «(승인어)» 가 막힌 ICMAI 사건 원문(다른 PC) · 사용자가 원하는 승인 유효 범위·기간·철회 방식
- 전파본(ICMAI b8fa5161)에서 S1~S6 동작 — 재전파 전에는 구버전 동작
