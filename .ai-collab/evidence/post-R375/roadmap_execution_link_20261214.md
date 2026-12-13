# P0 ROADMAP-EXECUTION-LINK · R791~R803 실행 연결 (2026-12-14 · aa1fc0d9 지시 대응 · 첫 연결·배정 증거)

## 1. 차단 원인 증명 [확인 · 소스·로컬 상태 대조]
| 단계 | 실제 소스 | 실측 |
|---|---|---|
| poll → 요청 발견 | ai-collab-report.py cmd_poll → state.inflight | 13건 모두 inflight «처리 중» 으로 매 poll 재표시 |
| 원장 연결 | request-ledger 원장 R804~R816 desc 머리 `[R791]`~`[R803]` (12-14 01시대 등록) | 13/13 명시 연결 있음 · 하위 항목 **0개** |
| 실행 큐 | `_open_queue()` 가 `state.requests[<원장 ID>]` 로만 조회 | state.requests 는 `report` 때만 생성 + 원장 ID(R804) 로 찾아서 **명시 연결 협업 ID(R791) 를 영영 못 찾음** |
| runnable | `_candidates(q, rq)` | 큐에 없음 + 항목 0 → 후보 0 → `independent_next`·dispatch 안내에 한 번도 안 나옴 |
| ack | cmd_ack `_request_done` = 작업 커밋·원장 completed | 실행이 없으니 ack 불가 → 처리 중 영구 |
| 번호 충돌 | 로컬 자동 번호 원장 R791·R792·R793 = 사용자 프롬프트(다른 일) | 단순 ID 조회로 고치면 다른 일이 섞임 (실측: 첫 수정에서 R791#1~#12 에 사용자 프롬프트 항목이 섞여 나옴 → 즉시 교정) |

## 2. 보완 (기존 계약 재사용 · 재발행·원장 덮어쓰기 없음)
- `ai-collab-report.py link <ID>…` (신규 하위 명령): 원격 기본 브랜치의 요청 blob 확인 + 원장 명시 연결 정확히 1건 + 열린 하위 항목 ≥ 1 일 때만 `state.requests[<ID>].linked = {ledger_id, blob, items_open, at}` · head_commit 없음(보고·실행 ACK 아님) · 원격 조회 실패 = rc 4 UNKNOWN · 명시 연결 0·2건 이상 = 거부.
- `_open_queue`: 원장 desc 머리 `[ID]` = 협업 ID 로 조회 · 연결된 협업 ID 는 **연결된 원장 항목만** (같은 번호 로컬 원장 R791~R793 제외 · 로컬 이력 보존).
- `_candidates`: 큐 항목 글의 `P<n>` 을 순위로 (명시 연결 과제가 순위 10 에 묻혀 runnable 상위 12 밖으로 밀리던 것).
- 원장 R804~R816 하위 항목 1개씩 `item-add` (완료 기준 = requests/<ID>.md · 의존 순서 GEPA→A-MEM→Memory OS→VLM→VLA→전파 = 선행 표기 · P 없음 = 뒤 순위).
- 시험 `test_roadmap_link_aa1fc0d9_20261214.py` 5건 (연결 매핑·충돌 제외·미연결 제외·P 순위·link 거부/UNKNOWN) + 기존 test_review_queue_r375 36 pass.

## 3. 13/13 연결 결과 (state.json requests.<ID>.linked)
| 협업 ID | 원장 | 원본 blob | 열린 항목 | 연결 시각 |
|---|---|---|---|---|
| R791 | R804 | 256afc7bdae8 | 1 | 2026-12-13T22:48:42+00:00 |
| R792 | R805 | cf3b823f530a | 1 | 2026-12-13T22:48:42+00:00 |
| R793 | R806 | 0ecce0aaa139 | 1 | 2026-12-13T22:48:42+00:00 |
| R794 | R807 | f73cbeab4c4b | 1 | 2026-12-13T22:48:42+00:00 |
| R795 | R808 | 9b747351d1c4 | 1 | 2026-12-13T22:48:42+00:00 |
| R796 | R809 | 9f458bf06b30 | 1 | 2026-12-13T22:48:43+00:00 |
| R797 | R810 | 1819ec966ad1 | 1 | 2026-12-13T22:48:43+00:00 |
| R798 | R811 | 79c7a9845280 | 1 | 2026-12-13T22:48:43+00:00 |
| R799 | R812 | 774dcd82c08f | 1 | 2026-12-13T22:48:43+00:00 |
| R800 | R813 | c8761b5a2293 | 1 | 2026-12-13T22:48:43+00:00 |
| R801 | R814 | 0be05fb6da5a | 1 | 2026-12-13T22:48:43+00:00 |
| R802 | R815 | 78cc21f37b3b | 1 | 2026-12-13T22:48:43+00:00 |
| R803 | R816 | 4ad9c52e5e87 | 1 | 2026-12-13T22:48:43+00:00 |

runnable (연결 후 queue 재계산): `R375@ce4f…, R791#1, R792#1, R375@0faec…, …, R793#1, R794#1, R795#1` — Q01·Q02 가 상위 2·3번째.

## 4. 실제 배정 (dispatch-log · generation token)
| 후보 | start | end | 산출물 |
|---|---|---|---|
| R793#1 (Q03) | 22:50:05Z gen 8294998e9d16 | 22:51:14Z done | monitor·designer 실제 호출 검증 `Q03_monitor_designer_invoke_20261214.md` |
| R791#1 (Q01) | 22:50:47Z gen 9e2a7ade0925 | 22:51:14Z done | MCP·도구 지연 실측 `Q01_mcp_latency_20261214.md` (MCP 호출 0건 = UNKNOWN 유지) |
| R792#1 (Q02) | — | — | 원인 조사 `Q02_pat_copy_root_cause_20261214.md` (전역 gitconfig 백슬래시 경로 → push 마다 PAT 사본 · 크리티컬 보고 · 미수정) |

## 5. 미확인·한계
- 반례: 정상·충돌·미연결·원격 조회 실패는 시험 · 중복 poll·재시작 실측 = 연결이 멱등(같은 값 재실행 «변화 없음»)만 확인, 재시작 뒤 대기 루프 재계산은 구버전 프로세스가 runnable 을 옛 논리로 덮은 사례 1회 관측(재시작으로 해소) [확인].
- 배정 end done = 그 배정 산출물 완료 · 요청 항목 완료 아님 (원장 항목은 열린 채) · 각 요청 reports/<ID>.md 는 아직 없음.
