# R375 잔여 판정 색인 (2026-12-17 · 긴급 지시 a5d028e4)

- 생성: `closure_index_20261217.py` · 원장 = `.ai-collab/state.json` · 게이트 = tree `779fa5c3c5f5` (pass · 실행 3090/계획 3090)
- R375 검토 항목 113건 = 완료 79 · 잔여 34 · 소비 가능한 승인 블록 0건 (review-approvals: 전부 «이미 사용됨·이미 완료»)
- 시험 통과는 기준 합격이 아니다. 판정은 ChatGPT 독립 검토 몫이다.

## 1. 승인 블록을 쓸 때 주의 — 기준 이름이 갈라진 key

원장의 요구 이름(`review_items_required`)과 근거가 기록된 이름이 다르다. 승인 블록은 **요구 이름과 기록된 이름을 모두** 담아야 소비된다(`_approval_signals`: miss = (기록 ∪ 요구) − 승인).

| key | 승인 블록에 넣을 이름 전부 | 이 중 근거 기록이 없는 요구 이름 |
|---|---|---|
| 0c626a65ae75b2e9 | 다른PC적용 · 대상버전ACK실행증거 · 실제적용확장_프로필 · 외부차단해제조건 · 원문범위_단일PC검증분리 · 이PC설정31키 | 원문범위_단일PC검증분리 · 대상버전ACK실행증거 · 외부차단해제조건 |
| 0faec58ae2ba3de9 | CPU핸들commit시계열 · MCP중계축소 · PID소유권_CPU핸들commit시계열_계측부하 · PID소유권_수명추적 · 계측자체부하 · 누락종료반례 | PID소유권_수명추적 · CPU핸들commit시계열 · 계측자체부하 · 누락종료반례 |
| 6f0ad2d3c802cb9a | 4환경행렬 · capability상태_권한분리 · capability상태_권한분리_구현시험매핑 · 구현시험매핑 · 권한부족반례 · 실제환경탐색 | capability상태_권한분리 · 실제환경탐색 · 구현시험매핑 · 권한부족반례 |
| 80c952b24a080a72 | M02_20사례독립판정 · M02비식별20개push · M03동일부하ABBA · M04예산근거 · M07격리재시작중단동시무결성 | M03동일부하ABBA · M04예산근거 · M07격리재시작중단동시무결성 |
| 8df4da0f136b7be5 | M02독립rubric20사례 · M03질문p95개선 · M04stdin_CPU_RSS · M07운영5종 · Windows정상재시작동시무결성 · testedtree코드해시재검증 | M03질문p95개선 · M04stdin_CPU_RSS · M07운영5종 · Windows정상재시작동시무결성 · testedtree코드해시재검증 |
| 8ec5eb10864db827 | DB큐깊이ACK지연 · 동일부하전후spawn_p95_CPU_RAM · 동일부하전후spawn_p95_CPU_RSS · 토큰캐시유휴시간 | 동일부하전후spawn_p95_CPU_RSS |
| 8f39808fe09f628e | BM25정확도_지연 · RSS토큰비용계측 · 독립holdout · 독립holdout_최신성_RSS토큰 · 동일조건비교_독립판정 · 최신성 | 독립holdout · 최신성 · RSS토큰비용계측 · 동일조건비교_독립판정 |
| 996f622c7f9e0b93 | spawn목록 · 간접호출_버전_자식상속_원문범위매핑 · 간접호출_자식상속 · 미관측UNKNOWN · 버전별원문범위매핑 · 실제호출그래프 | 간접호출_자식상속 · 실제호출그래프 · 버전별원문범위매핑 · 미관측UNKNOWN |
| a56dc4a293979aff | 4환경진입점20 · 네트워크시험 · 네트워크차단격리 · 외부차단구분 · 전체E2E · 전체E2E_중첩분리읽기전용동시세션행렬 · 중첩분리읽기전용동시세션행렬 | 전체E2E · 중첩분리읽기전용동시세션행렬 · 네트워크차단격리 · 외부차단구분 |
| ce4fcf092c7f898a | 16GB동일작업량비교 · 66차nodeid_deadline_peak결함 · 동적병렬도_admission · 미측정UNKNOWN | 66차nodeid_deadline_peak결함 · 미측정UNKNOWN · 16GB동일작업량비교 |

합계 10건.

## 2. 잔여 key 별 상태

| key | 충족 | 판정 요청됨 | 대기 | 외부 차단 | 남은 기준 |
|---|---|---|---|---|---|
| 02e1b556 | 6 | 1 | 0 | 2 | DB해시차이_운영쓰기하네스격리구분 · CLI터미널복구_실화면캡처 · CLI다중PC |
| 0c626a65 | 2 | 0 | 0 | 1 | 다른PC적용 |
| 0faec58a | 1 | 1 | 0 | 0 | PID소유권_CPU핸들commit시계열_계측부하 |
| 1521b7a7 | 0 | 0 | 7 | 0 | 동시세션AB종료초기화 · 6시간활성작업 · 반복해제 · 알림누락 · 필수Hook예외 · 손상원장 · 사용자중단승인대기 |
| 3fec6744 | 0 | 0 | 4 | 0 | 지시ID버전ACK실행검증연결 · PC별AUTO_DEV자원추세 · 상태줄근거링크 · 미관측UNKNOWN |
| 476974b7 | 4 | 1 | 1 | 0 | 운영예산유실중복순서집계 · 쓰기경로전수_운영예산집계 |
| 4f1cfd1e | 1 | 1 | 1 | 0 | CPU_RAM_시간분해 · 통제된동일부하비교 |
| 52603ca4 | 2 | 0 | 1 | 0 | 독립검토 |
| 5b3bc151 | 1 | 0 | 2 | 0 | 설치롤백_격리 · idle장시간_큐회수상한 |
| 6c231a9e | 3 | 0 | 0 | 2 | 동일크기시각변경_provenance · Git출처검증 |
| 6f0ad2d3 | 1 | 1 | 0 | 0 | capability상태_권한분리_구현시험매핑 |
| 7131114a | 2 | 1 | 0 | 2 | 대상발견호환성dirty검사 · 수신ACK · 설정적용실행검증 |
| 791cb106 | 4 | 0 | 0 | 1 | PC별버전대조 |
| 7ae27bbd | 0 | 0 | 1 | 0 | 독립판정 |
| 7d59cb7b | 0 | 0 | 3 | 0 | AUTO_DEV정책정본버전 · 동적선택병렬도 · 확장OFF최소확장PowerShell비교 |
| 80c952b2 | 1 | 0 | 1 | 0 | M02_20사례독립판정 |
| 87855695 | 0 | 0 | 4 | 0 | decisions_problem_solutions연결 · 구현전사례검색 · 독립승인사실만학습 · holdout최초성공률 |
| 8df4da0f | 0 | 0 | 1 | 0 | M02독립rubric20사례 |
| 8ec5eb10 | 0 | 0 | 3 | 0 | 동일부하전후spawn_p95_CPU_RAM · 토큰캐시유휴시간 · DB큐깊이ACK지연 |
| 8f39808f | 1 | 1 | 0 | 0 | 독립holdout_최신성_RSS토큰 |
| 996f622c | 1 | 1 | 0 | 0 | 간접호출_버전_자식상속_원문범위매핑 |
| a3137f0e | 1 | 1 | 0 | 0 | 환경의존성원장_전수 |
| a56dc4a2 | 1 | 0 | 1 | 1 | 전체E2E_중첩분리읽기전용동시세션행렬 · 네트워크시험 |
| a60ef0ea | 0 | 0 | 4 | 0 | AST의존성표적시험선택 · 보수적검증유지 · 중복과정상재시도구분 · M03_06동일조건비교 |
| ac9d67bc | 0 | 0 | 4 | 0 | VSCode대PowerShell_ABBA · 30분1시간8시간연속 · CPU_RAM_handle추세 · 16GB절감 |
| b30b3fbf | 0 | 0 | 0 | 1 | PNG캡처 |
| ce4fcf09 | 0 | 1 | 0 | 0 | 동적병렬도_admission |
| d65df684 | 3 | 1 | 0 | 0 | 상태시험매핑_상태줄웹표시증거 |
| df8554c9 | 0 | 0 | 4 | 0 | manifest동적발견 · 공통정책override분리 · dryrun_diff호환성 · 격리fixture실패롤백 |
| e48a2308 | 0 | 0 | 0 | 1 | PC별적용증거 |
| e94a469f | 2 | 0 | 0 | 1 | 독립주체인증_기준없음호환 |
| ed50aa60 | 1 | 0 | 0 | 1 | 다중PC충돌방지 |
| fb767756 | 0 | 0 | 3 | 0 | 정답fixture7종 · ChatGPT_Claude판정대조 · 오합격오불합격일치율 |
| fc9d6559 | 1 | 0 | 3 | 1 | 창생성이벤트계측 · 상황별검증 · 동일부하전후창수 · 3대PC적용 |

## 3. 1521b7a7 기준 7개 → 시험 → 게이트 실행 결과

2331 판정의 «최신 실행 결과 연결» 잔여를 채운다. 결과 열은 위 게이트의 실행 nodeid 목록에서 읽었다.

| 기준 | 시험 | 결과 |
|---|---|---|
| 동시세션AB종료초기화 | `test_r375_1521_session_lifecycle_20261214.py::test_session_clear_does_not_affect_other_session` | 1건 passed |
| 동시세션AB종료초기화 | `test_r375_1521_session_lifecycle_20261214.py::test_gate_filters_by_session_id` | 1건 passed |
| 동시세션AB종료초기화 | `test_r375_1521_session_lifecycle_20261214.py::test_gate_other_session_only_open_passes` | 1건 passed |
| 동시세션AB종료초기화 | `test_r338_background_wait.py::test_candidate_started_by_another_session_is_not_offered` | 1건 passed |
| 6시간활성작업 | `test_r375_1521_session_lifecycle_20261214.py::test_stale_ledger_6h_old_unmodified_passes` | 1건 passed |
| 6시간활성작업 | `test_r338_background_wait.py::test_old_ledger_still_blocks_owner_session_but_not_others` | 1건 passed |
| 반복해제 | `test_r375_1521_session_lifecycle_20261214.py::test_gate_loop_exceeds_allows_stop_after_max` | 1건 passed |
| 반복해제 | `test_r375_stop_reentry_20261215.py::test_repeat_without_progress_stops` | 1건 passed |
| 반복해제 | `test_r338_background_wait.py::test_no_progress_is_bounded_and_progress_or_new_turn_resets` | 1건 passed |
| 알림누락 | `test_r338_background_wait.py::test_failed_cancelled_lost_notice_and_resumed_session` | 1건 passed |
| 알림누락 | `test_r338_background_wait.py::test_official_background_tasks_field_preferred` | 1건 passed |
| 필수Hook예외 | `test_hook_resource_r375.py::test_required_stop_gate_without_verdict_blocks_once_then_passes_with_warning` | 1건 passed |
| 손상원장 | `test_r375_1521_session_lifecycle_20261214.py::test_corrupt_ledger_recovered_and_preserved` | 1건 passed |
| 손상원장 | `test_r375_ledger_corrupt_recovery_20261213.py::test_minor_damage_does_not_drop_items_or_reuse_id` | 4건 passed |
| 손상원장 | `test_r375_ledger_corrupt_recovery_20261213.py::test_lone_surrogate_add_saved_not_silent_success` | 1건 passed |
| 사용자중단승인대기 | `test_r375_stop_reentry_20261215.py::test_user_stop_request_is_respected` | 1건 passed |
| 사용자중단승인대기 | `test_r338_background_wait.py::test_unrelated_session_and_user_stop_are_respected` | 1건 passed |
| 사용자중단승인대기 | `test_r375_stop_reentry_20261215.py::test_p0_blocked_with_evidence_or_approval_is_not_nagged` | 1건 passed |
| 사용자중단승인대기 | `test_r335_report_mode.py::test_latest_user_instruction_changes_contract` | 1건 passed |

미충족으로 남긴 것: 실제 Windows 화면에서 «보고→잔여 실행→검증→완료» 흐름과 상태줄 대조(화면 캡처 차단 · b30b3fbf 와 같은 조건), 시간·CPU·RAM·토큰 전후 실측(게이트가 없는 구간 필요).
