# R375 보완 대기 27건 — 잔여 작업량 S·M·L (2026-12-15 · 로컬 원장 · 선택기 _remaining_size 와 같은 산식)

산식: 남은 기준 수 = 필수 ∪ 기록된 하위 기준 중 verified·user_accepted·external_blocked 아닌 수 · S ≤1 · M 2~3 · L ≥4 (ORCH_REVIEW_SIZE_S_MAX·M_MAX 로 조정) · 기준 기록 없음 = M
선택 순서: 우선순위(대기 가중 포함) → 같은 순위면 S→M→L → 처음 본 순 (ai-collab-report._candidates)

| 등급 | 건수 | key |
|---|---|---|
| S | 9 | 8f39808f a3137f0e 6f0ad2d3 0faec58a 148979f9 996f622c d65df684 144a24cc 128b0e41 |
| M | 7 | 5b3bc151 791cb106 7d59cb7b e8f4c5da fb767756 476974b7 4f1cfd1e |
| L | 11 | 02e1b556 8df4da0f 80c952b2 ce4fcf09 87855695 a60ef0ea df8554c9 ac9d67bc 3fec6744 1521b7a7 8ec5eb10 |

| 등급 | key | 우선순위 | 남은/전체 | 남은 기준 |
|---|---|---|---|---|
| S | a3137f0e | N1 | 1/2 | 환경의존성원장_전수 |
| S | 0faec58a | N1 | 1/2 | PID소유권_CPU핸들commit시계열_계측부하 |
| S | 996f622c | N1 | 1/2 | 간접호출_버전_자식상속_원문범위매핑 |
| S | 128b0e41 | N1 | 1/3 | 개선후정체실측 |
| S | 6f0ad2d3 | N2 | 1/2 | capability상태_권한분리_구현시험매핑 |
| S | d65df684 | N3 | 1/4 | 상태시험매핑_상태줄웹표시증거 |
| S | 148979f9 | N4 | 1/3 | 웹관제표시 |
| S | 8f39808f | P1 | 1/2 | 독립holdout_최신성_RSS토큰 |
| S | 144a24cc | P1 | 1/3 | 복원12건_원문SHA트리대조 |
| M | 7d59cb7b | N2 | 3/3 | AUTO_DEV정책정본버전, 동적선택병렬도, 확장OFF최소확장PowerShell비교 |
| M | fb767756 | N2 | 3/3 | 정답fixture7종, ChatGPT_Claude판정대조, 오합격오불합격일치율 |
| M | e8f4c5da | N3 | 2/3 | 표시전수목록_출처조건중복비용, 공통상태모델_기본띠 |
| M | 791cb106 | N3 | 3/5 | 요약1회, 소유권확인정리, PC별버전대조 |
| M | 4f1cfd1e | N4 | 2/3 | CPU_RAM_시간분해, 통제된동일부하비교 |
| M | 476974b7 | P0 | 2/6 | 쓰기경로전수_운영예산집계, 운영예산유실중복순서집계 |
| M | 5b3bc151 | P2 | 2/3 | idle장시간_큐회수상한, 설치롤백_격리 |
| L | 3fec6744 | N4 | 4/4 | 지시ID버전ACK실행검증연결, PC별AUTO_DEV자원추세, 상태줄근거링크, 미관측UNKNOWN |
| L | 1521b7a7 | N4 | 7/7 | 동시세션AB종료초기화, 6시간활성작업, 반복해제, 알림누락, 필수Hook예외, 손상원장, 사용자중단승인대기 |
| L | ac9d67bc | N5 | 4/4 | VSCode대PowerShell_ABBA, 30분1시간8시간연속, CPU_RAM_handle추세, 16GB절감 |
| L | ce4fcf09 | P0 | 4/4 | 66차nodeid_deadline_peak결함, 동적병렬도_admission, 미측정UNKNOWN, 16GB동일작업량비교 |
| L | 87855695 | P1 | 4/4 | decisions_problem_solutions연결, 구현전사례검색, 독립승인사실만학습, holdout최초성공률 |
| L | a60ef0ea | P1 | 4/4 | AST의존성표적시험선택, 보수적검증유지, 중복과정상재시도구분, M03_06동일조건비교 |
| L | df8554c9 | P1 | 4/4 | manifest동적발견, 공통정책override분리, dryrun_diff호환성, 격리fixture실패롤백 |
| L | 8ec5eb10 | P1 | 4/4 | 동일부하전후spawn_p95_CPU_RSS, 토큰캐시유휴시간, DB큐깊이ACK지연, 동일부하전후spawn_p95_CPU_RAM |
| L | 80c952b2 | P1 | 5/5 | M02비식별20개push, M03동일부하ABBA, M04예산근거, M07격리재시작중단동시무결성, M02_20사례독립판정 |
| L | 8df4da0f | P1 | 6/6 | M02독립rubric20사례, M03질문p95개선, M04stdin_CPU_RSS, M07운영5종, Windows정상재시작동시무결성, testedtree코드해시재검증 |
| L | 02e1b556 | P2 | 5/9 | DB해시차이_운영쓰기하네스격리구분, CLI터미널복구_실화면캡처, CLI종료원인_종료코드, 비UTF8지시손실, CLI다중PC |
