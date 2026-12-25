# USER-PRIORITY-20261215-(승인어) — push 재승인 요구 재발 증거 (c7d184ed · 읽기 전용)

조사 시각 2026-12-15 22:1x KST · 로컬 HEAD 483d1a63 (미게시 bbb996d6·bfe2f383·483d1a63) · 원격 c7d184ed · 코드 수정 없음

## 관측 [확인]
transcript (세션 e5616edc) 사람 입력 (origin.kind=human · isMeta 없음):
- 13:09:17Z «(승인어)» · 13:09:50Z «push해» · 13:10:33Z «(승인어)» · 13:13:01Z «긴급지시문처리해»
- 매번 `git push origin main` → approval_gate_detect 차단 «일반 작업(push)이지만 신뢰 가능한 사용자 지시·bypass 모드가 없어 기존 승인 정책 적용 (R375-68)» → appr-a7900331d64b (waiting_approval · approved_by null)

## 경로 대조 [확인] (.claude/hooks/tool/approval_gate_detect.py · 로컬 = 원격 정본 같은 판)
| 단계 | 함수:행 | 13:09:50 «push해» 재현 결과 |
|---|---|---|
| 일반 push 필수 검증 | routine_checks:1148 | 통과 (head 483d1a63 · branch main) |
| 사람 입력·세션·30분 | trusted_intent:1093~1135 | 통과 (같은 세션 · 5초 전) |
| 행위 단어·부정·질문·실행형 | trusted_intent:1137~1143 | word True · neg False · not_cmd False · act True |
| **대상 명시** | **_intent_scope_ok:1082~1086 (75차 P0)** | **False — 절에 저장소 경로·등록 이름·«이/현재 저장소·여기» 없음** |

재현 스크립트: 판정 함수를 13:09:55Z 기준으로 직접 호출 (`trusted_intent → False` · `_intent_scope_ok('push해') → False`).
최근 허용 기록 (.claude/logs/approval-gate.log): 00:01~00:35 source=bypassPermissions · 18:56 source=user_intent — 이번 세션 모드는 bypass 아님.

## 분류
- 이미 유효한 승인의 중복 요구: **아님** — appr-a7900331d64b 는 승인된 적 없음 (waiting_approval).
- 세션 상태 미반영: **해당** — «(승인어)» 는 코드 경로 0곳 (hooks·scripts grep 0건 · 계약 원문도 «실제 세션 상태 처리 코드 및 로컬 작동 여부는 미검증»).
- 필수 승인 미충족: **해당** — 75차 P0 «명시 대상 필수» 가 대상 없는 «push해» 를 거부. (승인어) 계약 «문맥에서 대상이 확정된 경우 그 의미대로» 와 75차 «절 안에 명시 대상» 이 충돌. 계약상 우선 표식은 «필수 승인 면제 근거 아님» 이므로 현재 동작은 75차 기준으로는 정상, (승인어) 계약 기준으로는 미구현.

## 사용자 조치 (현재 정상 경로)
- 절 안에 대상을 넣은 직접 지시 «이 저장소 push해» / «orchestration_v1 push해» → user_intent 로 허용 (30분)
- 또는 `/approve appr-a7900331d64b`

## 수정 판단 (승인 전 미수행)
문맥 대상 확정을 허용하려면 75차 P0 반례(대상 없는 push 가 다른 저장소 cd 명령에 적용)와 충돌하지 않게 «세션 작업 저장소 = 명령 대상 · 같은 세션 직전 대화에 대상 확정» 조건을 따로 증명해야 함 — 이 절은 증거 요청만이라 수정·Hook 변경 안 함 · 독립 판정 요청.
공식 원문: https://code.claude.com/docs/en/hooks (PreToolUse 입력 transcript_path·session_id · permission_mode) — 설치본 payload 대조는 [미확인].

## 추가 근거 (b0e5a70b 요청 · 22:3x)
- 설치본 = 원격 정본: 로컬 `git hash-object .claude/hooks/tool/approval_gate_detect.py` = **b8fa5161d8a61541717090df9d49894d38098989** (b0e5a70b 가 인용한 원격 blob 과 동일) [확인]
- 사용자 입력 순서 (transcript · 모두 origin.kind=human · 같은 세션): 13:09:17 (승인어) → 13:09:50 push해 → 13:10:33 (승인어) → 13:13 긴급지시문처리해 → 다되면 push해 → 그전꺼는 push해 → (승인어) → push해·(승인어) → push해. 어느 절에도 저장소 경로·이름·«이/현재 저장소·여기» 없음 [확인]
- 승인 대상 지문: appr-a7900331d64b = `git push origin main` · HEAD 483d1a63 · branch main · waiting_approval (옛 appr-d8e709bb0d28 = HEAD bfe2f38 · 대상 바뀌어 withdraw) [확인]
- 마지막 재시도 22:2x (사용자 «push해» 직후 1회) 도 같은 분기 차단 · 그 사이 동일 거부 반복 금지 계약에 따라 재시도 생략 기록(R888·R889) [확인]
- 75차 기존 반례 (tests/test_approval_gate_p0.py): 1132행 `_intent_scope_ok("push 해") is False` «대상 없는 절 = 기존 정책» · 932행 «이 저장소 push 하고» = True · 945행 «AiTokenDash push 해» = False · 963행 «여기 push 해»(세션 밖) = False — 현재 차단은 이 반례 계약 그대로의 결과 [확인]
- 결론: 결함 아님(75차 계약대로) / 계약 충돌 있음((승인어) «문맥 대상 확정» 미구현) · 충돌 해소 방식(예: 같은 세션 대상 확정 문맥 인정)은 75차 반례(다른 저장소 cd·세션 밖)와 함께 독립 판정 필요 — 수정 안 함

## fd12ebf1 보강 대조 (22:2x · 읽기 전용 · 수정 없음)
- 로컬 적용본 blob = `b8fa5161d8a61541717090df9d49894d38098989` (`git hash-object` 실측) = 원격 지적 blob 동일 [확인]
- `_intent_scope_ok` 1082–1086: 같은 저장소면 `toks or named or _CUR_REPO` 만 True — 대상 없는 «push해» False [확인]
- `trusted_intent` 1138–1144: 마지막 절 부정·비명령·행동어 검사 뒤 `return _intent_scope_ok(...)` [확인]
- 실제 차단 기록: `.claude/logs/approval-gate.log:9510` `[2026-12-15_22:22:39] BLOCK: irreversible | task_id=appr-a7900331d64b | cmd=cd /c/pjt/orchestration_v1; git push origin main` [확인]
- 호출 경로: PreToolUse Bash → approval_gate_detect → routine_checks 통과 → trusted_intent False(범위) → 승인 요청 → 차단 [확인]
- 결론 변경 없음: 75차 명시 대상 계약대로 동작 · (승인어) «문맥 대상 확정» 조항 미구현과 충돌 · 수정 승인 전 코드 변경 없음 · 신규 R/key 없음

## e7353c7c·35f5d452 요구 범위 대조 (읽기 전용 · 구현 승인 아님 · 원문 «SOURCE/WEB·호출·반례 검증 전 기술 수정 발행 금지»)
요구: 대화에서 행위·대상이 확정된 정상 작업은 «해/그냥 해/push해» 표현만으로 재입력 요구 X · push 한정 X · 문자열 하드코딩 X · 불명확 대상·범위 변경·고위험·필수 승인/시험은 유지.

| 요구 | 현재 구현 | 차이 |
|---|---|---|
| 문맥으로 대상 확정 | `_intent_scope_ok` 1082–1086 = 지시 **절 안** 경로·이름·«이 저장소» 만 | 세션 저장소(cwd 최상위 = 명령 대상)·직전 대화 대상을 보지 않음 → «push해» 항상 False |
| push 외 행위(개발해·수정해·실행해) | 승인 게이트는 위험 명령만 판정 · 일반 편집·실행은 게이트 없음 | 막는 곳은 push 1곳 [확인: routine_kind 대상 = push] |
| 고위험 보호 유지 | 강제 push·refspec·다른 원격·명령 연결은 `routine_checks` 에서 먼저 차단 | 범위 조건만 완화해도 고위험 보호는 그대로 [확인: 순서 routine_checks → trusted_intent] |

설계 후보(미구현): 같은 저장소(`same`)·일반 push(routine 통과)·같은 세션 사람 입력 30분 이내·절에 다른 저장소 경로/이름 없음 → 대상 = 세션 저장소로 확정. 세션 밖 저장소는 종전대로 명시 필수.
충돌 계약: `test_approval_gate_p0.py:1132` `_intent_scope_ok("push 해") is False` (75차 P0) — 바꾸려면 75차 계약 개정에 대한 독립 판정 필요.
남은 관문: SOURCE(전체 호출 경로·반례) · WEB(공식 PreToolUse 문서 대조) · 독립 판정 · 회귀 게이트. 승인 게이트 파일 수정은 이 세션에서 거부된 적이 있어 우회하지 않음.

## 22:4x 수정안 구현·역검증 (작업 사본만 · 적용 본 미변경)
- 사본: 스크래치 `agd_after.py` (`_intent_scope_ok` 같은 저장소 분기만 · 다른 저장소 «X 저장소/레포/repo» 언급 시 False 유지)
- 사례 9건: 수정 전 6/9 (실패 = «push해»·«push 해»·«그리고 push해») → 수정 후 9/9 · 다른 저장소 이름·다른 브랜치·세션 밖 저장소 무명시 = 계속 거부 [확인]
- 적용 전 남은 것: 75차 계약 시험 `test_approval_gate_p0.py:1132` 기대값 개정(독립 판정) · 공식 PreToolUse 문서 대조 · 회귀 게이트
