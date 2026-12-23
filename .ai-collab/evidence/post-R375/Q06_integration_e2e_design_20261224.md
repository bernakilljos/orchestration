# Q06 (R796) 최종 통합 E2E 설계 — 경계별 장애 주입 (2026-12-24 06:29)

> 설계 초안 = Opus 하위 에이전트(읽기·실행만) · 근거 줄은 메인이 직접 대조: ai-collab-report.py:3244-3258 `_request_done` · request-ledger.py:376 `_atomic_write` · :1640 `BG_MAX_MIN = 90` · test_r796_collab_state_real_kill_20261220.py:18 `_PRE` [확인].
> 요구 원문: post-R375-roadmap.md 123행 «중단·취소·timeout·중복 claim·lease/fencing·checkpoint·재시작·등록 실패/롤백·기존 Agent 호환을 실제 호출 체인에서 · 의도적 단절이 검출되는 역검증» · Q01_Q13_reclass_20261223.md 34행 Q06 ③ «입력 영속→실행→commit→ACK 경계 장애 주입» · R796.md:61·76 «미착수».
> 에이전트 확인 실행: real-kill 3파일 + ed50 = 10 passed 14.17s · RAM 55% (작업본 기준 · 고정 SHA 아님).

## 1. 이미 충족 (계층별 단독)
| 요구 | 기존 시험 |
|---|---|
| 중단·취소 | test_r375_a79d_dispatch_starvation_20261214.py:125·135 · test_supervisor_queue_r375.py:246 |
| timeout | a79d:76 (로그 시각 조작) · test_r796_supervisor_real_kill_20261220.py:37 |
| 중복 claim | a79d:264 (6프로세스 1성공) · test_ed50_two_clone_claim_20261223.py:62 |
| lease/fencing | supervisor_real_kill:37 · a79d:278·341·427 · test_claim_fencing_callers_20261218.py:115 |
| checkpoint·재시작 | test_r303_ledger_safety.py:189 · test_next_actions_persistence.py:776 · collab_state_real_kill:55·82·112 · snapshot_real_kill:40 · test_r375_fifo_ack.py:94 |
| 등록 실패/롤백 | test_r794_manifest_consumer_20261220.py:77·83·89·96 |

빠진 것 = **하나의 흐름**(원장 add → dispatch-start → 작업 커밋 → complete → ack/poll) 안에서 경계마다 죽였다 재시작하는 시험.

## 2. 시나리오 (미충족만)
| # | 경계 × 장애 | 기대 | 역검증 (사본을 끊으면 fail) |
|---|---|---|---|
| S1 | 입력 영속 × kill (add 중 os.replace 직전 os._exit) → 다시 add | 원장 JSON 정상 · 항목 1개 · tmp 미혼입 | _atomic_write 직접 쓰기 사본 / 멱등 키 무력화 |
| S2 | 실행 × kill (A dispatch-start 후 kill → B 시작) | 기한 안 B rc 3 · 기한 뒤 B rc 0 · A 옛 토큰 end 거부 | 세대·토큰 검사 제거 사본 |
| S3 | 실행 × 취소 (dispatch-end cancelled → ack) | claim 해제 · ack rc 2 · inflight 유지 | _request_done 상수 반환 사본 |
| S4 | commit × kill (커밋 뒤 complete 전) → 재시작 | resume 이 «complete 전» 을 가리킴 · ack 기대값 = 아래 발견 사항 | PARTIAL 거부 검사 제거 사본 |
| S5 | complete × kill (교체 직전) → 다시 complete | completed 1회 · 근거 보존 | 직접 쓰기 사본 |
| S6 | ACK × kill (_save_state os.replace 직전) → ack → poll | state.json 원본 보존 · 확정 1회 · poll rc 3 | _save_state 직접 쓰기 사본 |
| S7 | ACK × 중복 (반복 · 동시 2프로세스) | seen 1회 · 두 번째 rc 2 | _locked 제거 사본 [추정: 재현 확률 확인 필요] |

## 3. 발견 사항 (결함 후보 · 소스 수정 안 함)
- `_request_done` (ai-collab-report.py:3248-3255): 원장이 pending 이고 verification 이 비어 있으면 제목에 RID 든 작업 커밋만으로 «처리 완료» → commit 뒤·complete 전에 죽어도 ack 통과 [확인: 코드 · docstring 은 PARTIAL·BLOCKED·FAIL 만 거부한다고 명시 = «커밋 = 증거» 설계 의도로 보임]. S4 는 현재 동작을 고정하고 판정 요청(유형 3 보완 검토).
- 두 작업본 동시 착수 (ed50:73) — 여러 PC 점유 보장은 주장 안 함 (로드맵 3절) · 기록만.

## 4. 새 시험 1개
- `.claude/scripts/tests/test_q06_integration_e2e_20261224.py` (계획표 이름의 날짜만 바꿈) · fixture = test_r325_ai_collab.py `_repo`·`_origin`(로컬 bare) + 임시 CLAUDE_PROJECT_DIR · 장애 주입 = collab_state `_PRE` 방식 · 역검증 = tmp 소스 사본(7be5bcdf 방식) · 시나리오 7 + 역검증 묶음 1.
- 예상 90~150초 [추정] · 네트워크·유료·GPU 없음 · 표적 실행만(이 파일 + r303·a79d·r325·collab_state·fifo_ack).
- 코드 = 게이트 통과 뒤 push.

## 5. [미확인]
- BG_MAX_MIN 환경 변수 조정 가능 여부(지금 상수 90) → S2 는 로그 시각 조작 전제.
- request-ledger.py resume 출력 형식(:4422 · resume_text :1386 본문 미독).
- chain_e2e_driver(기존 Agent 호환)·manifest 등록 실패 흐름 연결 = Q04 ③ 뒤 [미실행].

## 6. 구현 대조 (12-24 06:38 설계 검증)
시험 파일 `.claude/scripts/tests/test_q06_integration_e2e_20261224.py` (미커밋 · 게이트 대상) 8개 시험.
| # | 구현 | 설계와 차이 |
|---|---|---|
| S1 | 등록 교체 직전 kill → 재등록 2번 = 1건 · 역검증(멱등 키 무력화 = 2건) | 없음 |
| S2 | A 시작 뒤 kill → 기한 안 B 거부 · 기한(BG_MAX_MIN 정본)+5분 뒤 B 인수 · A 옛 토큰 end 거부·기록 0 · 역검증(열린 배정 무시 = 중복) | 없음 |
| S3 | 배정 → dispatch-end cancelled → 다른 실행자 즉시 재배정 가능 · PARTIAL 원장 + 커밋 → ack rc 2 · 처리 중 유지 | 처음 판은 배정 취소 단계가 빠짐(이번 검증에서 보완) · 역검증 미구현 |
| S4 | pending 원장 + 커밋 → resume 요약 «상태 pending» + «요청 ID 가 든 커밋» · ack 확정(현재 동작 고정) | 처음 판은 resume 확인이 빠짐(이번 보완) · 역검증 미구현 |
| S5 | 완료 기록 교체 직전 kill → 원장 불변 → 재기록 completed 1회 | 역검증 불가: 저장을 끊어도 직전본(.prev) 복구가 손실을 가려 «끊긴 판 fail» 을 만들 수 없음 |
| S6 | 확정 저장 직전 kill → state.json 불변 → 재 ack 1회 · poll rc 3 · 두 번째 ack rc 2 | 역검증 미구현 |
| S7 | 미구현 | 동시 2프로세스 ack |

### 6.1 추가 (12-24 06:45)

- S7 구현: A 가 state 교체 직전에 멈춘 동안 B 는 잠금 대기 → A rc0 · B rc2 · seen 1건. 역검증 = B 잠금 해제(`cmd_ack.__wrapped__`) → B 먼저 확정 rc0 · A 는 같은 고정 임시 파일 `state.tmp` 경합으로 `ai-collab-report.py:362` FileNotFoundError.
- S3 역검증: 원장 경로를 없는 곳으로 바꾼 판 → PARTIAL 인데 작업 커밋만 보고 확정 rc0.
- S6 역검증: state.json 직접 덮어쓰다 절반에서 죽는 판 → 반쪽 JSON(손상).
- S4 역검증: 2절 25행이 정한 «PARTIAL 거부 검사 제거 사본» 은 S4 판(원장 pending · PARTIAL 없음)에서는 결과가 달라지지 않아 S3 판에서 구현함 (위 «원장 안 보는 판» = PARTIAL 거부 우회). 2절 24행 S3 역검증 «_request_done 상수 반환» 도 따로 추가. S4 자체는 현재 동작 고정 시험이라 결함 후보 판정 뒤 역검증 결정. [정정: 처음 판은 «S4 역검증 정의 안 됨» 이라 적어 2절 25행과 어긋났음 — 설계 검증에서 발견]
- 합계: 새 시험 파일 13 passed · 기존 r325·collab_state 포함 회귀 115 passed (S7 추가 전) · 시험 파일 미커밋(게이트 대기).
