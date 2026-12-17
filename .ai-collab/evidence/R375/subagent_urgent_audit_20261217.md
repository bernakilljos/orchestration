# 서브에이전트 인수인계 — 긴급 지시/호출 경로 감사

- 에이전트: `urgent_audit`, 추가 현재 목록 확인 `urgent_inventory_current`
- 현재 staged tree: `90f495af6e3e217f123ddd9dde4bac10d660389e`; HEAD `83d7de0dacbc5141e8545607bc4d6918d0fbeed6`

## 확인된 사실

- 저장소 리뷰에는 긴급 후속 절이 다수 있으며, R824 재착수 요구는 `.ai-collab/reviews/R375.md:2868-2875` 및 `:2886`에 있다. 주요 요구는 기존 범위에서 7단계 실행/동적 계획, 실제 P/E/R nodeid 증거, same-condition 비교, 재사용 OFF 및 기존 보안·7200초 계약 보존이다.
- 지정된 `e72bb798`/동적 엔지니어링 및 `db44e461`/R824 verified reuse 요구는 기존 리뷰 본문에 합쳐져 있고(긴급 R375 리뷰 대략 `:2631+`, `:2772-2773`, `:2868+`), 신규 번호/엔진 추가 근거가 아니다. 신규 지시 탐색 결과 기존 R375 리뷰에 등록된 후속 요청도 여전히 남아 있다. 이 보고서는 모든 요청의 완료 판정이 아니다.
- 호출 중심은 `.claude/scripts/lib/independent_verifier.py`: CLI 진입 `:5020` → `regression_gate()` `:4036` → `_pytest_failures()`/`_pytest_run()` 및 `_targeted_then_full()` 경로 `:2763, :2854, :3136` → nodeid 증거 집계와 `regression_stages()` `:3739`. 실제 전달/결과 완전성은 stage JSON과 subprocess 결과로 증명해야 한다. 함수 존재 자체는 운영 연결이나 합격 증거가 아니다.
- 과거 `urgent_audit`의 T00 조사에서는 `.claude/scripts/lib/contract_tests.py`, `.claude/scripts/tests/conftest.py`, `test_contract_tests_nodeid_20261216.py`가 확인됐다. 수집기는 `independent_verifier._BATCH_PLUGIN` 재사용, 세션/run별 `.claude/state/contract-tests/runs/<session>-<uuid>.json`, 게이트 환경변수가 없는 외부 pytest에만 연결하는 계약이었다. 기존 표적/계약 시험 통과는 보고됐지만 그 시점의 최종 gate/push는 UNKNOWN이었다.
- 해당 파일의 현재 HEAD blob SHA: `contract_tests.py` `2c71e11256468d716d4782bfd596f82cceba7fb4`; `conftest.py` `c161728d100cee59fd37248037a97308fd6fa5c7`; `test_contract_tests_nodeid_20261216.py` `864b6195ac974ddce66120ec2118ac9bbab11876`. 호출 연결 근거는 `conftest.py:92`에서 `ORCA_BATCH_OUTCOMES`가 설정된 경우 건너뛰고, `:112`에서 `iv._BATCH_PLUGIN` 기록 plugin을 쓴 뒤 `:177`에서 환경 변수를 정리하는 부분이며, `contract_tests.py:152` `record_bash()` → `:211` `pending()`가 증거 판정 경로다. 테스트 호출 예는 `test_contract_tests_nodeid_20261216.py:48-56,115-132,189-203,227-233`이다.
- 이전 원격 main 스냅샷 해시(조사 당시): `R375.md c41074dd05af189b441c79466bdce75f0c349625`, `requests/R375.md e7a7950cf47f6891267580489462382034da64c5`, `post-R375-roadmap.md ccc2f2682127a8a15438fcc8a8bab59a3fb0f5ac`, `state.json 53a6fea052ab0d4932a8ab703dbd61c6d8a0583b`. 로컬 현재 원격과 일치 여부는 재검증 전까지 UNKNOWN.

## 기존 적용 현황/남은 범위

- T00~T08의 이전 완료 및 push 기록은 과거 progress에 있으나, 현재 수행 중인 R824/T9 수정의 완료나 최신 원격 반영을 뜻하지 않는다.
- 최신 R824 관련 gate 44125는 `preexisting`였고 strict pass가 아니다. 최신 staged gate 90f495는 실행 중이며 JSON/원격 SHA는 미확인.
- urgent_audit가 과거 남긴 T1은 flaky 시험 원인·0/10 proof 미완료, T3는 file-audit 측정기 DB 초기화가 canonical `state_db.ensure_history_tables()`를 거치지 않는 문제 후보와 기존 시험 재사용 후보를 제시했으나 수정/시험 미실행이었다. 현재 진행 여부는 별도 확인 필요.
- 기존 state inventory에서 R375는 PARTIAL, R333/R336/R338/R341은 BLOCKED, R791-R803 PARTIAL 다수가 기록됐으나 이는 조사 시점 스냅샷이다. 현재 원장과 대조 전에는 현 상태로 단정하지 않는다.

## 사실·추론·미확인

- **사실:** R824 안전 조건은 재사용 OFF, 기존 승인/시험 정책 보존, 허용 브랜치만 push다. 현재 status 및 gate 결과가 허용하지 않으면 커밋/push 근거가 없다.
- **추론:** 리뷰의 이력과 호출 그래프에서 가장 작은 다음 작업은 실제 게이트 JSON으로 stage별 계획/실행 증거와 unresolved 긴급지시 상태를 대조하는 것이다.
- **미확인:** 현재 origin/main 네 파일의 SHA, 외부 시스템 ACK/독립 검토, 모든 긴급지시의 실행 종결 상태, 최신 게이트 종료 결과.

## 공식 인터넷 자료

- pytest 종료코드: https://docs.pytest.org/en/stable/reference/exit-codes.html
- pytest-xdist worker/controller collection 방식: https://pytest-xdist.readthedocs.io/en/stable/how-it-works.html
- pytest-xdist collection hook 변경 기록: https://pytest-xdist.readthedocs.io/en/stable/changelog.html
- source-of-truth의 사용자 hook lifecycle 참고(야간 Stop 분석): https://code.claude.com/docs/en/hooks
- Windows Task Scheduler 재시작/중복 실행 설정 참고: https://learn.microsoft.com/en-us/windows/win32/taskschd/tasksettings

## 실행시간/토큰/병렬성

- exact per-agent wall duration과 token usage는 협업 런타임에서 노출되지 않아 UNKNOWN이다. urgent_inventory는 gate 실행 중 별도 read-only 확인을 완료해 실제 겹침은 확인됐으나 시간 단축량은 측정 불가다.
