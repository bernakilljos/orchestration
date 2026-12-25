# 개발 안 한 것 목록 (2026-12-25 08:4x · .ai-collab/state.json runnable 그대로 · 사용자 요청 R1045)

- 전체 156건 · 요청별: R375 131 · R793 3 · R799 2 · R354 2 · R796 2 · R794 2 · R795 2 · R792 2 · R791 2 · R802 2 · R797 1 · R798 1 · R800 1 · R801 1 · R340 1 · R344 1
- «실행 가능 후보» = 아직 종결되지 않은 key (부분 진행 포함 · 차단 중인 것도 포함 · 이번 세션 08시 뒤 보류 표시는 이 세션 90분만)

| # | ID | 내용(앞부분) |
|---|---|---|
| 1 | R375@0c626a65ae75b2e9 | (검토 N1) 기존 설치/launcher/VS Code 프로필/kit 전파/설정 manifest 및 실제 소비 경로 분석. 모든 등록 PC 기본 AUTO_DEV: VS Code 경량 프로필(불필요한 |
| 2 | R375@52603ca445b6b8d1 | (검토 P0) 7f99667b: ai-collab-report.py _user_decision_commit은 임의 리뷰 diff에 USER-DECISION 문자열이 포함된 추가 줄만 확인하며 요청/ |
| 3 | R375@fc9d6559024bb150 | (검토 N4) 기존 안전장치가 왜 실제 현상을 막지 못했는지 코드 위치·호출 트리·재현 증거로 보고. Windows 실제 창 생성 이벤트/프로세스 트리/오류 로그를 허용된 경량 계측으로 연결하고 관 |
| 4 | R375@ba92800a77aad1f5 | (검토 N1) P0 전체 임계 경로: 요청→개발→사전 검사→자원 예약→worktree→프로세스 기동/import/plugin→collection→setup/call/teardown→자식 명령·중첩  |
| 5 | R375@963c66a1ca9cd4cd | (검토 N1) P0 운영 오염 격리 우선. 7계층별 nodeid·실행 횟수·setup/call/teardown·fixture·subprocess·CPU/RAM/I/O·검증 계약 매핑. AST clo |
| 6 | R375@0489578f018ecb3e | (검토 N2) P0 환경 지문: gate-isolated.env_key, _env_fp_calc, gate_env_inputs의 ORCA_/ORCH_/PYTEST_* 및 정책·패키지·플러그인·기준선 |
| 7 | R375@ae809da97d237c7b | (검토 N3) P0 pytest/xdist 설치 버전 및 소스 확인. 워커별 collection/session fixture/autouse/중첩 pytest/plugin 로딩 분석. loadfile |
| 8 | R375@3c2cf9b1ad53458d | (검토 N4) P0 7계층 계획/실행 nodeid·횟수·목적·환경·시간 대조. 동일 검증만 중복 제거, 환경별 필수 시험 보존. 영향도 과다 선택·공통 모듈 전파·전체 수집 후 필터 비용 검증. 직 |
| 9 | R375@aaa60d14ec2375db | (검토 N4) P0 영향도 색인: impact_selection 기본 1, shadow/legacy 동등성, 삭제·이동·동적 import·공통 설정·의존성 변경, 정상 반환 오판 반례. 불확실 시  |
| 10 | R375@3490ba71a3dcfe9f | (검토 N4) 진행 단계별 보고: 자산 원문/목표 mapping, 총 발견/변경/미변경/이행용 alias/최종 제거/외부 차단/감사·백업 제외 건수와 실제 근거, 직접/간접 호출 검증, 최신 rem |
| 11 | R375@7e65e9749e30576f | (검토 N5) P0 Windows WPR/WPA 또는 기존 계측으로 파일 작업·물리 읽기/쓰기·지연·큐·CPU/RAM/페이징 동시 측정. queue 폴더 오류 10.4→0.3초 사례처럼 확정 실패  |
| 12 | R375@8ff3930ce452acf0 | (검토 N5) P0 7계층 정확성: 계층별 계획/실행 nodeid·환경·목적 대조, 필수 시험 누락 및 물리 중복 구분, 전체 회귀 계약 보존. |
| 13 | R375@86fb5f66a7643d69 | (검토 N5) f92b1dcd: Durable reconcile/claim fencing/atomic snapshot, Adaptive shadow, Skill Distill, Decision Re |
| 14 | R375@840127e074b7d3ad | (검토 P0) b522fc18 예약 자기 잠금부터 최소 재현·수정(ce4fcf09 공유); 168e N2 failures/ patterns 생산·소비 불일치와 M02 Infinity 역검증은 직전  |
| 15 | R799@e6cefb038157b9e0 | (검토 P0) 백업 중단은 Q08 의존 대기와 무관한 기존 운영 리스크로 분리. NO-SCHTASKS·예약 작업 정책 및 운영 데이터 무단 변경 금지. 사용자 결정을 기다리는 동안 기존 백업 상태/ |
| 16 | R375@ce4fcf092c7f898a | (검토 P0) 자원: 물리/commit/CPU/프로세스 트리 및 작업별 검증된 peak 기반 동적 병렬도·분할·모델 선택. 미측정은 UNKNOWN, 보수적 admission, 체크포인트와 제한 재시 |
| 17 | R375@7ae27bbd7c3e42b0 | (검토 P1) AI 행동 및 과거 실패 재현: 기존 실제 보고/사용자 요구에서 지시 누락, 하드코딩, 중복 Hook, 승인 오판, 허위 완료, 타 저장소 혼입, 새 리뷰 누락을 비식별 fixture |
| 18 | R375@5b3bc151e503fb60 | (검토 P2) 장시간/배포: 승인된 자원 예산 내 반복 작업 및 idle/restart 시 RSS 추세, 열린 핸들/자식 프로세스/큐 증가와 정상 회수 측정. 실제 Windows 설치/업데이트/롤백 |
| 19 | R375@a60ef0ea20090044 | (검토 P1) 속도: 기존 AST/의존성/동적 호출/변경 diff로 중간 표적 시험 선택, 영향 불명확·핵심 변경은 보수적 검증. 필수 회귀 게이트 및 보안 Hook 유지. 실제 중복과 정상 재시도 |
| 20 | R375@a3137f0ebcce1c25 | (검토 N1) 개발 전 기존 전체 실행 경로에서 환경 의존성 원장 작성: 파일/함수/호출자/대상(오케스트레이션 자체 또는 대상 프로젝트)/현재 가정/실제 탐지 근거/미지원 대체 경로/검증 ID. g |
| 21 | R375@d65df684fc4ad2fd | (검토 N3) 실제 합격 시험: A 전체 회귀를 격리 실행하는 동안 독립 B의 실제 소스 변경+표적 시험 착수/완료 시각 기록; A 실패 시 B 독립 진행 및 A 의존 C 차단; A 시험 중 B 변 |
| 22 | R375@fb767756261cadb9 | (검토 N2) P1 Judge Calibration: 기존 독립 검토/회귀/품질 지표 재사용. 실제 코드·CI·실행 증거로 사람이 확인 가능한 정답 fixture(정상/부분/실패/미검증/가짜 PAS |
| 23 | R375@7d59cb7bc38b715b | (검토 N2) 공통 AUTO_DEV 정책 정본/버전/필수 capability/선택 확장/프로젝트 override를 기존 설정 구조로 관리. 실제 OS/설치 도구/프로젝트/가용 RAM/CPU/comm |
| 24 | R375@1521b7a741c51805 | (검토 N4) 격리 시험: 동시 세션 A/B 종료 및 초기화, 6시간 이상 활성 작업, 동일 잔여 반복 해제, 백그라운드 알림 누락/실패, 필수 Hook 예외/시간 초과/예산 소진, 손상 원장, 정 |
| 25 | R375@4f1cfd1e128eb2d7 | (검토 N4) 최근 24시간 실제 개발/분석/회귀/대기/Hook·협업/보고/중복 작업 시간, 호출 횟수, CPU/RAM/토큰, 완료 건수를 기존 계측에서 확인한다. wall/task 중복 집계 금지 |
| 26 | R375@0126ea3077e5993e | (검토 N10) P1 Windows 디스크 I/O: WPR/WPA 또는 기존 계측으로 물리 읽기/쓰기·지연·큐·페이지·CPU/RAM 동시 측정. 자식 누적 시간을 디스크 대기로 오인 금지. |
| 27 | R375@f6b683ab2bace603 | (검토 N12) P1 병렬 부하 균형: 장시간 파일 하한, loadfile/loadscope/loadgroup/worksteal 비교는 독립성 입증 후. 기존 순서 최적화 0.3~4% 반복 금지. |
| 28 | R375@c5b529f1de05c125 | (검토 N13) P1 동적 admission: CPU/물리·commit RAM/디스크/잠금/자식 프로세스 실제 임계경로 기반 기존 제어 검증. 16GB 환경 과잉·과소 예약, 직렬 경로, 예약 원자 |
| 29 | R375@4f65157a51d625f3 | (검토 N14) P1 캐시·잠금·격리: 패키지 목록 캐시 수명, 동일 트리 공유/owner 종료 복구, normal/isolated 잠금 범위, worktree 생성·정리·임시 파일 I/O 및 결과 |
| 30 | R375@f482275da916c505 | (검토 N15) P1 계측 및 종결: 전체 임계경로 wall time과 중첩 CPU/자식 시간 분리, 동일 트리/환경/nodeid/자원 A/B 최소 3회, cold/warm 및 편차·실패 검출·원복 |
| 31 | R375@711faa90791cc01d | (검토 N6) P1 pytest 중복 수집: _pytest_collect(1274), 분할 호출(1579), xdist 워커별 collection 및 plugin/import 비용 실측. 정확한 분 |
| 32 | R375@060f209e83099d15 | (검토 N7) P1 기존 admission/worker 제어에 디스크 지연·자식 프로세스·잠금·유휴시간을 반영할 필요를 실측으로 판단. 16GB 환경 개발/검토 여유, 명시 설정 및 자원 보호 유지 |
| 33 | R375@59a5814d69fd5980 | (검토 N7) P1 fixture: session/autouse/setup/call/teardown 분리, 워커별 초기화·Git/DB 템플릿 기존 재사용 확인, 변경 상태 격리 및 순서 의존 반례. |
| 34 | R375@24c25790544ee86b | (검토 N8) P1 중첩 pytest: 게이트 시험 내부 subprocess·CPU 표본 대기·중첩 워커 비용 분리, 단위/통합 계약 유지. |
| 35 | R375@6527241017b723ed | (검토 P1) 후보(스케줄러/오래된 경로): setup/modules/19-orca-10min-loop.bat L19–31은 구형 wrapper 및 기존 작업 존재로 skip하며 helper 호출  |
| 36 | R793@8219a9b4b20e75cd | (검토 P1) 기존 설계 D1 model inline comment 파싱 및 등록 frontmatter·capability·원본/배포 정합부터 보완, 기존 실제 호출 검증 재사용. 52개 선언과 실 |
| 37 | R797@ddff2c953dbe97cb | (검토 P1) 제안 모델 유료 호출/예산 및 독립 holdout 외부 조건만 blocked. 독립 분석과 기존 평가/승인/실제 원복 연결 계약 누락 대조는 진행 가능. 정상 승인 보존, 비용 0 범 |
| 38 | R798@3a40579532d0fe06 | (검토 P1) Q07 실제 제안·holdout 완료 전 운영 구현/외부 모델 호출 금지. 기존 DB/FTS/RAG의 관계·원본 보존·압축/복원·비용 기준 매핑 및 비과금 독립 설계는 진행 가능. 검 |
| 39 | R799@d94466b2dccf286b | (검토 P1) 기존 DB 생명주기/격리/invalidate·superseded_by·보존 정책의 미연결 호출부만 Q09 설계에 연결; Q08 이후 실제 적용 시험. 중복 DB/Mem0 금지. |
| 40 | R800@9247c6e91d112ef7 | (검토 P1) 승인된 캡처/문서와 기존 SDK·route 정책 재사용 설계 진행 가능. Q09 이후 실제 실행·모델 선택·좌표 오류/리사이즈·전후 정확도/비용 검증. 유료 배치 호출 승인 전 금지. |
| 41 | R801@1980ff6e80825794 | (검토 P1) Q10 완료 전 실제 행동 실행 금지. 승인된 대상 한정 dry-run/전후 증거·실패 중단/원복의 독립 설계는 진행 가능. 실제 실행은 명시적 승인과 기존 경계에서만; 캡처 우회·부 |
| 42 | R375@8df4da0f136b7be5 | (검토 P1) M02/03/04/07: M02 미제출, 승인 비용 내 독립 rubric 20사례 또는 차단 근거. M03 100은 기존 SLO 있는 일부 작업만, 실제 질문 p95 79.9초(n33 |
| 43 | R375@80c952b24a080a72 | (검토 P1) M02/03/04/07: 기존 미완료 과제 유지. M02 비식별 대표 20개 입력·기대 rubric·실제 출력·판정 근거를 push하여 독립 검토 가능하게 하고 외부 유료 호출은 승인 |
| 44 | R375@8785569513028f8d | (검토 P1) 판단: 기존 decisions/problem_solutions 및 M02 20사례 재사용. 실패 원인·적용 조건·반례·검증된 해결책·유효기간·출처 SHA를 연결하고 구현 전 관련 사례 |
| 45 | R375@8f39808fe09f628e | (검토 P1) 기억: 세션→경량 TF→검증된 경험→선택적 의미/시간 관계 검색, 충분한 근거면 중단. 기존 SQLite/메모리 재사용, hybrid 기본 OFF 및 자원/시간 예산, 66차 날짜/체 |
| 46 | R375@ac9d67bcf87381fe | (검토 N5) P2 동일 PC/SHA/작업/세션/MCP/검증 조건 VS Code vs PowerShell cold/warm ABBA, 30분/1시간/8시간 연속 시험. CPU p50/p95, pri |
| 47 | R375@996f622c7f9e0b93 | (검토 N1) 기존 창 방지/프로세스 실행 wrapper/Hook/launcher/스케줄러/전파/캡처/MCP/statusline 및 Windows shell 호출 전수 분석. subprocess/P |
| 48 | R375@3fec674444664908 | (검토 N4) 웹 상세: 90차 기존 관제 재사용, 지시 ID/버전/ACK/해석 요약/실행/검증/보고/독립 판정/전파/실제 완료 연결, PC별 AUTO_DEV 버전·실제 적용·자원 추세, 프로세스  |
| 49 | R375@8ec5eb10864db827 | (검토 P1) 5 기존 Hook/CPU/RAM/토큰 최적화 재개발 금지. 동일 부하 전후 호출/spawn 수, p50/p95, CPU/RSS/commit, 토큰/캐시, 개발 유휴시간, DB 큐 깊이 |
| 50 | R375@3a4322809e7441cf | (검토 N1) Adaptive Intelligence (Q02/Q04/Q05): 기존 classify-task→route→실행 호출 체인을 추적하고 모델 선택 전에 요청 의도/위험/권한/입력·환경· |
| 51 | R375@bde0fe4ea4972d71 | (검토 N2) Event-Driven Control (Q01/Q05/Q06 및 기존 STOP-REENTRY): 동일 상태 반복 안내/조회/호출 대신 기존 원장·queue·event spool에서 실 |
| 52 | R375@dec173d39ad09de4 | (검토 N3) Durable Execution (Q06/R796 및 Q13): 위 3개 반례를 실제 호출부/기존 시험과 대조해서 확정된 것부터 최소 수정. 지시 원문/요구 ID→등록 커밋/본문 bl |
| 53 | R375@d09a97564bf21ec3 | (검토 N4) Skill Distillation (Q04/Q07~09/Q12): 기존 inject_experience / promote-experience / improvement_db / regi |
| 54 | R375@a9a4cd89c1eaf22c | (검토 N5) Predictive Scheduling (Q01/Q05/R824): 현재 router RouteDecision worker_count와 기존 resource admission/inde |
| 55 | R375@7eeb42a1463cfb3c | (검토 N6) Decision Replay (Q06/Q13): log-decision.py 정본과 existing trace/원장/state_db 활용, 결정 ID/정책·환경·실행자 버전, 입력의  |
| 56 | R375@7ef56c5b4973a852 | (검토 N7) Hierarchical Control (Q03~Q06/Q13): 상위 목표·의도/위험/승인 판단, 중앙 기존 SDK/registry/오케스트레이션의 admission·계획·handof |
| 57 | R375@6d3d787382d0b46a | (검토 N10) a56dc4a293979aff — 4환경 기존 E2E와 loopback 판정 재사용. F1/F2 수정 후 P4 실행과 소비자 결과 대조, 누락 시 로컬 격리 표적 시험만. 외부 네트 |
| 58 | R375@2f1a5cb7cc41323e | (검토 N1) 전체 파일 인벤토리: tracked/untracked/ignored/.git/worktree/pytest temp/로그/캐시/세션 JSONL/DB 구분. 파일 크기 분포, 개수, 변경 |
| 59 | R375@20fd33eebd8ff962 | (검토 N1) 최신 admission/worker/reservation/Stop-reentry/상태줄/7계층 호출부와 기존 _gate_mem_need, _mem_reading, _gate_other |
| 60 | R375@1c56d2a76b7265b1 | (검토 N1) 보고만 하고 게이트 종료를 기다리지 말 것. 안전한 읽기/분석/독립 작업부터 즉시 착수. 최신 Hook 진입점→측정→admission→예약→Stop/reentry→표시→재개 호출부 및 |
| 61 | R375@a4ca50f07cd98f13 | (검토 N1) 최신 tool-dispatch.py Stop/계약 시험/admission/dispatch/작업 상태/전파 호출부 및 대상 프로젝트 설정·테스트 확인. 작업별 실제 read/write  |
| 62 | R375@a550b6edb690106d | (검토 N1) 즉시 오염 가능 시험 경로 추가 실행 보류, 안전한 독립 개발/읽기/검토 지속. 실행 중 게이트는 안전한 중단/격리 정책에 따라 처리, 강제 종료 금지. 운영 원장 원본/해시/백업 보 |
| 63 | R375@9bb9e8c3a2a4bed6 | (검토 N1) 실제 활성 코드·호출부·명령 및 스킬·배치/Python/Bash/PowerShell·전역/지역 변수·환경변수·설정 키/파일·플러그인 manifest·템플릿·Hook·스케줄러·UI·운영 |
| 64 | R375@5d7015f2ab803089 | (검토 N1) 실제 설치 버전/설정/부모·자식 permission_mode/Hook 이벤트/명령과 cwd를 대조하여 ORCH 승인, Claude 자체 안전 확인, OS 권한, SVN/계약 시험을 구 |
| 65 | R375@4b7ec129facf685d | (검토 N1) 전파 자산 인벤토리를 기존 kit manifest/merge-to-target.py/sync-plugins.py/health-check.py/설치 및 원장 증거와 연계해 단일 정본 계 |
| 66 | R375@b5812edc5fe83ce0 | (검토 N1) ORCH 원본뿐 아니라 승인된 실제 전파 대상 ICMAI/IFRS 및 기존 등록 프로젝트를 동적으로 발견하여 release SHA, 설치 파일 hash, 실제 로드된 Hook/Skil |
| 67 | R375@dfbaa5ebccf2cb16 | (검토 N10) 기존 종결 우선 및 독립 개발/검토/문서 Push 병행. 옵션마다 전체 회귀 반복 금지, 필수 게시 게이트 유지. 재현 결함 최소 수정 후 검증된 독립 변경부터 Push, 원격 SH |
| 68 | R375@ce9fa9bd925b14a0 | (검토 N10) SIMD: 기존 네이티브 해시·압축·문자열 라이브러리 가속 여부 및 CPU 기능 탐지, Python 루프 대비 실측, 미지원 fallback. |
| 69 | R375@37432fa824ed2bbe | (검토 N2) 동일 데이터 10MB×1, 1MB×10, 100KB×100 및 실제 분포를 예시로 비교(고정 분할 기준 아님). 전체 순차 읽기/부분 조회/한 레코드 변경/append/삭제·renam |
| 70 | R375@dc992e696e2508d0 | (검토 N2) Memory Profiling 및 누수 검증: 워커별 import/collection/setup/call/teardown/자식 Git·중첩 pytest peak 및 시간대별 메모리,  |
| 71 | R375@b522fc181f818b59 | (검토 N2) Microsoft 공식 https://learn.microsoft.com/en-us/windows/win32/memory/memory-performance-information 및 h |
| 72 | R375@f6e027f4770cf676 | (검토 N2) 운영/캡처 대상 서버와 시험 서버의 실제 인스턴스·포트·DB·설정·저장 경로를 확인하고 격리. 운영 서버 재시작/데이터 변경 금지, 시험용 복사본도 외부 DB/공용 계정/공유 경로 충 |
| 73 | R375@02a6f9a5c0c11c4f | (검토 N2) 7계층 각각의 실행기→fixture→import→Hook→subprocess/중첩 pytest→writer→reader 경로 전체 매핑. request-ledger/dispatch-l |
| 74 | R375@303169e93550666f | (검토 N2) Test Suite Minimization/Reduction, AST Clone Detection, Semantic Similarity, Mutation Testing, Coverag |
| 75 | R375@eda0b06becb06dd2 | (검토 N2) 실제 소스 직접 확인 근거: .claude-plugin/plugin.json 2cfcf4a1 (name orchestration-kit, session_start exec_orca-a |
| 76 | R375@5c9abb202071bbff | (검토 N2) 이행은 기존 e1ac517c의 안전 계약 유지: 단일 정본 resolver/단일 writer/큐/스케줄러, 레거시 alias는 하나의 구현으로 연결. 설정·설치 버전·실제 호출을 동적 |
| 77 | R375@1265565e61a4ef3c | (검토 N2) 사용자 지정 생성물 정리는 정상 삭제 기능으로 유지. 생성물 소유권·명시적 대상·정본 경로·목록·보존 정책을 확인하고 일반 작업은 기존 정책으로 처리. 작업 디렉터리/프로세스/삭제/재 |
| 78 | R375@4e032ad0424c35ff | (검토 N2) 전체 적용 대상: 설치 EXE(Inno Setup)·install.bat/.sh·setup/modules·Git 신규 설치·/install-to·업데이트/repair·동적 전파·plu |
| 79 | R375@4b430013e64b1ccb | (검토 N3) R375 원장/리뷰/보고의 기존 파서·ACK·승인·SHA 계약을 먼저 대조. append-only 정본 유지하면서 key→offset/길이/내용 지문/세대/최신 상태의 기존 색인 또는 |
| 80 | R375@51067034a7cf53d9 | (검토 N3) Memory-aware Scheduling/Adaptive Concurrency/Resource Budgeting: 기존 admission과 예약 원장을 단일 계약으로 재사용. 개발· |
| 81 | R375@eef8804a22b54591 | (검토 N3) 71.3/80 사례와 경계값, stale/UNKNOWN, 동시 예약, 회복 후 게이트 진행 중/완료, 사용자 직접 중단 반례 재현. 기존 정책상 차단이 맞으면 정확한 이유와 재개 조건 |
| 82 | R375@873b4541b98c1a23 | (검토 N3) 의존성 DAG 및 자원 read/write 충돌 기반 ready/blocked/running/review-pending 상태 분리. 독립 캡처/문서/개발/검토는 기존 자원 admiss |
| 83 | R375@9243a099682ab1c7 | (검토 N3) 기존 공통 경로 resolver/fixture 재사용해 명시적 실행 컨텍스트(운영/시험/게이트 제어), run_id/worker_id/test_id, test root 및 writer |
| 84 | R375@5ef23336f83b3ab8 | (검토 N3) SOURCE/WEB 실제 원문 및 해외·국내 사례: https://docs.pytest.org/en/stable/how-to/fixtures.html ; https://docs.pyt |
| 85 | R375@1c068c37c7316721 | (검토 N3) 공통 naming/path resolution은 기존 resolver/manifest/설정/SDK를 우선 재사용. 정본 이름 맵 단일 출처; 이전 환경변수/경로/명령은 한 실행 경로로 |
| 86 | R375@4a1c8d29a3545495 | (검토 N3) 최종 수용 기준: (a) 모든 실제 사용 환경에서 신규 ORCH 경로 정상, (b) 기존 ORCA/ORCL/ORCR 자사 명칭에 대한 활성 실행 경로·내부/외부 호출·환경변수/설정·스 |
| 87 | R375@05d5f0dafa6b8764 | (검토 N3) (승인어) 및 bypassPermissions는 기존 신뢰 출처와 작업 범위 계약 안에서만 적용. 자체 승인 중복/오탐은 실제 근거와 반례로 수정하되 Claude 자체 안전 확인/명시 |
| 88 | R375@595db1d2b19a4e97 | (검토 N3) 절차: 고정 release SHA로 clean staging/package 생성→대상/기능/환경 discovery→현재 hash/버전/설정 차이 및 지원 여부 확인→dry-run 및  |
| 89 | R375@b6c810d976d7a4d3 | (검토 N3) 기존 신규 설치/업그레이드/repair/rollback 시험에 위 E2E 계약 연결. 격리된 가짜 작업과 DB/큐/Hook 사용, 운영 원장 오염 0건. 실제 승인된 설치 대상에서는  |
| 90 | R375@63df9e89b157a00e | (검토 N4) statusline·Hook·RAG·회귀의 중복 파일 열기/전체 glob/JSON 파싱과 기존 incremental scan을 비교. hot summary와 cold evidence  |
| 91 | R375@3e89fe64abc708b1 | (검토 N4) 공통 writer 경계 및 독립 외부 검증: 허용 경로 canonicalization, junction/symlink/경로 탈출 방지, 운영 상태 쓰기·삭제·외부 전송 금지. 시험 전 |
| 92 | R375@3eb9e34eabdce359 | (검토 N4) 최신 Push 95c5b83e: 읽기 전용 3개 보고서 1단계 부분 인정, 최종 종결 보류. i7-1260P/12C16T/15.7GB/Iris Xe/NTFS/NVMe 보고 근거 유지; |
| 93 | R375@f3431464a763b122 | (검토 N4) 단계: (a) 인벤토리·정본 매핑/변경 영향/실행 단위 및 rollback 계획 → (b) 문서/표시·내부 신규 정본, 레거시 명령 호환을 먼저 개발 → (c) 격리 사본에서 ORCH |
| 94 | R375@0b0df31f30969e35 | (검토 N4) 일반 생성물 정리/사용자 직접 지시/(승인어)/부모·자식 bypass/명시적 deny/불명확 대상/외부 확인/경로 탈출/동시 실행/실패 후 재개 반례를 격리 시험. 기존 관측 이벤트와 |
| 95 | R375@b58c0b1c061c93a7 | (검토 N4) DB: 소스 운영 DB/큐/WAL을 대상에 통째로 복사 금지. DB별 소유/버전/migration owner/접근 호출을 식별하고 schema+정의된 안전 seed만 전파. 대상 자체 |
| 96 | R375@b6b4e284a70663df | (검토 N4) 대상별 release/installed/loaded/executed/verified SHA 및 사건 타임라인, 독립 진행/차단/재개/중복/실패 증거를 기존 전파 원장에 기록. 기존 설 |
| 97 | R375@d2ef5931491a0245 | (검토 N5) 동일 트리/시험/환경에서 안전 범위 내 워커 수별 cold/warm 최소 3회 교차 비교. 1/2/4/6/8은 예시, 실제 admission 허용 범위만 실행. 전체 경과시간, 수집/ |
| 98 | R375@75d0096b9cbd155f | (검토 N5) 기존 오염 복구: 원본 불변 보존, 증거 기반 test/real/unknown 분류, 가짜 828건 수치 재검증, 불확실 기록 자동 삭제 금지. 검증된 운영 projection/통계  |
| 99 | R375@e6c322c89ac698ed | (검토 N5) 의존성·실행: 실제 각 entrypoint와 subprocess가 사용하는 interpreter/venv/경로/CLI version을 관측. ORCH와 대상 솔루션 요구사항 분리 및  |
| 100 | R375@848acc10ae236a4f | (검토 N6) Git tracked 문서/이미지/증거가 worktree checkout·fixture clone·git status·pack/maintenance에 실제 미치는 영향 계측. git  |
| 101 | R375@8c1425cde113b851 | (검토 N6) Batch I/O: Git subprocess·파일 stat/open·SQLite transaction 묶음, 실패 단위/잠금/동시성 보존. |
| 102 | R375@32691faf43b83b11 | (검토 N6) SOURCE/WEB: 설치 버전 및 최신 소스·호출부·시험, 공식 원문 https://learn.microsoft.com/en-us/troubleshoot/windows-client/ |
| 103 | R375@b14ada7872b570c2 | (검토 N6) 재현: MySQL 장시간 시험+독립 UI 캡처 동시 진행, 동일 서버 재시작 충돌 차단, 다른 포트지만 동일 DB 충돌, 자원 부족, Stop 재진입, 시험 실패/종료 후 재개, 중복 |
| 104 | R375@e818ff066bf284ec | (검토 N6) 원장 대조: 95c5b83e state.requests.R375 head=d73b7546, status PARTIAL, report_blob=90b18c329a53d811a5fc1dd |
| 105 | R375@86cf991ba15c3842 | (검토 N6) 종결/보고: 각 release 및 대상에 expected/packaged/installed/loaded/executed/verified 수 및 hash, version, drift/m |
| 106 | R375@bcb8413c0a48b0ca | (검토 N7) 공식 원문 및 해외 사례 실제 확인 근거: https://www.sqlite.org/fasterthanfs.html (작은 blob의 open/close 비용, 크기·OS별 결과 차이 |
| 107 | R375@d9a7f80d990029cc | (검토 N7) Incremental Parsing: append offset·내용 지문·세대 기반, replace/truncate/rename/부분 UTF8/동시 append 반례, 기존 색인 재사 |
| 108 | R375@9ebbd86131d80782 | (검토 N7) 기존 7계층/force_full/NO_REUSE/7200초/보안/승인/증거 보존 및 독립 종결 유지. 실측 근거로 최소 수정, 검증된 독립 변경부터 Push 및 원격 SHA/본문/원장 |
| 109 | R375@d9c3c29a8dec3746 | (검토 N7) 수용 기준: 모든 7계층에서 시험 유발 운영 쓰기 0건, 실제 운영 이벤트 정상 기록, serial/xdist/중첩/실패/동시 실행 반례, 시험 검출력 유지, 원장 오염 재발 방지 자 |
| 110 | R375@9e99f0dabc53b6c3 | (검토 N7) 완료 조건: 기존/신규 이름별 설정·호출·DB·큐·전파·시험 목록 매핑, 정본명 사용 100%(의도된 레거시 alias/과거 증거 제외), 구·신 설치본 호환과 단일 writer/큐, |
| 111 | R375@64bbf729380fb35a | (검토 N9) 동일 트리/시험/환경/자원에서 변수 하나씩 대표 표본 최소 3회 교차 비교(편차 크면 추가), cold/warm 분리. 전체 경과시간·중앙값·편차·계측 비용·임계 경로·nodeid/중 |
| 112 | R375@23538762ca05bf08 | (검토 N9) Copy-on-write 및 복사: shutil.copyfile/copy2, 기존 Git fixture template, worktree/clone, OS 지원 fast-copy/re |
| 113 | R375@0e8bed1d113ecceb | (검토 N1) 사용자 목표는 하나의 일관된 명칭이다. 제품 정본은 기존 orchestration-kit과 exec_orch를 고려해 **ORCH**(소문자 orch)로 제안·우선 적용: 표기 ORC |
| 114 | R375@945b2878cd0e67a2 | (검토 N2) 격리된 설치 대상에서 A 장시간 백그라운드 캡처, B 독립 작업, C 의도적 Python syntax 오류, D 승인 대기/외부 DB 미접속/회귀 게이트를 조합하여 재현. A/D 대기 |
| 115 | R375@1df753cae61e0fec | (검토 N8) 기존 7계층/force_full/NO_REUSE/7200초/보안/승인/증거 보존 유지. 실측 이득 및 동등성 증명된 최소 변경만 독립 Push, 원격 검증·개별 종결. 현재는 정적 분 |
| 116 | R375@1068c8bedb2c1393 | (검토 N3) mmap: 대형 보고서/JSONL/색인 부분 접근, Windows mapping 수명·파일 교체/삭제·truncate·동시 쓰기 안전성 검증. |
| 117 | R375@8a6c7f03f09f6862 | (검토 N1) **정본 설계 전체의 양방향 연결을 복원**. 현재 repo tree, 원장, 실제 requests/reviews/reports/design 및 로드맵, 규칙, YAML, plugin |
| 118 | R375@168e836fb6a93466 | (검토 N2) **현재 재현 결함 즉시 수정**. 모든 현재/미래 R과 요청 종류 공통 eligibility와 오류 학습 계약(앞선 리뷰 참조) 및 workflow-run.py/01~08 YAML의 |
| 119 | R375@ac1e1c8680f62a46 | (검토 N5) **역검증 및 실제 실행**. 기존 시험 재사용하고 1) 두 종류 이상의 미지 R/새 기능에서 동적 경로 2) 허위 성공/누락/오류/재시작/동시성/정상 skip/정상 repair 복귀 |
| 120 | R375@6f8b0c2543485988 | (검토 N6) **보고 및 진행**: 기존 per-key 계약으로 첫 확인 결과부터 증거 파일/원격 push, 검사 대상 총수(분모)/완료·부분·미개발·미연결·실패·미확인·승인/검토 대기/철회·예약 |
| 121 | R375@172d66cac4da4f4e | (검토 N4) **후속 13개 전체 포함**. Q01~Q06 실운영 핵심 우선, Q07→Q08→Q09→Q10→Q11 기존 의존 유지, Q12/Q13 독립 가능한 분석·개발 병행. 12-17 세 설계 |
| 122 | R375@e45ffb7196c0d086 | (검토 N1) d65df684fc4ad2fd — A/B/C 3개 verified 유지. web-control.py a6b66fbc와 시험 7d1585eb, 5167ddd0·0b427c6e를 연결해  |
| 123 | R375@e8847a35fd6d64a0 | (검토 N11) 0c626a65ae75b2e9 — 등록 장비별 적용 버전→ACK→실행 근거 연결. 이 PC 검증 재사용, 미수신·구버전 구분. 다른 PC 강제 실행 금지. |
| 124 | R375@ccbeb1aae1da5681 | (검토 N2) 52603ca445b6b8d1 — f6bd1983 3항의 ‘화면만 종결’ 등 3개 반례를 기존 Git CLI 두 소비 경로로 확인. 오수용 시 공통 함수 최소 수정. 정상 전체·정확  |
| 125 | R375@dd4c3b8e20ebeaff | (검토 N3) 5b3bc151e503fb60 — 기존 후처리 수정 유지. 승인된 격리 범위에서 설치·갱신·실패·롤백 전후 작업 XML 및 설정 불변, 복원 결과 대조. 모의/실제 분리. 관리자 운영 |
| 126 | R375@31a5b89da8fa6fdf | (검토 N3) (승인어) 및 bypassPermissions는 기존 신뢰 출처와 작업 범위 계약 안에서만 적용. 자체 승인 중복/오탐은 실제 근거와 반례로 수정하되 Claude 자체 안전 확인/명시 |
| 127 | R375@302d2ea4e9701766 | (검토 N4) a3137f0ebcce1c25 — 179개 미증명 지점을 최신 트리에서 재산출. 수동·예약·교체 훅의 호출자, 설정, 실행 근거, 대체 경로와 시험 ID 연결. 미연결 고위험 경로부터 |
| 128 | R375@1b36a5fc28f45d52 | (검토 N4) 일반 생성물 정리/사용자 직접 지시/(승인어)/부모·자식 bypass/명시적 deny/불명확 대상/외부 확인/경로 탈출/동시 실행/실패 후 재개 반례를 격리 시험. 기존 관측 이벤트와 |
| 129 | R375@4fd6e6b5d8af6c12 | (검토 N5) 7ae27bbd7c3e42b0 — 기존 m02-cases·failure-replay와 이미 등록된 독립 판정을 대조. 재현 가능한 미해결 실패만 수정. 원본·첫 출력·미사용 평가 사례 |
| 130 | R375@d531c2652cf0d5e2 | (검토 N6) e94a469fed49cb54 — 기존 출처 검증·구형 기준 호환 시험 확인. 동일 계정·서명 없음·다른 발신자·재사용 반례를 격리 검증. 독립 신뢰 근거가 없으면 external_b |
| 131 | R375@84fba4da87b32a60 | (검토 N7) 6c231a9e41ec4e0b — 6번의 서명·출처 시험 재사용. 동일 크기/시각 검증은 유지하고 옛 통합 기준과 분리 기준의 중복 집계 방지. 발신자 신뢰와 내용 일치 별도 판정.  |
| 132 | R375@399c30c6a2e436fa | (검토 N8) 4f1cfd1e128eb2d7 — 24시간 기존 기록에서 개발·게이트·대기·훅별 시간 및 CPU/peak RAM 분해. 동시 시간 중복 제거, 미측정 분리. 9번과 같은 단독 비교 재 |
| 133 | R375@ee9343bbe87adbbc | (검토 N9) a60ef0ea20090044 — 기존 중복/정상 재시도 판정과 원장 차이 확인. M03~06 동일 트리·부하·시험 집합의 ABBA 자료를 활용하고 게이트와 겹치지 않을 때 부족한 구 |
| 134 | R340#2 | 프롬프트 훅 주입(약 54K자/일) 항목별 사용 효과 측정 후 축소 판단 |
| 135 | R344#1 | 속도·성능·품질 3축 end-to-end 계측 |
| 136 | R354#25 | 19차 검토 반영: R340#2·R344#1 같은 조건 A/B 실측·실제 토큰 · --reason 사실성 한계 명시 |
| 137 | R354#27 | 20차 검토 반영: R340#2 조건별 독립 격리 A/B 원시 80행·95% 구간 · R344#1 중복 id·단가 산식 검산 |
| 138 | R375#1 | DB 동시 최초 연결 원인·30초 대기 비용 반복 측정 (표적 로그·반복 동시 시험) |
| 139 | R375#3 | 실제 캡처 manifest 및 09시 회수 증거 |
| 140 | R375#4 | SHA별 CI 종료 결과 보고 (51760a6d 이후) |
| 141 | R375#5 | DEV-QUALITY-06 전후 CPU·RAM·토큰 비용 측정 |
| 142 | R375#6 | Linux 3.12~3.14 참고 pytest 단계 숨은 실패 20건 건별 원인 분류(Windows 전용 표시·CI 의존성 wcwidth 설치·실제 결함) 후 참고 단계 필수화 판단 |
| 143 | R796#2 | [Q06] 스냅샷 같은 초 재현·수정 |
| 144 | R796#3 | [Q06] 통합 E2E |
| 145 | R793#1 | [Q03] 전문 역할 재대조(18/26/46/57/40) |
| 146 | R793#2 | [Q03] 능력 지원 범위표(성능·기술 조사·iOS/Android) |
| 147 | R794#1 | [Q04] agent_sdk platform/toolchain 능력 필드 |
| 148 | R794#2 | [Q04] 능력 활성·버전 전환 |
| 149 | R795#1 | [Q05] staged 수정 마무리(FAILED goal 미시작 작업) |
| 150 | R795#2 | [Q05] repair_sandbox 안 동적 병렬도 |
| 151 | R792#1 | [Q02] 기존 사용 기록으로 동일 부하 토큰·캐시·지연 비교 |
| 152 | R792#2 | [Q02] 볼륨 감지 재사용 증명 |
| 153 | R791#1 | [Q01] _closure_signal 수정 커밋·보고 SHA 연결 |
| 154 | R791#2 | [Q01] 창 생성 이벤트 계측(fc9d6559) |
| 155 | R802#1 | [Q12] 학습 효과 실측 |
| 156 | R802#2 | [Q12] 10분 결함 증명·30분 설계 검증 루프 설계 |
