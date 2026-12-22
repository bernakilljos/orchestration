# R375 잔여 7 key 기준별 재대조 (2026-12-22 · 읽기 전용 · 코드/원장 변경 없음)

파일명 규칙(<key8>_residual)은 7 key 합본이라 `7keys_residual_20261222.md` 한 개로 작성함. 표기: [확인]=이번에 증거 파일·보고서 본문으로 직접 확인 · [추정] · [미확인].
원문 = `ai-collab-report.py lookup R375 <전체 key>` · 기존 증거 = `.ai-collab/evidence/R375/` + `.ai-collab/reports/R375.md` (줄 번호는 그 파일).
이번에 시험·측정은 실행하지 않음(게이트 중). 아래 충족 판정은 기존 증거 인용이며 새 실행 근거 아님.

## 1. eda0b06becb06dd2 — ORCH 명칭 단일화 (기준 7)
증거: `0e8bed1d_orch_status_20261222.md` · `9bb9e8c3_naming_inventory_20261222.md/.json` · 보고서 8591행(0e8bed1d 연결) · 8244행.
| # | 기준(원문 요지) | 판정 | 근거 |
|---|---|---|---|
| 1 | 정본 ORCH 제안·우선 적용, orcl/orcr 신규 금지, 일괄 치환 금지 | 충족 [확인] | `orch_names.py:57` product orch · ENV_PENDING `()` (0e8bed1d md) |
| 2 | 전체 인벤토리·분류(실존/오기/외부/과거) | 부분 [확인] | 9bb9e8c3 md: 활성 자사 명칭 1,490 · 감사·백업 2,355 분류. 단 14:53 작업트리 시점 · 실제 실행 여부 판정 안 함 · 동적 경로/설치본 실제 소비 [미확인] |
| 3 | 단일 이름 맵 resolver, 구·신 alias, CI 접두사 탐지 | 부분 [확인] | resolver·26 passed. 우회 직접 읽기 4곳(import 실패 대체). CI 신규 잘못된 접두사 탐지 자동 시험 존재 여부 [미확인] |
| 4 | 단계 a~e (e = 승인된 유지보수 시점의 물리 DB/큐 전환) | 미충족 | e 단계는 사용자 승인·writer 정지 필요(외부 조건). a~c 일부만 증거. 구버전 동일 동작 격리 시험 증거 [미확인] |
| 5 | 병렬 순서·자원 제약 준수 | 충족 [추정] | 위반 사례 없음 · 별도 입증 증거 없음 |
| 6 | SOURCE/WEB 6개 원문 대조 | [미확인] | 이번 근거 문서에 원문 인용 표 없음 |
| 7 | 완료조건: 정본명 100%, 구·신 설치본 호환, task 누락/중복 0, 롤백 | 미충족 | 활성 1,490 중 미변경 1,459 · 31만 alias · 화면 문구 전수 [미확인](0e8bed1d md) |
판정: **부분** (resolver·환경변수 이행 대기 0은 충족, 정본명 100%·물리 전환은 코드 변경+사용자 승인 필요).

## 2. e818ff066bf284ec — R824 시험 중복·검증력 보존 + 최신 push 원장 대조 (기준 7)
증거: 보고서 7816~7818·7972행(원장 report_blob 대조) · 8779행(부분 승인 14건 중 포함) · `303169e9_test_clone_20261222.md`(공유).
| # | 기준 | 판정 | 근거 |
|---|---|---|---|
| 1 | P0 격리 우선·7계층 nodeid 매핑 | 부분 | `R375_test_layers_20261220.md` nodeid 4,346 (02a6f9a5 공유) |
| 2 | 12개 기법 적용성 검증, 자동 삭제 금지 | 부분 [확인] | AST clone 스캔만(303169e9). mutation·set-cover·coverage overlap 적용성 표 [미확인] |
| 3 | SOURCE/WEB 원문·동일 환경 검출력/wall time 비교 | 미충족 [미확인] | 시간 효과 [미측정] |
| 4 | 95c5b83e 3개 보고서 보완(WPR 물리 I/O, 코덱/복사 비교 등) | 부분 | r824_t0*_bench_20261222.md 다수 생성(bench 단독) · WPR 물리 I/O는 관리자 권한/외부 조건 [미확인] |
| 5 | f92b1dcd 항목 개별 판정 | 부분 | 개별 key별 보고는 있음, 이 key 안의 일괄 확인 증거 없음 |
| 6 | 원장 report_blob 동기화·세대 대조 | 충족 [확인] | 7972행: `report_blob cb7e05d6` = `eade61e6:reports/R375.md` blob 일치, 갱신 계약 구분 (보고 시점 값) |
| 7 | 스프린트 유지·push/원격 검증 | 충족 [추정] | 별도 증거 없음 |
판정: **부분** (원장 대조 기준 6은 충족 · 이미 부분 승인됨. 시험 최적화 실효는 시간 미측정).

## 3. 02a6f9a5c0c11c4f — P0 시험-운영 원장 오염 차단·7계층 격리 (기준 7)
증거: 보고서 7678행 · `R375_test_layers_20261220.md/.json` · `02e1b556_db_isolation_116_20261216.md` · `4f65157a_cache_lock_isolation_map_20261220.md`.
| # | 기준 | 판정 | 근거 |
|---|---|---|---|
| 1 | 오염 시험 경로 보류·운영 원장 보존 | 충족 [추정] | 원장 삭제/덮어쓰기 없음 · 별도 증거 문서 없음 |
| 2 | 7계층 실행기→writer→reader 경로 전수 매핑, 828/72건 provenance·최초 유입 SHA | 부분 | 7계층 nodeid 4,346 분류 충족. dispatch-log·memory admission 세부 및 828/72 provenance = 잔여(보고서 7678행 자체 인정) |
| 3 | 명시 실행 컨텍스트·run_id·fail closed | 부분 [미확인] | staged `test_direct_admission_wired_20261222.py` 등은 있으나 이번 대조 안 함 |
| 4 | writer 경계·시험 전후 운영 해시 비교·의도적 누출 sentinel | 미충족 [미확인] | 전후 해시 비교 증거 파일 없음 |
| 5 | 기존 오염 복구(test/real/unknown 분류) | 미충족 | 실제 원장 수정은 별도 사용자 승인 필요 (하위 key 75d0096b 와 중복 소유) |
| 6 | SOURCE/WEB | [미확인] | 인용 표 없음 |
| 7 | 수용 기준(7계층 시험 유발 운영 쓰기 0건) | 미충족 | 측정 증거 없음 |
판정: **부분 (약함)** — 매핑만 충족.

## 4. 20fd33eebd8ff962 — R824 RAM·CPU·I/O 통합 자원 제어 (기준 7)
증거: `20fd33ee_excluded_samples_cause_20261220.md` · `20fd33ee_gate47_resource_trace_20261220.jsonl` · `20fd33ee_gate_resource_trace_20261220.py.txt` · 보고서 6587·7545·7641·7703~7760행.
| # | 기준 | 판정 | 근거 |
|---|---|---|---|
| 1 | admission/예약 구현 대조, 물리·commit 분리, hard fault·코어별 CPU·디스크 동시 계측, 장비 동적 탐지 | 부분 [확인] | `_mem_reading` 직접 시험 44, typeperf 수집(23개 명시 카운터, `--selftest`), 120행 trace. Pages Input/sec≠사건 수 정정 |
| 2 | 워커별 메모리 프로파일링·누수 검증 | 미충족 [미확인] | 워커별 phase별 peak 증거 없음 |
| 3 | Memory-aware scheduling 단일 계약, hysteresis·기아/진동 반례 | 부분 | 예약 행 경계(`_resv_row_live_damaged`, 시험 56·195 passed). 진동/기아 반례 [미확인] |
| 4 | 88% 중단 2회 이벤트·임계·원인·재개 대조 | 미충족 [미확인] | 해당 이벤트 대조 문서 없음. 압박 구간↔admission 결정 연결 = 잔여(7745행) |
| 5 | 워커 수별 cold/warm ≥3회 교차 | 부분 | 060f209e json의 w1/w3 2회씩(공유). cold/warm 3회 미충족 |
| 6 | SOURCE/WEB 원문(Microsoft/xdist/psutil/WPT, 해외·국내 사례) | 부분 | typeperf 공식 대조만 확인(7760행). 나머지 [미확인]. WPT는 관리자 권한 필요 가능 |
| 7 | 기존 계약 유지·push | 충족 [추정] | |
판정: **부분** — 계측·예약 경계 충족, 압박 구간 연결·워커별 프로파일 잔여.

## 5. 303169e93550666f — R824 시험 중복·검증력 보존 최적화 (기준 7, e818ff06 과 같은 원문)
증거: `303169e9_test_clone_20261222.md/.json/_scan.py` · 보고서 8565행.
| # | 기준 | 판정 | 근거 |
|---|---|---|---|
| 1 | P0 격리 우선·7계층 매핑 | 부분 | e818ff06 #1 과 동일 |
| 2 | 12개 기법 중 clone/유사도 | 부분 [확인] | 304파일·3,685함수·parse 오류 0 · Type-1/2 31묶음 · Type-3 174묶음 · 삭제 0 · 삭제 후보 0(1쌍 정정) · 보존 사유 없음(검토) 25 멤버. 나머지 10개 기법(mutation·set-cover 등) [미확인] |
| 3 | 실제 wall time 검출력 비교 | 미충족 | 시간 [부분 측정] — 후보 대부분 [미측정] |
| 4~7 | 95c5b83e·f92b1dcd·원장 대조·스프린트 | e818ff06 과 중복 | 별도 증거 없음 |
판정: **부분** (이미 부분 승인 14건에 포함 · 시간 효과 미측정, 실제 통합은 승인 사안).

## 6. e6c322c89ac698ed — ORCH 전 기능 설치·전파 무결성 (기준 6 + 하위 12 + 12/22 statusline 지시 3)
증거: `e6c322c8_coverage_20261221.md`(12요구 표) · `e6c322c8_statusline_isolated_render_20261221.md/.json` · `e6c322c8_interpreter_deps_20261219.json` · `statusline_propagation_a58567e7_20261222.md` · `b5812edc_install_hash_20261222.md` · `4b7ec129_propagation_inventory_20261222.md` · 보고서 8321~8467행.
| # | 기준 | 판정 | 근거 |
|---|---|---|---|
| 1 | 전파 자산 인벤토리·동적 closure·release 판정 | 부분 [확인] | 4b7ec129 인벤토리(읽기 전용). 단일 정본 계약 확장·누락 release 검출 자동화 [미확인] |
| 2 | 전체 적용 대상 매핑 | 부분 | 대상 동적 발견은 df8554c9로 인정됨. 미접속 PC UNKNOWN |
| 3 | 절차: staging/dry-run/atomic activate/ACK | 부분 | install 연속성 e2e·ACK 존재. 실제 대상 load ACK 는 대상 세션 필요 |
| 4 | DB 전파(운영 DB/WAL 복사 금지·schema+seed) | [미확인] | 이번 대조 안 함 |
| 5 | 의존성·실행(interpreter·pip check·import·launch·lock·precedence·statusline 격리·스케줄러) | 대부분 충족 [확인] | coverage md 12항: 6·8번만 미구현/일부. 2a5cdf9b 33곳, 84d163a9·7d49ec6f·506fab20·9b757283·4a65a72e(gate89)·0cf660e2(lock)·a2bd8ec8(Hook ACK). **lock/hash: wheel 해시 `--require-hashes` N/A(오프라인·다중 플랫폼)**. Hook ACK 는 project settings 1훅까지, 전역/관리 설정·plugin·MCP·MODS 로딩은 미증명 |
| 6 | 종결/보고(expected/packaged/installed/loaded/executed 수) | 부분 | 미접속 PC unknown 유지(8457행) · MODS 미측정 |
| S1~S3 | 12/22 statusline 표시 차이 조사 | 부분 [확인] | 복사·병합·설정 단계 kit=IFRS=ICMAI 동일(blob d2a3fa7618/7bc240d97f). 실행 단계는 캡처 PC 관측 불가 = UNKNOWN. 반올림 차이는 6.25·31.25·56.25·81.25% 만(캡처 값과 무관). ICMAI 세션 기록 이 PC에 0개 → 캡처는 다른 PC 세션 [추정]. 실제 화면 캡처 비교는 외부 PC/화면 캡처 필요 |
판정: **부분** (이미 부분 승인). 남은 항목 = 전역·plugin·MCP·MODS 실제 로딩 + 캡처 PC 실행 ACK = 외부 PC/사용자 캡처 필요, 코드만으로 종결 불가.

## 7. 060f209e83099d15 — R824 회귀시험 전체 실행 경로 분석·성능 개선 (기준 10)
증거: `060f209e_resource_admission_20261219.json` · 보고서 7196~7282행 · `r824_t01~t12_*_bench_20261222.md` · `mmap_read_bench`·`zlib_level_bench`·`fanout_counterfactual_20261222.md` · `gate_external_refs_20261222.md`.
| # | 기준 | 판정 | 근거 |
|---|---|---|---|
| 1 | 전체 임계 경로 계측 | 부분 | 7파일 254건 w1/w3 wall(647/427 vs 254/252s) · 전 구간(요청→push) 단일 계측 [미확인] |
| 2 | 비용 집중 파일 7개 분석 | 부분 | test_phase20_v10_safety 222s·test_gate_r375_b2 186s 등(보고서 7282행). 7개 전부 분해 [미확인] |
| 3 | pytest/xdist 설치 버전·loadscope/loadgroup 비교 | 부분 [미확인] | fanout_counterfactual 증거 존재(내용 이번 미재검) |
| 4 | 7계층 nodeid 중복·영향도 과다 선택 | 부분 | R375_test_layers 공유 |
| 5 | WPR/WPA 물리 I/O | 미충족 | 디스크 지연은 psutil 대체(p95 1ms·큐 p95 1). WPR 은 관리자 권한/Windows 도구 필요 [추정] |
| 6 | env_key/publish 경합·pytest.ini -v 비용 | [미확인] | |
| 7 | admission 에 디스크·자식·잠금·유휴 반영 필요성 실측 판단 | 충족 [확인] | json + 7276행: 병목은 디스크 아닌 CPU, 3워커 유지 판단 |
| 8 | SOURCE/WEB | 부분 | gate_external_refs md 존재(이번 상세 대조 안 함) |
| 9 | 변수 하나씩 ≥3회 교차·cold/warm | 미충족 | json w1_1·w1_2·w3_1·w3_2 (2회). cold/warm 분리 [미확인] |
| 10 | 효과 불명 시 원복·완료 처리 금지 | 충족 [추정] | |
판정: **부분** — 7(디스크 반영 필요성)은 충족, 3회 교차·WPR·전 구간 계측 미충족.

---
## 종합표
| key | 기준 수 | 충족/부분/미충족(대략) | 대표 증거 | 판정 | 이유 |
|---|---|---|---|---|---|
| eda0b06b | 7 | 1 / 3 / 2 (+1 미확인) | 0e8bed1d_orch_status · 9bb9e8c3_naming_inventory | 부분 | 활성 명칭 1,490 중 1,459 미변경 · 물리 전환은 승인 필요 |
| e818ff06 | 7 | 2 / 4 / 1 | 보고서 7972행 원장 대조 · 303169e9 공유 | 부분 | 원장 대조 충족, 시험 감축 실효 시간 미측정 |
| 02a6f9a5 | 7 | 1 / 2 / 3 (+1) | R375_test_layers_20261220 | 부분(약) | 매핑만 충족 · 828/72 provenance·복구는 승인 사안 |
| 20fd33ee | 7 | 1 / 4 / 2 | 20fd33ee_excluded_samples_cause · trace jsonl | 부분 | 압박 구간↔admission 연결·워커별 프로파일 잔여 |
| 303169e9 | 7(=e818 공유) | 0 / 3 / 1 | 303169e9_test_clone_20261222 | 부분 | clone 스캔만, 시간 효과 미측정 |
| e6c322c8 | 6+12+3 | 하위 12 중 9 충족/구현 | e6c322c8_coverage · statusline_isolated_render · statusline_propagation | 부분 | 전역/plugin/MCP/MODS 로딩·캡처 PC 실행은 외부 PC 필요 |
| 060f209e | 10 | 2 / 5 / 3 | 060f209e_resource_admission_20261219.json | 부분 | 3회 교차·WPR·전 구간 계측 미충족 |

7 key 모두 **종결 가능 0 / 부분 7 / 불가 0**. 코드 변경만으로 종결 가능한 잔여: eda0b06b(활성 명칭 치환·CI 탐지), 060f209e/20fd33ee(교차 3회 실측, 게이트 종료 후 단독), 303169e9(시간 측정). 외부 조건: e6c322c8(다른 PC·캡처), 02a6f9a5 #5·eda0b06b #4e(사용자 승인), 060f209e #5(WPR 관리자 권한).
