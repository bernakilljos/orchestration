# R375 · 회귀 중 독립 개발 미실행 재발 — 원인 실측·수정 (d26ffd4f GATE-DEVELOPMENT-RESERVE · Q01/Q05/Q06)

작성 2026-12-15 · 대상 키: 128b0e41 · ce4fcf09 · d65df684 · 996f622c · e8f4c5da · 신규 R/엔진 없음

## 1. 끊긴 지점 (실측 · [확인])

| 단계 | 실측 | 근거 |
|---|---|---|
| 게이트 자원 | 일꾼 10 → commit 95.5%(24.54/25.69GB) · `memory_admission.level=blocked` | 15:4x `repair_sandbox.memory_admission()` 출력 |
| 실제 배정 | 15:51:04 승인된 996f 개발 배정 시도 → `고비용 신규 배정 거부 — 메모리 blocked` | `request-ledger.py dispatch-start R375@996f622c --lane dev` |
| 다음 작업 안내 | `independent_next` 가 blocked 에서 "" (ebd8c22f 계약) → Stop 허용 · 화면엔 아무 표시 없음 | request-ledger.py independent_next |
| 오늘 배정 기록 | 103건 중 hold 73 · blocked 10 · dev start 1 · dev end done 2 | `.claude/state/dispatch-log.jsonl` 집계 |

원인 분류 (지시 7번):
- **자원 과점유 [확인]**: `_gate_workers` 가 CPU·물리 여유만 보고 commit 은 시작 % 만 확인 · 개발 몫 예약 없음 → 게이트가 차단선(90%) 위로 commit 을 채움.
- **실행 계약 위반(Claude) [확인]**: «게이트 중 시험 금지» 교훈을 «게이트 중 개발 보류» 로 넓혀 적용 · 후보 대량 보류(hold 73).
- **실제 배정 누락 [확인]**: 안내는 문구뿐이고 배정(dispatch-start)으로 이어지지 않음 · blocked 에선 배정 자체가 거부.
- **Hook 조기 종료(표시 없음) [확인]**: blocked 멈춤이 정당하더라도 «멈췄다» 는 사실이 기록·표시되지 않아 유휴와 구분 불가.
- 기존 수정 미반영·후보 오분류: C(측정 정규식)·D(cmd_gate 조기 통과)는 게이트 bj3lwb4j9 묶음 안 (12-15 STOP-REENTRY).

## 2. 수정 (작업본 · 게이트 뒤 표적 시험 → 다음 묶음 게이트)

1. `lib/independent_verifier._gate_workers` — 개발 몫(정책 `gate_dev_reserve_lanes` × admission 작업당 예상 × 여유 계수)과 물리 하한을 먼저 빼고, 남은 물리 여유와 «commit 차단선(block_pct) 아래 여유» 중 작은 쪽으로 일꾼 수 결정 (d26ffd4f ②안 · 새 스케줄러 없음 · 값은 기존 정책/admission 에서).
2. `request-ledger._note_dev_pause` — blocked 로 멈춘 구간을 dispatch-log `pause`/`resume(분)` 로 기록 · Stop 통과 때 `systemMessage` 로 «[개발 중지] 메모리 부족 — HH:MM 부터 N분째 · 재개 조건 commit ≤ 75%» 표시 (사용자 12-15 «메모리 부족으로 개발 중지 로 표현») · 계속 개발 안내는 여전히 없음(ebd8c22f 유지).
3. 시험: `test_gate_parallel_measure_20261214::test_d26f_dev_reserve_caps_workers_by_commit_below_block_line` (종전 코드 = 9 · 수정 = 3) · 기존 기대값 4→2 갱신(개발 몫 반영 · lanes=0 이면 3) · `test_r375_stop_reentry_20261215` 2건 추가.

## 3. 게이트 중 실제 개발 타임라인 (게이트 bj3lwb4j9 · 고정 트리 afb576a7eaca)

| 시각 | 사건 |
|---|---|
| 15:3x | 사용자 VBS 1안 승인 수신 → 후보 996f 선택 |
| 15:40~15:45 | 공통 숨김 실행 개발: `.claude/scripts/run-hidden.vbs`(신규) · `setup/modules/_task-run-hidden.ps1`(신규) · 설치 모듈 5곳 호출 1줄씩 |
| 15:46 | 원인 조사 착수 (d26ffd4f 수신) |
| 15:48~15:50 | `_gate_workers` 개발 몫 예약 + 정책 키 + 표적 시험 |
| 15:51 | 996f 개발 배정 거부 실측 (위 1번) |
| 15:52~15:55 | 개발 중지 기록·표시 + 시험 2건 |
| 15:5x | 스테이징 트리 재확인 `git write-tree` = afb576a7eaca (게이트 고정 트리 불변) · 스테이징 11파일 그대로 |

[미확인] 표적 시험 실행 — 게이트 중 commit 95% 라 지금 돌리면 게이트 결과 오염(오늘 오전 재발 사례) → 게이트 종료 직후 실행.

## 4. 996f 공통 숨김 실행 (사용자 1안 승인)

- 기존 `run-external-watchdog.vbs`(SW_HIDE=0 · Wait=True · 종료 코드 전달)를 일반화한 `run-hidden.vbs <대상> [인자…]` 1개 · 모듈별 VBS 없음.
- 등록 방식·주기·계정·권한·활성 여부는 그대로: 각 모듈이 기존대로 schtasks 등록 → `_task-allow-battery.bat` 와 같은 사후 패턴으로 `_task-run-hidden.ps1` 이 동작(Execute/Arguments)만 `wscript.exe //B //NoLogo run-hidden.vbs "<원래 대상>" <원래 인자>` 로 감쌈 · 이미 wscript 면 건너뜀(중복 감싸기 X) · `-Revert` 롤백 · VBS 없으면 바꾸지 않음(exit 4) · NO-SCHTASKS 존중.
- 경로·Python 은 동적(모듈이 TARGET/PROJECT_ROOT·`where python` 으로 정한 값 그대로) · 한글·공백 경로는 따옴표로 전달 · 실패 rc·대상 없음은 `.claude/logs/run-hidden.log`(UTF-8) 1줄.
- 사용자가 직접 연 터미널·관리자 승인 창은 대상 아님 (예약 작업 동작만 바꿈) · 다른 PC 설정 변경·강제 전파 없음 (다음 설치부터).
- [미확인] 실제 예약 작업 왕복 시험(임시 작업 등록→감싸기→실행 rc→롤백→삭제) · 한글·공백 경로 · 하위 프로세스 창 — 게이트 뒤 단독.

## 5. e8f4 기본 띠 출처 역추적 (사용자 12-15 결정)

- 기본 띠 문구 첫 등장: 리뷰 b9dec505 (12-04 16:02) «92차 사용자 승인» 절 3번 (`.ai-collab/reviews/R375.md:926`).
- 같은 시기 사용자 원문(orca.db conversations 12-03~04): «띠 한줄더 추가(프로젝트명)» · «띠 4줄 push» · «하드웨어 % 옆 push 시각» — 이미 구현·push. PC/실행 모드·ACK·단계/차단/다음 행동·접기/확장 선택 설정은 원문에 없음 → 검토자 자체 확장.
- 원장: `공통상태모델_기본띠` = pending + 위 근거 · USER-DECISION 절 등록 시 user_accepted(범위 제외) 로 종결 요청 · 상태줄 동결 유지 · 웹 공통 상태 모델은 계속.

## 6. 동일 유형 전수 대조 (지시 3번 · 1차)

열린 R375 항목 32건의 출처 절 표기. «사용자 승인 표기» 절도 e8f4 처럼 검토자 확장이 섞일 수 있어 사용자 원문 대조가 필요 · 이번 1차는 절 표기 기준 분류 [확인] · 항목별 사용자 원문 대조는 [미확인].
판정 요청: 아래 «검토자 작성 절» 항목 중 사용자 요청이 아닌 것은 제안으로 내리고 종결 조건에서 제외할지 독립 판정.

| 항목 | 출처 절 | 절 표기 | 열린 기준 |
|---|---|---|---|
| 7ae27bbd | 미측정 7개 (먼저 기준선 확정) (줄 595) | 검토자 작성 절 | 독립판정 |
| 02e1b556 | 미측정 7개 (먼저 기준선 확정) (줄 599) | 검토자 작성 절 | DB해시차이_운영쓰기하네스격리구분, CLI종료원인_종료코드, 비UTF8지시손실 |
| 5b3bc151 | 미측정 7개 (먼저 기준선 확정) (줄 600) | 검토자 작성 절 | idle장시간_큐회수상한, 설치롤백_격리 |
| 8df4da0f | 미측정 7개 (먼저 기준선 확정) (줄 625) | 검토자 작성 절 | M02독립rubric20사례, M03질문p95개선, M04stdin_CPU_RSS, M07운영5종, Windows정상재시작동시무결성, testedtree코드해시재검증 |
| 80c952b2 | 미측정 7개 (먼저 기준선 확정) (줄 636) | 검토자 작성 절 | M02비식별20개push, M03동일부하ABBA, M04예산근거, M07격리재시작중단동시무결성, M02_20사례독립판정 |
| ce4fcf09 | 미측정 7개 (먼저 기준선 확정) (줄 674) | 검토자 작성 절 | 66차nodeid_deadline_peak결함, 동적병렬도_admission, 미측정UNKNOWN, 16GB동일작업량비교 |
| 87855695 | 미측정 7개 (먼저 기준선 확정) (줄 675) | 검토자 작성 절 | decisions_problem_solutions연결, 구현전사례검색, 독립승인사실만학습, holdout최초성공률 |
| a60ef0ea | 미측정 7개 (먼저 기준선 확정) (줄 676) | 검토자 작성 절 | AST의존성표적시험선택, 보수적검증유지, 중복과정상재시도구분, M03_06동일조건비교 |
| 8f39808f | 미측정 7개 (먼저 기준선 확정) (줄 677) | 검토자 작성 절 | 독립holdout_최신성_RSS토큰 |
| df8554c9 | 미측정 7개 (먼저 기준선 확정) (줄 678) | 검토자 작성 절 | manifest동적발견, 공통정책override분리, dryrun_diff호환성, 격리fixture실패롤백 |
| a3137f0e | 88차 실행 기준 명확화 — 전 기능 환경 독립성 합격 게이트 (줄 842) | 검토자 작성 절 | 환경의존성원장_전수 |
| 6f0ad2d3 | 88차 실행 기준 명확화 — 전 기능 환경 독립성 합격 게이트 (줄 843) | 검토자 작성 절 | capability상태_권한분리_구현시험매핑 |
| a56dc4a2 | 88차 실행 기준 명확화 — 전 기능 환경 독립성 합격 게이트 (줄 845) | 검토자 작성 절 | 전체E2E_중첩분리읽기전용동시세션행렬 |
| 0faec58a | 90차 실행 우선순위 — 협업 수신 공백부터 해결 (줄 893) | 검토자 작성 절 | PID소유권_CPU핸들commit시계열_계측부하 |
| 148979f9 | 90차 실행 우선순위 — 협업 수신 공백부터 해결 (줄 896) | 검토자 작성 절 | 웹관제표시 |
| ac9d67bc | 90차 실행 우선순위 — 협업 수신 공백부터 해결 (줄 897) | 검토자 작성 절 | VSCode대PowerShell_ABBA, 30분1시간8시간연속, CPU_RAM_handle추세, 16GB절감 |
| 996f622c | 91차 P0 추가 검토 — 반복 콘솔 창·오류 팝업 및 기존 안전장치 실효성 (줄 903) | 검토자 작성 절 | 간접호출_버전_자식상속_원문범위매핑 |
| 791cb106 | 91차 P0 추가 검토 — 반복 콘솔 창·오류 팝업 및 기존 안전장치 실효성 (줄 905) | 검토자 작성 절 | 요약1회, 소유권확인정리 |
| fc9d6559 | 91차 P0 추가 검토 — 반복 콘솔 창·오류 팝업 및 기존 안전장치 실효성 (줄 906) | 검토자 작성 절 | 창생성이벤트계측, 상황별검증, 동일부하전후창수 |
| 7d59cb7b | 91차 사용자 추가 검토 — 3대 PC 공통 자동개발 기본 프로필 및 자동 전파 (줄 912) | 사용자 승인 표기 | AUTO_DEV정책정본버전, 동적선택병렬도, 확장OFF최소확장PowerShell비교 |
| 7131114a | 91차 사용자 추가 검토 — 3대 PC 공통 자동개발 기본 프로필 및 자동 전파 (줄 913) | 사용자 승인 표기 | 대상발견호환성dirty검사 |
| e8f4c5da | 92차 사용자 승인 — MODS·statusline·웹 관제 공통 상태 및 조건 보완 (줄 926) | 사용자 승인 표기 | 표시전수목록_출처조건중복비용, 공통상태모델_기본띠 |
| 3fec6744 | 92차 사용자 승인 — MODS·statusline·웹 관제 공통 상태 및 조건 보완 (줄 927) | 사용자 승인 표기 | 지시ID버전ACK실행검증연결, PC별AUTO_DEV자원추세, 상태줄근거링크, 미관측UNKNOWN |
| 1521b7a7 | P0 기존 기능 실효성 재검증 — Stop/Hook/원장 생명주기 (2026-12-04 사용자 승인) (줄 951) | 사용자 승인 표기 | 동시세션AB종료초기화, 6시간활성작업, 반복해제, 알림누락, 필수Hook예외, 손상원장, 사용자중단승인대기 |
| fb767756 | AI-QUALITY-45 — 기존 AI 역량 검증 보완 (2026-12-04 사용자 승인) (줄 978) | 사용자 승인 표기 | 정답fixture7종, ChatGPT_Claude판정대조, 오합격오불합격일치율 |
| d65df684 | 2026-12-04 21:09 독립 검토 — 38b271c6 보고 및 69ee13fb 후속 구현 (줄 993) | 독립 검토(검증 지적) | 상태시험매핑_상태줄웹표시증거 |
| 476974b7 | 2026-12-05 사용자 합의: 동적 자율 실행 및 FIFO 기록 (기존 과제 통합) (줄 1113) | 사용자 승인 표기 | 쓰기경로전수_운영예산집계, 운영예산유실중복순서집계 |
| 8ec5eb10 | 2026-12-05 사용자 합의: 동적 자율 실행 및 FIFO 기록 (기존 과제 통합) (줄 1114) | 사용자 승인 표기 | 동일부하전후spawn_p95_CPU_RSS, 토큰캐시유휴시간, DB큐깊이ACK지연, 동일부하전후spawn_p95_CPU_RAM |
| 144a24cc | 2026-12-06 10:21 KST 독립 검토 — 9c7a7961 (줄 1265) | 독립 검토(검증 지적) | 복원12건_원문SHA트리대조 |
| 128b0e41 | P0 최우선 사용자 직접 지시 — 2026-12-06 진척 정체 해소 (PRIORITY-CLOSURE-20261206) (줄 1293) | 사용자 승인 표기 | 개선후정체실측 |
| 4f1cfd1e | P0 최우선 사용자 직접 지시 — 2026-12-06 진척 정체 해소 (PRIORITY-CLOSURE-20261206) (줄 1296) | 사용자 승인 표기 | CPU_RAM_시간분해, 통제된동일부하비교 |
| 52603ca4 | 기존 기준 미충족 또는 독립 증거 미확인 (새 key 금지) (줄 1442) | 검토자 작성 절 | 독립검토 |

## 7. 8785 실제 운영 연결 실측 (12-15 · 읽기 전용)

- 운영 경로 [확인]: UserPromptSubmit → `.claude/hooks/prompt/inject_experience.py` 가 `orca.db.problem_solutions` 조회(48·59줄) → 등급 표기 `[검증완료 ✅ 독립 승인 key@sha]`(verified + experience_approval) / `[근거 있는 후보 · 독립 승인 없음]`(evidence) (150~160줄) · 노출 시 hit_count 증가(128줄).
- 운영 DB [확인]: problem_solutions 160건 · 한 번 이상 노출 88건 (hit_count>0 · 노출 수 = 효과 아님 · R344).
- 이 세션 실제 주입 관측 [확인]: 프롬프트마다 1~2건 주입 · 관측된 주입 전부 «근거 있는 후보 · 독립 승인 없음» (ff2a1c94·8a72d9ff·50c9f216·94aba549·7ef6da10 등) · «검증완료» 0건 → 독립 승인된 경험이 실제 재사용된 사례는 이번 관측 범위에서 0 (후보는 참고로만 표기돼 사실로 오인되지 않음).
- 잔여 [미확인]: 독립 승인 경험이 생긴 뒤 구현 전 검색 → 적용 → 결과(mark-applied) 까지의 실제 1회 · holdout 최초 성공률(2334 기준 UNKNOWN 유지).

## 8. 게이트 afb576a7 결과 · CPU 개발 몫 (12-15 16:10)

- 결과 [확인]: blocked · 3 failed / 2926 passed / 15 skipped (36분37초) + 시간 민감 직렬 14 passed · 신규 회귀 0 · 기준선 0 · 3건 모두 전체 실행에서만 실패, 같은 조건 표적 재시험(작업 트리·기준선) 통과 = 부하 의존 (통과로 보지 않음).
  - test_r354_collab_queue.py::test_fault_github_unreachable_then_recover_exactly_once
  - test_r375_90_web_control_20261214.py::test_loopback_token_host_origin
  - test_render_motion_r375.py::test_real_render_sample_is_deterministic_and_probed
- 원인 [확인]: CPU 90%↑ 표본 173/481 · 포화 때 상위 MsMpEng(10~15%) · 같은 시각 Claude 가 표적 시험(게이트 중 개발) 실행 → 시간 민감 시험 시간 초과. 메모리 개발 몫만 넣고 CPU 개발 몫이 없었던 것이 빠진 부분 (d26ffd4f 는 CPU·RAM·commit 함께 요구).
- 기존 적응 학습 동작 [확인]: R824 2단계 `timing_sensitive_tests` 가 3건을 자동 학습 (한 회차 3 ≤ 상한 10) → 다음 게이트부터 병렬 단계 제외·직렬 격리 (확인: 학습 목록 10건에 3건 포함).
- 보완(작업본): 정책 `gate_dev_reserve_threads_per_lane` — 개발 lane 당 스레드를 CPU 일꾼 예산에서 먼저 뺌 (0 = 종전).
- 기각: timeout 증가·실패 시험 삭제·단언 완화·일꾼 고정 수 (지시 금지 사항).

## 9. .vbs 문법 검사 (게이트 be0bdc5a 거부 → 보완) · 발견

- 게이트 be0bdc5a [확인]: «문법 검사기가 없어 확인 못 한 변경 파일 1건 — run-hidden.vbs» 로 시험 전 거부 (R256 계약: 검사기 없음 = 미검증 · 정상 동작).
- 보완: `lib/independent_verifier.vbs_syntax_problem` — 임시 사본의 첫 실행 문장 자리에 `WScript.Quit 0` 을 넣어 cscript 로 컴파일만 확인 (VBScript 는 전체 컴파일 후 실행 → 원래 문장 실행 0 · UAC·파일 쓰기 부작용 0). 시험 test_vbs_syntax_check_without_running (결함 주입 «End If 누락» = 오류 · 실행됐다면 생겼을 marker 없음 확인).
- 발견 [확인 · 범위 밖 기록]: 기존 `.claude/scripts/run-watchdog-silent.vbs:30` «Expected end of statement» 컴파일 오류 — watchdog-start.bat 의 숨김 실행 2단계가 지금까지 동작하지 못했을 수 있음 · 이번 변경 아님 · 수정은 판정 후.
