# ChatGPT(검토자) 설계 독립 감사 — R375 (2026-12-22 · 읽기 전용)

- 범위: `.ai-collab/reviews/R375.md`(4,988줄) · `.ai-collab/requests/R375.md`(350줄) 의 주요 설계 결정 7가지 + 실제 구현·운영 기록 대조
- 코드 변경 없음 · 시험 실행 없음(게이트 진행 중) · 외부 전송 = 공개 URL 조회만 (비공개 코드·경로·이름 전송 0)
- 표기: [확인] 직접 관측 · [추정] 근거 있는 가설 · [미확인] 확인 못 함

## 0. 실측 기반 (최근 게이트 40회 · `.claude/state/regression-gate.*.json` 수정 시각 순)

| 항목 | 값 | 표기 |
|---|---|---|
| 판정 | pass 27 · regression 6 · blocked 5 · preexisting 2 | [확인] |
| 전체 회귀(full) 로 승격 | 25/40 (62.5%) · 중앙값 37.2분 · 합계 15.9시간 | [확인] |
| 표적만 | 15/40 · 중앙값 6.0분 | [확인] |
| full 승격 사유 | «공통 모듈 request-ledger.py 를 36~40개 파일이 참조» · «tool-dispatch.py 18~19개» · «repair_sandbox.py 29개» · «independent_verifier.py 21~22개» · «계약 파일 변경» · «conftest.py 공통 실행 기반» | [확인] |
| 영향 시험 먼저 단계 규모 | a345361e: «영향 시험 먼저 2 failed, 1802 passed … 22:42» — 표적 단계가 이미 전체의 대부분 | [확인] |
| 결과 재사용 | 40/40 `reuse_shadow.mode=off` · 직전 tree 가 매번 다름(prev_tree ≠ 현재) | [확인] |
| blocked 5건 | 모두 `full_only_failures`(전체/부하 조건에서만 실패) — 예: test_phase17_ops_fixes 의 `winerror_1455`(페이지 파일 부족) 루프 시험 2건 | [확인] |
| Stop 반복 해제 로그 | `.claude/logs/stop-gate-loop.log` 226줄 중 «반복 해제» 164건 · 같은 후보 묶음(R375@ce4fcf09… 등 4키)이 7·5·4회 반복 | [확인] |
| 요청 원장 | `request-ledger.json` 979KB · 730건 (completed 388 · verified 215 · deferred 72 · invalid_registration 36 · pending 13 · out_of_scope 6) | [확인] |

## 1. 설계별 판정표

| # | 설계 (지시 원문 줄) | 외부 근거 (URL · 인용 · 확인 2026-12-22) | 우리 구현 | 실측 증거 | 판정 | 최소 수정 제안 |
|---|---|---|---|---|---|---|
| a1 | 영향 선택 + 공통 모듈이면 전체 회귀 (reviews 2597 «7계층 실제 실행 연결» · 2510) | pytest-testmon https://testmon.org/ — «records which code each test executes (with Coverage.py)… deselects the tests whose code has not changed» · «first run: all tests» 만 전체 | `independent_verifier.py:355` `_FANOUT_FULL = 8` · `:852-853` 참조 파일 8개↑ 이면 full · `:808` `_FULL_ALWAYS` | 25/40 full · 15.9h · 허브 모듈(원장 40개 참조)은 어떤 한 줄 수정도 항상 full | **결함(비용>효과)** — 이름 참조 개수는 «영향받는 시험 수» 가 아니라 «유명도». 허브 파일은 매번 full 이 되어 영향 선택이 무력화 [확인] | full 승격 조건을 «참조 파일 수» 대신 «선택된 시험 nodeid 비율 ≥ X%» 로 (이미 계산되는 why 집합 재사용) · 장기: 커버리지 기반 시험-코드 맵(testmon 방식) 을 shadow 로 먼저 비교 |
| a2 | 재사용 OFF / force_full / NO_REUSE (reviews 538 · 2636 · 2657) | Bazel test encyclopedia https://bazel.build/reference/test-encyclopedia — `external` 태그 = «disable test caching» (= 기본은 입력 동일 시 캐시) | `independent_verifier.py:5133-5139` 6시간·통과 결과만 tree 단위 재사용 · `:4986,5051` reuse_mode off | 40/40 off · 직전 tree 가 매번 달라 tree 단위 재사용은 켜도 적중 ≈0 [확인] | **과잉** — tree 전체 지문 단위 재사용은 원리상 적중이 없음. 끄는 결정 자체는 안전하나 지시서가 이 기능 계측·반례에 반복 비용을 요구(2636·2657) | tree 단위 재사용 계측 과제 종료(효과 0 기록) · 재사용이 필요하면 «시험 파일 단위 + 그 파일 의존 입력 해시» 로만 |
| a3 | 7200초 단일 상한 (reviews 2566-2573 USER-URGENT GATE-C-7200) | Bazel 동일 문서 — «A "large" test with no explicit timeout setting will be allotted 900 seconds» (시험 크기별 개별 제한) | `sandbox-policy.json:164-167` base=max=7200 · `repair_sandbox.py:406` | full 최장 ≈76분 < 120분 · 시간 초과 blocked 0/40 [확인] | **타당(사용자 결정)** — 다만 전체 상한만 있고 시험별 제한이 없어 한 시험이 멈추면 120분 소진 [추정] | 상한 유지(사용자 결정) · 시험 개별 제한은 제안만 (2027-01-15 재산정 시점에 함께) |
| b | 동적 일꾼 수 CPU 80% · commit/물리 메모리 admission · 개발 예약 lane (reviews 654 · 2163-2195) | Fowler https://martinfowler.com/articles/nonDeterminism.html — 부하·순서 의존 실패는 «keep them in a different test suite» | `sandbox-policy.json:11,22,26,44,56` · `_pytest_chunked` | blocked 5건 = 부하 조건 실패 · winerror_1455(commit 한도) 실제 발생 → commit 지표를 본다는 설계 방향은 맞음 [확인] | **타당** (commit·물리 분리는 Windows 실측과 일치) · 단 CPU 95→80 왕복은 실패 원인(시간 민감 시험)을 자원으로 덮은 것 [추정] | 시간 민감 시험을 이미 있는 «직렬 격리» 묶음으로 고정하고 일꾼 수 튜닝 반복 중단 |
| c | 요청 원장 + Stop 게이트 «독립 작업 계속» + 3회 반복 해제 (rules execution-contract § 2 · reviews 2499 «3회 반복 종료는 이미 하고있으니까») | Claude Code hooks https://code.claude.com/docs/en/hooks.md — «Check this value [stop_hook_active]… to avoid blocking on a condition that will never resolve» · «8-consecutive-continuation cap… resets each time Claude calls a tool» · `background_tasks` 로 «session is done» vs «paused» 구분 | `request-ledger.py:1547` `GATE_LOOP_MAX = 3` · `:1589-1625` · `:3057 independent_next` · `:3487` | 반복 해제 164건 · 같은 4키 묶음 반복 제안 · 원장 979KB/730건을 매 Stop 마다 읽음 · stop-gate-slow.log 1,371줄 [확인] | **결함(부분)** — 루프 차단은 공식 권고와 일치(타당). 결함은 «다음 작업 후보» 가 착수 불가 키(대형·외부 차단·검토 대기)를 반복 제안 → 해제 164회 = 토큰 소모 [확인] | `independent_next` 후보에서 이미 같은 세션에서 반복 해제된 키는 제외(기존 `released` 상태 재사용) · 원장 completed/verified 603건은 보관 파일로 분리 읽기 |
| d | 독립 Judge 종결 (Claude 자기 종결 금지 · verdict 다종) (reviews 3 · 48 · 65) | (구현자≠검증자 원칙: Fowler 동일 문서 + 사내 operating-principles § 7) — 외부 사례상 표준적 분리 | `independent_verifier.py` · reviews verdict 필드 | 열린 key 121 · 종결 116 (view R375) · 미등록 지시 줄 278 [확인] | **타당하나 처리량 결함** — 종결 대기가 개발보다 길어짐 [추정: 열린 121키 대비 검토 회전 계측 없음 = 미측정] | 검토 대기 시간(요청→verdict) 을 원장에 기록해 미측정 해소 · 같은 SHA 증거 일괄 검토 |
| e | 전파 manifest · staged 원자 활성화 · journal (reviews 3242 · 1227 · requests 4b7ec129) | (원자 교체 = 같은 볼륨 rename 원칙 · GitOps 선언형) [미확인: 본문 조회 안 함] | merge journal · `next-actions` (reviews 1227) | 전파는 사용자 결정으로 R375 뒤로 보류 (memory) → 운영 실측 없음 | **근거 부족(미측정)** — 설계 방향은 표준적이나 실운영 기록 0 | 보류 해제 후 1회 전파 때 journal 재생 반례 1건만 실측 |
| f1 | 증거 zlib 압축 수준 (reviews 3765 · 3794) | zlib 수준 차이는 압축률보다 CPU (사내 벤치) | IV 1055-1113 (지시 기준) | `zlib_level_bench_20261222.md`: level 6 vs 9 크기 차 0.02% · 게이트당 ≈51ms 절감 = 37분 대비 0.003% [확인] | **과잉** — 게이트 임계 경로 아님. 조사 지시 자체가 비용>효과 | 현행 유지 · 이 과제 종결 |
| f2 | nodeid planned=executed 집합 일치 (reviews 654-700 · 3210 · 4370) | GitLab https://docs.gitlab.com/development/testing_guide/unhealthy_tests/ — 순서 의존은 «scripts/rspec_bisect_flaky… print the minimal reproduction» 로 격리 | `independent_verifier.py:3891` planned/executed · stages `planned_ids/executed_ids/missing_ids` | gate19 planned=executed 3909 일치 · 그러나 15/40 은 reuse_shadow «nodeid 결과 집합 불완전» [확인] | **타당** (누락·조기 종료를 PASS 로 오인하는 것 방지 · timeout 이 pass 로 보이던 결함(reviews 2573) 직접 대응) | 유지 |
| g | 승인어 비밀 유지 · sha256 대조 (reviews 4897 · 4937 · rules approval-gate) | OWASP https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html — «Fast hashing algorithms such as SHA‑256 are not suitable… they allow attackers to perform large numbers of guesses quickly» · 소금(salt) 필수 | `.claude/hooks/prompt/user_approval.py:146` 기본 해시가 **소스에 고정**(무염 sha256) · `:152-165` · fail-closed 보완은 반영됨 | 짧은 낱말 + 무염 sha256 + 저장소 공개 → 사전 대입으로 복원 가능 [추정: 시도 안 함] | **결함(경미)** — «비밀 유지» 주장은 성립 안 함. 다만 승인 효력은 사용자 직접 입력에만 있어 실제 권한 우회는 아님 [추정] | 기본값을 소스에서 제거(파일·환경변수 없으면 승인어 없음) 또는 salt+scrypt(hashlib.scrypt 표준 라이브러리) · 사용자 교체 절차는 그대로 |
| h | 시간 민감·순서 의존 실패 처리 (게이트 blocked 판정) | Fowler: «Place any non-deterministic test in a quarantined area. (But fix quarantined tests quickly.)» · Google Testing Blog 2016 댓글 «rerun… only used for tests that are marked as flaky» | `full_only_failures` → blocked | 5/40 blocked 가 모두 부하·순서 의존 · 같은 계열(phase17 loop) 반복 [확인] | **결함(운영 비용)** — 격리(quarantine) 목록이 없어 같은 불안정 시험이 매번 게이트 전체를 막음 | 기존 «시간 민감 직렬 격리» 묶음에 nodeid 고정 등록 + 원인 수정 기한 기록 (새 기능 X · 기존 목록 확장) |

## 2. 상위 5 수정 (영향 × 쉬움)

| 순위 | 수정 | 영향 | 쉬움 | 근거 |
|---|---|---|---|---|
| 1 | full 승격 기준을 «참조 파일 8개↑» → «선택 nodeid 비율» 로 (a1) | 최대 — full 25/40·15.9h 의 주 원인 | 중 (`independent_verifier.py:852` 한 분기 · 기존 why 집합 재사용) | [확인] 승격 사유 대부분이 허브 모듈 |
| 2 | Stop 후보에서 이 세션에 반복 해제된 키 제외 (c) | 높음 — 해제 164건·토큰 | 쉬움 (`released` 상태 이미 저장됨) | [확인] loop log |
| 3 | 부하·순서 의존 시험 격리 목록 고정 (h·b) | 높음 — blocked 5/40 | 쉬움 (기존 직렬 격리 묶음) | [확인] full_only_failures |
| 4 | 과잉 조사 과제 종결: tree 단위 재사용 계측(a2) · zlib 수준(f1) · CPU 목표 재튜닝 | 중 — 지시·검토 왕복 감소 | 매우 쉬움 (기록만) | [확인] 적중 0 · 0.003% |
| 5 | 승인어 기본 해시 소스 제거 또는 scrypt+salt (g) | 중(보안 주장 정정) | 쉬움 (`user_approval.py:146-160`) | OWASP |

## 3. 미확인·한계
- 국내 사례(토스·우아한형제들·카카오·LINE·NAVER D2): 검색으로 «변경 영향 시험 선택/불안정 시험 격리» 공식 글을 찾지 못함 [미확인] (토스는 CircleCI 병렬·캐시 사례만: https://circleci.com/case-studies/toss — 본문 미조회).
- Windows commit charge 공식 정의 문서 본문은 확인 못 함 [미확인] — 판정 b 는 운영 기록(winerror_1455) 근거.
- 전파(e) 는 운영 기록이 없어 판정 보류.
- YouTube·Instagram 자료는 검증 가능한 1차 출처가 아니어서 사용하지 않음.
