# 2026-12-22 전체 기존 설계 ↔ 실행 연결 독립 감사 (P0)

기준 원격 main 197f1da1fdb17d4e62cb50c93a70dd1b2742f26e, 재조회 일치. 정본·소스 변경 없음. 본 문서는 신규 설계/신규 R/key 또는 종결 승인이 아닌 현재 증거 색인과 보완 계약이다. 로컬 설치본·운영 DB·예약 작업·실제 Claude 세션은 직접 접근 불가. 아래 실측은 원격 원본 함수 AST 추출, 임시 프로세스/격리 mock(외부 쓰기·모델·네트워크 호출 없음) 및 YAML 파싱이다. 전체 회귀 미실행.

## 1. 분모와 상태
- Git recursive tree 8,234 entries, truncated=false(디렉터리 포함). 49개 번호별 요청과 49개 동일 번호 보고서 전량 조회. 공통 요청 1, 명시 설계 MD 3(별도 SVG 2), post-R375 로드맵 1(Q01~Q13), 규칙 55, 범용 YAML 8, docs 루트 MD 29 및 2026-04-19 초기 로드맵, CLAUDE/README, 증거/코드 등 중복 제외 254개 경로 본문 조회. 전체 트리의 모든 파일 본문 또는 모든 과거 로컬 대화/설계가 아님.
- 49 보고서의 YAML header: PASS 7(R329/332/335/337/345/346/350), PARTIAL 38, BLOCKED 4(R333/336/338/341); 즉 미PASS 42. 작성자 보고 상태이며 독립 종결/현재 운영 통과 증명이 아님. R791~803 모두 PARTIAL 13/13. Q별 개별 판정과 기존 승인 보존.
- 8 YAML과 9 업무 도메인은 별개의 설계 축(docs/9-CHAIN-MAPPING.md). 9 업무 체인의 최신 운영 완료 여부 전수 미증명. 8 YAML 중 8개 모두 아래 특정 계약 불일치가 있음(01~07 실행/상태 문제, 08 명시된 재발 승격 단계 호출 불일치). 운영 Supervisor의 다른 경로까지 전부 안 된다는 뜻 아님.
- 12-17 token 설계 15개 기술: 있음 7/부분 8/없음 0(당시 자체 평가, 설계 초안). self-reconstruction 기존 17 기능: 구현 9/부분 6/미구현 2(당시 상태); 현재 trace.py reconstruct 구현 존재. instruction-lifecycle D1~D6 및 공통 상태 계약: view/lookup 구현 존재하나 eligibility 소비자 불일치 재현. 3개 문서 모두 L4 운영 합격을 의미하지 않는다. 토큰 설계 개발 보류/별도 승인 조건 존중, 실제 사용자 최신 결정으로만 변경. 이 수치들은 겹치므로 합산 금지.
- 이미 있는 정적 연결성 원장 a3137f0e_static_reach_20261218.json: 577 지점 = 기존 증명 174 + 정적 경로 확인 227 + 경로 미확인(수동/동적/고아 후보) 176, 62파일. 176은 결함 확정 수 아님. 전일 578/179와 스냅샷 차이를 보존. 정적 파일 도달 ≠ 특정 분기 실행 증거.
- 설계 원문 전체 역추적의 정확한 요구사항 단위 분모는 기존 정본에서 동적으로 산출해야 함(49 파일 수와 개별 요구사항 수 별개); 254 본문을 읽었으나 전 함수/운영 연결 전수 시험 미실행. 이전 설계 및 승인 중복/대체 관계 보존. 단순 PASS/파일 존재로 완료 처리하지 않음.

## 2. 신규 직접 재현: 기존 범용 8단계 워크플로 설계 계약
근거: .claude/scripts/workflow-run.py blob 5a724e8796fdf240ef95721684e2c5ed6a63d469, lib/tech_discovery.py 216bda3397e31c6a7a2403a1a94a7d067ee80b11, lib/supervisor.py 5276d671c07ea443c95c45dfb11c9ebaba0634f3, route.py 44c0912b650dcc8b78e3cb6c74bfff0918ea028f. docs/WORKFLOW_FAILURE_ANALYSIS_2026-10-29.md 이미 scaffold 및 CLI 불일치 문제 기록; 오늘 현재 일부 재현.

| YAML 단계 | 실제 원본 근거 | 판정 |
|---|---|---|
| 01-goal | supervisor.py L1423–1438 create는 argv[2]를 설명으로 사용, YAML은 create --prompt <user_prompt> --session ...; mock create_goal이 '--prompt'를 받음, exit0. outputs goal_id도 workflow-run L171–182에서 ctx로 전달하지 않음 | 실행 인자/출력 계약 결함 |
| 02-discovery | tech_discovery.py L1113–1192 실제 CLI에 scan/trigger_discovery_prompt 없음; classify는 프로젝트 경로를 받으나 YAML --goal 전달 | 연결 불일치 |
| 03-research | workflow-run L126–128 SKIP_TOOL(WebSearch·WebFetch), L176–182 체인 OK; compare CLI 없음 | 필수 검색/원문 단계 허위 성공·CLI 불일치 |
| 04-plan | supervisor.py L1539–1561 decompose는 STUB_NOT_IMPLEMENTED exit2; 실 분해 명령 별도 존재. route.py L347 이후 argparse는 decide --tasks --class를 지원하지 않음 | 실제 분해·라우팅 계약 불일치 |
| 05-execute | YAML switch 아래 Edit/Agent/Codex/격리 실행; workflow-run L126–138 switch 해석 없음 -> SKIP_NO_SCRIPT. 모든 스크립트 Python으로 실행(L150–152; BAT 포함) | 배정/개발 생략 가능 |
| 06-verify | .sh 두 파일도 python -X utf8 로 호출; smoke_screen YAML when any(...)는 _resolve_var L81–89가 지원하지 않음; 실제 UI 변경 입력에도 SKIP_WHEN_UNRESOLVED | 회귀·화면 검증 연결 불일치 |
| 07-repair | L130–133 workflow 반환 SUBCHAIN뿐, L185–203 seen 집합이 정상 verify→repair→verify 재진입도 LOOP_DETECTED; recurrence record CLI positional과 YAML --goal/--cause 불일치 | 하위 재검증/복구 재개 계약 |
| 08-learn | YAML recurrence_promote는 stats 호출(지정 승격 대신 집계/오래된 규칙 archive, recurrence-tracker.py L427–488, L550–575); close_ledger status는 의도적으로 수동 종결 계약, 자동 승인 변경 금지. 실패 후 learn의 outcome 전달도 ctx 업데이트 없음 | 승격 단계 계약/데이터 연계 불일치; 기존 실제 record 승격 경로 별도 유지 |

공통 P0: run_chain L176–182는 FAIL/TIMEOUT만 실패; ERROR, 필수 SKIP_TOOL, SKIP_NO_SCRIPT, SKIP_FOREACH_UNRESOLVED, SKIP_WHEN_UNRESOLVED, SUBCHAIN도 OK. L171~182 outputs / 다음 단계 ctx 전달 없음, run_full L195는 동일 initial inputs 반복 사용. 조건 거짓으로 **합법적** SKIP과 필수 미실행을 구별. 도구 실행 권한을 우회하지 말고 기존 승인된 실제 Supervisor/registry/Hook 소비자에 연결하거나 명시 BLOCKED/UNKNOWN; 독립 작업 계속.

격리 실행 원문(원본 AST 추출, 실제 CLI 호출부에는 가짜 DB/goal 함수):
```text
SKIP_TOOL => OK
ERROR: injected => OK
SKIP_WHEN_UNRESOLVED => OK
SUBCHAIN => OK
FAIL(1) => FAIL
TIMEOUT => FAIL
actual tool skip: {'chain': 'research', 'status': 'OK', 'steps': [{'id': 'research', 'status': 'SKIP_TOOL', 'reason': 'tool=WebSearch · Claude agent 영역'}], 'next_chain': None}
actual nested skip: {'chain': 'repair', 'status': 'OK', 'steps': [{'id': 'sub', 'status': 'SUBCHAIN', 'chain': 'verify', 'reason': '하위 chain 호출 필요 (--full 로 처리)'}], 'next_chain': None}
actual unresolved: {'chain': 'test', 'status': 'OK', 'steps': [{'id': 'loop', 'status': 'SKIP_FOREACH_UNRESOLVED', 'reason': '변수 없음(missing)'}], 'next_chain': None}
unknown cmd: scan
declared workflow CLI scan => 2
unknown cmd: trigger_discovery_prompt
declared workflow CLI trigger_discovery_prompt => 2
unknown cmd: compare
declared workflow CLI compare => 2
05 actual YAML dispatch: {'id': 'dispatch', 'status': 'SKIP_NO_SCRIPT'}
06 actual YAML smoke: {'id': 'smoke_screen', 'status': 'SKIP_WHEN_UNRESOLVED', 'reason': '식 해석 불가("any(f.endswith(\'.vue\') or f.endswith(\'.tsx\') for f in files_modified)" · 단일 변수만)'}
repair revisit: [{'chain': '06-verify', 'status': 'OK', 'steps': [], 'next_chain': '07-repair'}, {'chain': '07-repair', 'status': 'OK', 'steps': [{'id': 'fixed', 'status': 'SUBCHAIN', 'chain': '06-verify', 'reason': '하위 chain 호출 필요 (--full 로 처리)'}], 'next_chain': '06-verify'}, {'chain': '06-verify', 'status': 'LOOP_DETECTED'}]
goal description: '--prompt'
{"goal_id": 123, "status": "PENDING"}
01 actual CLI return: 0
{
  "goal_id": 123,
  "goal": {
    "id": 123
  },
  "tasks": [],
  "note": "STUB_NOT_IMPLEMENTED",
  "warning": "decompose 는 아직 실 구현 안 됨 · 실제 task 분해 결과 아님 · 수동 등록 필요",
  "roadmap": "P1 (3h) · roadmap in docs/ORCHESTRATION_AUDIT_2026-10-27.md § E",
  "status": "stub",
  "exit_code": 2
}
04 actual CLI return: 2
```
실 운영에서 workflow-run이 어느 경로의 필수 소비자인지는 별도 설정/스케줄/로그 E2E 대조. scaffold만으로 실제 현재 Claude 정지의 직접 원인이라고 단정하지 않음.

## 3. 직접 재현 및 별도 증거
- 기존 리뷰 197f1da1 USER-URGENT-20261222-DYNAMIC-ELIGIBILITY-CONTRACT: arbitrary request IDs에서 dev_residual answered/reviewer/claude가 후보에서 동일 취급됨. review-only/record closure 반대방향 누락과 report key 언급 오판 재현. 단일 eligibility 계약 필요, 보류 수동 반복 금지. 동일 원장/보고에 연결.
- 기존 리뷰 c8769310: 일반 pytest 실패 hook 미기록, 특정 실패 exit7→0/빈 stderr, worker failures vs recall patterns 키 불일치, 재발 질문 regex 누락. 12-17 DB 측정: recurrence 원인 0/351, outcome 0/750, 개선 4건 verified 0(현재값 아님). R802 12-21 보고에서 실측 6444행/12-04~05 수집, 이후 누락 및 개선 4 proposed, 시험 오염 확인. improvement_db.py L1482 기존 수동 ingest-hooks 설계. 승인된 수동 경계 존중; 자동 수집은 사용자 승인 범위 내 기존 scheduler/trace에서 최소 연결.
- Adaptive routing: 12-18 shadow evidence 및 12-22 residual 실기록 482행, risky 427 전부 irreversible (push 단어 언급 오탐), same 448/482, 비용 미측정, adopted=False. 실제 채택 금지(기존 승인 조건); auto-dispatch 분류와 route 경로 통합 여부 별도 검증.
- R793 designer MCP 사용 불가 실호출(12-20), R794 manifest loader 존재/라우터·검증 잔여, R795 DAG backpressure 및 실제 handoff 미충족, R796 real-kill 일부 통과/E2E 잔여, R797 GEPA 평가 데이터·독립 holdout/유료 승인 차단, R798~801 의존 및 미검증, R802 학습·DB 경계, R803 통합 증거/전파 미완.
- 전파 증거 928b9809 (12-18): 원본 기능 일부 존재하나 4 설치본 버전 불일치 및 일부 미관측. 최신 실제 사용자 전파 허용 범위와 설치 SHA 대조; 새 제품에서 중복 인프라 개발 금지. 원격 repo와 설치본 동일하다고 가정하지 않음.
- 4월 플러그인 초기 로드맵/9 도메인/55 규칙/기존 R 전체: 현재 설계별 요구사항↔실제 소비자↔테스트↔설치↔운영 증거를 existing ledger/trace/evidence contract로 동적 생성하고 대체/철회/보류/의존/검토만 구분. 새 DB/엔진/Hook 일괄 추가 금지. 현재 원격 코드 및 테스트로 전체 미연결 확정 수를 추가 계산할 것.

## 4. 공식/국내외 레퍼런스 실제 원문 조회 (2026-12-22)
- NASA SWE-052 Rev D: https://swehb.nasa.gov/spaces/SWEHBVD/pages/102695427/SWE-052%2B-%2BBidirectional%2BTraceability — 요구→설계→코드→검증 및 부적합 양방향 추적. 기존 R/key/기준 ID와 현재 blob/호출부/nodeid/trace/설치 증거 연결. NASA 준수 인증 주장 아님.
- OpenTelemetry: https://opentelemetry.io/docs/concepts/context-propagation/ — trace/span correlation, 현행 trace.py/원장에 재사용, 새 collector/DB 의무 아님.
- Anthropic: https://www.anthropic.com/research/building-effective-agents — 동적 분해 및 evaluator-optimizer feedback loop, 결과 검증을 실제 흐름에 연결. 불필요 모델 에이전트 증설 금지.
- 네이버 2025 통합보고서 p141: https://navercorp.com/api/article/read/a4e3f32a-31f5-4f35-976f-a2e01fe7a510/NAVER_2025_%ED%86%B5%ED%95%A9%EB%B3%B4%EA%B3%A0%EC%84%9C.pdf#page=141 — 장애 종료까지 활동과 통계를 보존, 재발방지 및 모니터링 환류.
- LY: https://techblog.lycorp.co.jp/ko/outage-monitoring-for-app-success/ — 실 로그/배포 코드 대조 및 발생 이슈를 시험에 추가. https://techblog.lycorp.co.jp/ko/building-sre-observer-for-alert-root-cause-analysis — 관측+근본원인 분석+운영 통제. 규모나 수치 그대로 복제하지 않음.

## 5. 기존 49개 요청·보고 원문 색인
| R | 설계/요청 제목 | 작성자 보고 header | 요청 blob / 보고 blob 앞8 |
|---|---|---|---|
| R329 | R329 — 보고서 정리 시 검토 승인·대상 커밋 확인 | PASS | 02f50b98 / 8abcacd4 |
| R332 | R332 — 협업 루프의 처리 확인·재시도 및 리뷰 승인 파싱 보완 | PASS | 37119dbc / f2583f23 |
| R333 | R333 — 실제 개발 속도 병목 분석 + ack 오확정 방지 (통합 작업) | BLOCKED | 8dc32333 / e2fa1510 |
| R334 | R334 — 회귀 게이트 508초 병목 최적화 + wait 실제 재개 검증 | PARTIAL | dea8ab90 / b18a9bbb |
| R335 | R335 — 사용자의 명시적 최종 완료·보고 지시가 Hook 정책보다 우선하도록 실행 흐름 바로잡기 | PASS | 58390446 / 2b855a0e |
| R336 | R336 — 위험도 기반 적재적소 회귀 검증 + 디자인·개발 일관성 점검 | BLOCKED | 874d9d2a / 4fe9db9d |
| R337 | R337 — 서브에이전트·멀티에이전트의 상황 적응형 선택과 정책 충돌 제거 | PASS | 9fdfb90a / ba9b1c0c |
| R338 | R338 — 100점 기준 통합 품질 향상: 5영역 먼저, 자동화·자율 실행은 마지막 | BLOCKED | ba4a0c10 / 60f97c56 |
| R339 | R339 — 회귀 게이트 420초/메모리 대기 300초의 다음 구조적 최적화 (품질 보존) | PARTIAL | aa74e72a / d558369d |
| R340 | R340 — 선행 작업 완료 후 공식 레퍼런스 기반 전면 성능 재감사·숨은 최적화 | PARTIAL | 94b9d2df / cd04d1e3 |
| R341 | R341 — 실제 상태줄 10줄의 데이터·디자인·성능 독립 재검증 및 정교화 | BLOCKED | c61d45f2 / 2d43fa60 |
| R342 | R342 — 실제 고객용 시스템 아키텍처 PPT 45/100: 설명문서에서 전문 기술 시각화로 개선 | PARTIAL | c1c58328 / 8bafb80c |
| R343 | R343 — 모든 개발 기술문서/PPT를 근거 기반·환각 억제·동적 확장형으로 생성하도록 Skill·Command 개선 | PARTIAL | bcd4e914 / b8a8394b |
| R344 | R344 — 전 영역 불변 원칙: 속도·성능·품질 동시 최적화, 사례별 하드코딩 절대 금지, 기존 DB 검증 학습 재사용 | PARTIAL | 8184004a / 173e57c4 |
| R345 | R345 — 추측·내부 기억만으로 구현하지 말고 외부 공식 레퍼런스 기반 조사·대조·검증을 필수 개발 습관으로 통합 | PASS | d80453ca / ce0c7f52 |
| R346 | R346 — 안정화 완료 이후 독립 품질 감사·개선·실증·ChatGPT 재검토 폐루프 | PASS | fde2ad2b / 9619bbdb |
| R347 | R347 — PPTX에 국한하지 말고 모든 문서 산출물의 정확성·전문성·시각품질을 100점 지향으로 개선 | PARTIAL | 8c84c439 / 8286f3a6 |
| R348 | R348 — 문제 1개 지적 시 동일 원인 전체 계열을 동적 탐색·검증: 요청의 의미 확장과 구조적 재발 방지 | PARTIAL | 3f79d584 / 06931c09 |
| R349 | R349 — CPU 100%·시스템 반응성·전체 작업 효율 실측 및 원인 기반 최적화 | PARTIAL | 76433d51 / 854f4132 |
| R350 | R350 — 커밋 직전 누락 발견으로 회귀 게이트를 5~6회 다시 돌리는 낭비 근절 | PASS | d5108841 / dd6aa478 |
| R351 | R351 — 저장소 전역 뒤늦은 누락·반복 검증·중복 실행에 대한 종합감사와 일괄 개선 | PARTIAL | 20ed9079 / 386b49b4 |
| R353 | R353 — 사용자가 이미 지시한 전파·배포·일반 Push의 반복 /approve 차단 근본 해결 및 실제 대상까지 정책 전파 | PARTIAL | 5905c8b2 / b8fbba62 |
| R354 | R354 — 미완료 PARTIAL 안정화를 끝까지 처리하는 실행·검토 폐루프 복구 | PARTIAL | c795cd48 / 1b922bc2 |
| R363 | R363 — 최우선: Windows PowerShell 이름 충돌 파일 제거 작업 마무리 | PARTIAL | 8773cfe4 / aa83196e |
| R364 | R364 — 사용자 지시 이행 신뢰성 심층 감사, 상태머신·교착·복구·완료 판정 결함의 실증 수정 | PARTIAL | 90fe6f23 / f18eb371 |
| R365 | R365 — 최초 관리자 승인 후 반복 작업 자동화 및 사용자 지시 실제 완결 | PARTIAL | 7ad8223c / 0334ff52 |
| R366 | R366 — Claude CLI 개발부담 최소화 · 회귀 게이트 병행 관리자 실행 계층 · 100점 실증 완성 후속 지시 | PARTIAL | fe6c1303 / a1a96b28 |
| R367 | R367 — 보고의 사실성 P0: '구현·테스트·설치·실행·해결' 혼동 및 허위 완료 재발 차단 | PARTIAL | c884f7bd / d1e62a09 |
| R368 | R368 — System32 오염 원인 추적, 실제 문제 해결, 재발 방지 | PARTIAL | 6e35f5bf / 2e8be8cb |
| R369 | R369 — 지금 직접 삭제 + 최초 UAC 승인 후 승인된 관리자 작업 자동 처리의 실제 설치·검증 | PARTIAL | 55db4644 / b6fa1d53 |
| R370 | R370 — 삭제 성공 후 System32 오염 원인 추적 및 재발 방지 | PARTIAL | 227871a6 / d818e168 |
| R371 | R371 — UNKNOWN / NOT_VERIFIED / PENDING 전부 조사·수정·증명하는 증거 기반 폐루프 | PARTIAL | cf6c4f46 / f6f62227 |
| R372 | R372 — 세션 재시작 후 자동 재개 실패, MCP 5종 타임아웃, fresh-clone 실패를 실증 복구 | PARTIAL | 12ac2230 / 6cba9fec |
| R373 | R373 — 자동 검토가 실제로 읽고 지시·수정·재검증하게 만드는 폐루프 품질 게이트 | PARTIAL | f1529c24 / 0bbabc25 |
| R374 | R374 — 사용자 승인한 복사본 두 폴더 정리, 같은 승인 반복 요구 방지 | PARTIAL | 3ca10879 / 9e66cc1f |
| R375 | R375 — 하드코딩 중심 대응 제거: 동적 사용자 의도·작업·승인·검증 폐루프 | PARTIAL | ffc6b603 / 8b522042 |
| R791 | Q01 — 성능·Windows 안정성 | PARTIAL | 256afc7b / 8d8512f5 |
| R792 | Q02 — 토큰·동적 처리 | PARTIAL | cf3b823f / 8237c601 |
| R793 | Q03 — 전문 Agent | PARTIAL | 0ecce0aa / 3a8fd22d |
| R794 | Q04 — Agent Common SDK | PARTIAL | f73cbeab / 852b2e47 |
| R795 | Q05 — Multi-Agent | PARTIAL | 9b747351 / 3d72fda2 |
| R796 | Q06 — Durable Execution | PARTIAL | 9f458bf0 / 20b45121 |
| R797 | Q07 — GEPA | PARTIAL | 1819ec96 / f3493732 |
| R798 | Q08 — A-MEM/FlexA-Mem | PARTIAL | 79c7a984 / 3c26bec1 |
| R799 | Q09 — Memory OS | PARTIAL | 774dcd82 / 08594b9a |
| R800 | Q10 — VLM | PARTIAL | c8761b5a / 6c319dd2 |
| R801 | Q11 — VLA | PARTIAL | 0be05fb6 / d766a4ee |
| R802 | Q12 — Self-Healing·Self-Improving·Discovery | PARTIAL | 78cc21f3 / cca25704 |
| R803 | Q13 — 통합 품질 | PARTIAL | 4ad9c52e / dd947456 |
