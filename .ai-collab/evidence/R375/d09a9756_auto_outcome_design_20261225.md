# R375@d09a97564bf21ec3 다음 단계 — 경험 재사용 결과 자동 기록 설계 착수 5줄 (2026-12-25 05:4x · 코드 없음)

## 실측 출발점
- 결과 기록 정본 `.claude/state/experience-outcomes.jsonl` = 파일 없음 (운영 0행 · `mark-applied.py --result` 를 부른 적 없음).
- `inject_experience.py` 는 주입 때 `hit_count` 만 올리고 «이 세션에 어떤 경험 id 를 주입했나» 를 남기지 않음 (grep `injected|inject.*log` 0건) → 나중에 결과를 붙일 대상이 없음.
- 그래서 증류 후보(`promote-experience`)와 장기 비용·실패율 동등성이 측정 불가 (d09a9756_latest_env_real_data_20261225.md).

## 착수 전 5줄
1. 완료 조건: 주입된 경험 id 가 세션별로 남고(append-only), 그 세션에서 «같은 해결책 판 지문의 파일을 고친 커밋 + 그 커밋 기준 표적 시험 통과» 가 관측되면 `result=success` 근거(커밋 SHA·시험 nodeid)가 자동 기록 · 실패 관측(같은 파일 되돌림·시험 실패)은 `fail` · 관측 없음은 기록하지 않음(UNKNOWN 유지).
2. 실패 경로: 정상(성공·실패 기록) / 예외(기록 파일 쓰기 실패 = 조용히 넘기지 않고 로그) / 강제 종료(주입 기록만 남고 결과 없음 = UNKNOWN · 다음 실행이 오래된 주입을 결과 없음으로 셈) / 반쯤 쓴 줄(append 한 줄 단위 · 깨진 줄은 읽을 때 건너뜀) / 동시 세션(세션 id 로 분리 · 같은 파일 append 는 줄 단위 원자성).
3. 반례 시험: 주입만 되고 커밋 없음 → 기록 0 · 주입 뒤 다른 파일만 고친 커밋 → success 아님 · 같은 파일 커밋 + 시험 실패 → fail · 만든 세션이 스스로 성공 기록 → 검증완료 등급 아님(기존 계약 `experience_tier`) · 깨진 줄·동시 append.
4. 영향받는 곳: `_common.experience_outcomes`(`_common.py:587-610` · 깨진 줄 무시 · 중복 줄은 그대로 돌려줌. 05:5x 설계 검증 정정: 소비자 3곳이 모두 중복에 영향 없음을 반례 실행으로 확인 — `experience_tier`(`_common.py:699-700` 마지막 결과만) · `promote-experience._judge`(`promote-experience.py:205` 서로 다른 세션 집합) · `save_solution` holdout(`save_solution.py:538` 첫 결과만) · 같은 성공 줄 1개 vs 3개 = 등급·세션 수·첫 결과 동일 → 읽기 쪽 중복 제거는 요구에서 뺌 · 횟수를 세는 새 소비자를 만들 때만 다시 검토) · `inject_experience.py`(주입 기록 추가) · 결과 판정 위치(커밋 훅 `decision_commit_link` 또는 Stop 훅 중 하나 — 결정 필요) · `experience_tier`·`promote-experience` 소비자 · 전파 대상 kit 사본 · 다른 PC(파일은 state 아래 · git 미추적).
5. 이번에 안 하는 것: 코드 작성 · 성공 판정에 AI 판단 사용 · 과거 세션 소급 기록 · 운영 DB 스키마 변경.

## 실패 경로 표 (새로 남기는 상태 2개 · 구현 때 칸마다 반례 시험 연결)

| 상태 | 만드는 시점 | 정상 종료 | 예외 | 강제 종료·정전 | 다음 실행이 보는 것 | 반례 시험(구현 때) |
|---|---|---|---|---|---|---|
| 주입 기록 `experience-injections.jsonl` (세션 id · 경험 id · 지문 · 시각 · append 한 줄) | 주입 문구를 돌려주기 직전 | 그대로 남음(append-only) | 쓰기 실패 = 주입은 계속 · 로그에 실패 사유 · 결과 판정은 그 세션 UNKNOWN | 마지막 줄이 반쯤 남을 수 있음 | 깨진 줄 건너뜀 · 결과 없는 오래된 주입 = UNKNOWN 으로 셈 | 반쯤 쓴 마지막 줄 · 쓰기 권한 없음 |
| 결과 기록 `experience-outcomes.jsonl` (기존 정본 · 같은 형식) | 판정 시점(커밋 또는 Stop — 결정 필요)에 근거가 관측될 때만 | 한 줄 추가 | 근거 조회 실패(git·시험 기록) = 기록하지 않음(UNKNOWN) · 거짓 success 금지 | 반쯤 쓴 줄 | 깨진 줄 건너뜀 · 중복 줄은 남지만 현재 소비자 3곳 결과 불변(05:5x 반례 실행 확인) · 쓰는 쪽은 같은 (세션·경험·커밋) 이미 있으면 다시 쓰지 않음 | 중복 판정 2회 = 줄 1개 · 반쯤 쓴 줄 · 근거 조회 실패 |

- 결과 파일은 append 한 줄 단위라 «임시 이름 → 이름 바꾸기» 대신 «한 줄 완성 쓰기 + 읽을 때 깨진 줄 무시» 를 계약으로 둔다 (기존 experience-outcomes 와 같은 방식 · 표식 파일 없음).

## 결정 (05:5x · 크리티컬 5 아님 → 기본값으로 정하고 보고에 1줄 · execution-contract § 2)
- 판정 위치 = **커밋 시점** (`decision_commit_link` 계열 · 근거 SHA 가 확정되는 유일한 시점 · Stop 은 세션이 커밋 없이 끝나면 근거가 없고 강제 종료 때 아예 안 돎). 시험 통과 근거는 같은 커밋 트리의 게이트 결과(`regression-gate.<tree12>.json`)가 있을 때만 붙이고, 없으면 기록하지 않음(UNKNOWN).
- 등급 = **이미 기존 계약이 정함 · 결정 불필요**: `experience_tier`(`_common.py:686-690`) 가 «다른 Claude 세션의 성공 기록도 자기 보고라 단독으로는 검증완료가 아니다 (→ evidence)» · verified 는 독립 검토자 승인(`review_approvals`) 연결 때만. 자동 기록은 evidence 근거로만 쓰이고 이 계약을 바꾸지 않음.
## 독립 검토 결과 (05:5x · Opus · 요구 원문 + 코드 경로만 받음) = **불합격 · 착수 안 함**
- P0 D1 승인 우회: 자동 success 근거가 커밋 SHA 1개면 그 커밋이 다른 key 로 승인된 것만으로 `verified` (`_common.py:667-677` · 검토자 python -c 실행 재현 [확인 · 검토자 실행]).
- P0 D2: 관련 없는 게이트 실패·다른 세션 되돌림 fail 1줄이 독립 승인 경험을 `candidate` 로 끌어내림 (`_common.py:699-701`).
- P1: 만든 세션 자기 기록이 반복 세션 수에 들어감(`promote-experience.py:205` origin_session 미제외) · 주입≠사용(프롬프트당 3건 · 시간 창 없음) · 공유 인덱스로 남의 스테이징이 섞임 · `decision_commit_link.py:108-114` 300초 HEAD 추정이 남의 커밋을 오인 · Bash 밖 커밋·amend·rebase 누락 · 게이트 pass ≠ 표적 시험 통과(skip·preexisting 포함) · 출처 칸 없으면 holdout 첫 결과 의미 변질.
- P2: 근거 문자열 형식 미정(nodeid 속 hex 가 SHA 로 잡힘) · 훅 시간 예산 · Windows 동시 append 원자성 [미확인] · 순서 기준 둘 · env 누락.
- 빠진 요구: 동일작업 비용(토큰·시간·재작업) · 검출력(주입 vs 대조) · shadow 동등성·롤백 · 버전·권한 무효화 · 장기 실패율 분모·시간 창 정의.
- **수정 방향 (다음 5줄 초안 · 재검토 필요)**: 자동 결과를 기존 `experience-outcomes.jsonl` 에 섞지 않는다 — 별도 shadow 파일 · `source=auto` · 등급(`experience_tier`)·승인 연결·증류·holdout 소비자 3곳 모두 읽지 않음(기존 계약 불변) · 용도 = 주입 vs 미주입 대조의 비용·검출력·실패율 측정 전용 · 판정 단위 = 게이트 결과의 nodeid 확인 가능 여부 먼저 실측(검토자 [미확인]) · 커밋 주인 판정은 «이 세션이 Edit/Write 한 파일 ∩ 커밋 파일» 로 (공유 인덱스 대응).
- 실측(05:5x · 검토자 [미확인] 해소): `regression-gate.87fd984e06b1.json` 의 `tests` = 시험 폴더 2개(파일·nodeid 아님) · `failures`·`new_failures` = 실패 nodeid 만 · 통과 nodeid 기록 없음 → «표적 시험 nodeid 통과» 는 게이트 결과만으로 증명 불가 (전체 실행이면 «실패 목록에 없음» 으로만 추정 = [추정] 등급) · 재설계는 nodeid 통과 근거를 따로 남기거나 판정 단위를 «게이트 새 실패 0» 으로 낮춰 명시해야 함.
- 구현 보류 사유 = 설계 불합격 · 재설계 5줄 재검토 뒤 착수.

## 재설계 착수 전 5줄 (2차 · 05:5x · 재검토 대기 · 코드 없음)
1. 완료 조건: 새 파일 `.claude/state/experience-shadow.jsonl` 에만 기록(주입 기록 + 커밋 관측) · 기존 `experience-outcomes.jsonl`·`experience_tier`·`experience_approval`·`promote-experience`·`save_solution` holdout 은 이 파일을 읽지 않음(grep 0 · 기존 계약 시험 5파일 전후 동일) · 집계 명령 1개가 «주입 묶음 vs 미주입 대조 묶음» 의 커밋 수·되돌림 수·게이트 새 실패 수·소요 시간을 같은 시간 창(기본 7일 · 환경 변수)으로 출력 · 근거 부족 칸 = UNKNOWN.
2. 실패 경로: 정상 / 예외(쓰기 실패 = 로그 · 주입 계속) / 강제 종료(관측 없음 = 그 커밋 «관측 누락» 으로 셈 · 분모 보정용 누락 수 출력) / 반쯤 쓴 줄(읽을 때 무시 · 무시 수 출력) / 동시 실행(세션 id 별 줄 · 순서는 ts 로만 · 파일 순서 안 씀).
3. 반례 시험: shadow 에 success 꼴 줄 100개를 넣어도 `experience_tier`·승인 연결·증류·holdout 결과 불변 (D1·D2·D3·D9 를 구조로 차단) · 남의 스테이징 파일만 든 커밋 = 이 세션 관측 아님(D5) · 300초 추정 SHA 는 쓰지 않음 — 출력에서 SHA 못 읽으면 «관측 누락»(D6) · 시간 창 밖 주입 = 대조 묶음(D4) · 반쯤 쓴 줄 · 근거에 hex 섞인 nodeid(D10 · 이 파일은 승인 대조 안 하므로 무관 확인).
4. 영향받는 곳: `inject_experience.py`(주입 줄 쓰기 · 훅 시간 예산 안 · 한 줄 append 만) · `decision_commit_link.py`(커밋 관측 줄 · 출력의 SHA 만 · git 추가 호출 1회 = 커밋 파일 목록) · 새 집계 명령은 기존 `promote-experience.py` 하위 명령으로(새 스크립트 X) · 정리 정책 `cleanup-pollution`·retention 확인 · 전파 대상은 kit 사본 동일.
| 상태 | 만드는 시점 | 정상 종료 | 예외 | 강제 종료·정전 | 다음 실행이 보는 것 | 반례 시험 |
|---|---|---|---|---|---|---|
| `experience-shadow.jsonl` (kind=inject·commit · 세션 id · 경험 id · SHA · 파일 목록 · ts) | 주입 직전 · 커밋 출력에서 SHA 를 읽은 직후 | 한 줄 append · 남음 | 쓰기 실패 = 훅 로그에 사유 · 주입·커밋 계속 · 집계에 «쓰기 실패 n» | 반쯤 쓴 마지막 줄 · 커밋 관측 줄 없음 | 깨진 줄 무시+수 출력 · 관측 없는 커밋 = 누락 수 · 보존 기간 지난 줄은 집계 창 밖(정리 규칙 = retention 확인 뒤 결정) | 반쯤 쓴 줄 · 권한 없음 · 관측 누락 · 소비자 3곳 불변 |

5. 이번에 안 하는 것: 등급·승격에 shadow 반영(사용자·검토자 결정 뒤) · AI 판단 · 소급 · Bash 밖 커밋 관측(D7 = 누락 수로만 표시) · 표적 nodeid 통과 증명(게이트 결과에 없음 · 별도 과제).

## 2차 독립 검토 (06:0x · 같은 Opus 검토자) = **불합격**
- 통과: shadow 분리로 1차 D1·D2·D3·D9 는 구조로 막힘 (소비자 4곳 모두 파일 이름 직접 지정 · glob 소비자 0 · 반례 «shadow 에 success 100줄 → 결과 불변» 시험은 필수 유지).
- P0 E1: 커밋 주인 판정에 쓸 편집 기록 종류가 없음(kind=inject·commit 뿐). P1: 서브에이전트·worktree 편집 경로 불일치 · Bash 로 쓴 파일 누락 · 두 세션 같은 파일·인계 시 둘 다 주인 · 누락 커밋 수를 셀 방법 없음(git log 대조 필요) · 잠금 없는 append 동시 손실(정본 `_DispatchLock` 재사용 필요 · test_dispatch_append_locked_20261223). P2: env·버전·판 지문 칸 · 보존 기간 · amend·rebase.
- **근본 한계 (결정 필요 · 코드로 못 풂)**: 원래 요구 «동일작업 비용·검출력 비교» 는 주입 여부가 프롬프트 낱말 일치로 정해져(`inject_experience.py:77,86`) 주입 묶음과 미주입 묶음이 처음부터 다른 작업 → 관측 집계로는 «동일작업» 성립 불가. 성립시키려면 일부 프롬프트에서 주입을 일부러 빼는 무작위 배정(A/B)이 필요 = 사용자에게 보이는 동작 변경 → 사용자·검토자 결정 사항. 동등성 허용 폭·최소 표본도 같이 정해야 함.
- 판단: 결정 없이 관측 shadow 만 구현하면 요구를 못 채운 채 새 상태 파일만 늘어남(변경 예산·엔트로피) → **구현 보류** · d09a9756 잔여 = «동일작업 비교는 배정 결정 전 측정 불가» 로 정직 보고 대상.

- (옛) 남은 절차: 이 5줄 독립 검토 1회(Opus · 원문 요구 + 코드 경로만) → 반례 시험 먼저 작성(실패 확인) → 구현 → 기존 계약 시험(`experience_tier`·`inject_experience` 사용 시험 5파일) 전후 실행.
