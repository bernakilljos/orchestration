# 유휴 실측 «측정 간섭» 막힘 — 착수 전 5줄 (12-25 15:5x · 세션 116ad088)

근거(실측): 15:39 유휴 실측 후보 4건(R375@8df4da0f·2f1a5cb7·ee9343bb·R354#25)을 내 상태줄 계약 시험(pytest pid 20588 · 15:27 시작) 중
`BLOCKED: 자원: CPU …` 로 기록 → `_hold_reason_audit`(request-ledger.py:2780-2797) 가 CPU 50.2% < 80% 로 무효 → `dispatch_recent_blocked`(3208-3246)
가 제외하지 않아 Stop 훅이 같은 4건을 매 턴 재안내. 리뷰 R375 3530행 요구 = «유휴 구간에만 … 게이트·개발 등 간섭 구간은 따로 표시».
80% 임계는 «바빠서 무거운 실행을 못 함» 기준이고 «측정값 오염» 기준이 아님 — 범주 빈틈.

1. 완료 조건: `BLOCKED: 측정 간섭: pid <n> (<무엇>) …` 로 기록한 후보는 그 pid 가 살아 있고 기록 때 잰 시작 시각이 같을 때만
   `dispatch_recent_blocked` 가 제외 · pid 가 끝나면 다음 Stop 에서 바로 다시 후보 · 절에 «실측·유휴·벤치·측정» 낱말이 있는 절만 인정.
2. 실패 경로: 정상(pid 종료 → 재후보) / 예외(pid 조회 실패 → 제외 안 함 = 종전 동작) / 강제 종료(pid 사라짐 → 재후보) /
   반쯤 쓴 기록(pid 없음·숫자 아님 → 무효) / 동시 실행(pid 재사용 → 기록 때 시작 시각과 다르면 무효 · 다른 세션 pid 도 같은 규칙).
3. 반례 시험(먼저 작성 · 옛 판 실패 확인): ① 살아 있는 pid + 실측 절 → 제외 ② 죽은 pid → 재후보 ③ pid 없음 → 무효
   ④ 시작 시각 다름(재사용) → 무효 ⑤ 실측 낱말 없는 일반 개발 절 + 살아 있는 pid → 무효(개발 보류 구멍 X) ⑥ pid 조회 예외 → 제외 안 함.
4. 영향받는 곳: Stop 훅 `[병렬 진행]` · tool-dispatch `_runnable_left`(같은 함수 사용) · 전파 대상 IFRS·ICMAI(같은 파일) · 다른 PC 없음(pid 는 로컬)
   · 환경 변수 `ORCH_BLOCKED_CANCEL_TTL_MIN` 상한은 그대로.
5. 이번에 안 하는 것: CPU 임계(gate_cpu_target_pct) 변경 · hold-next 기아 상한 변경 · 일반 개발 후보의 보류 허용 · 다른 범주 판정 변경.

## 독립 검토(Opus · 15:5x) = 불합격 → 2판

지적 9건 요지: ① 기록 때 `hard` 칸에 넣으면 TTL 내내 제외(:3235) → pid 종료 뒤 재후보 불가 ② 표식 «측정 간섭» 자체가 측정 낱말이라 «실측 절만» 조건이 무력 → 후보 자체가 측정 작업인지로 판정 ③ 오래 사는 pid(셸·VS Code·자기 조상)로 숨기는 구멍 ④ 시작 시각을 사유 글에 쓰면 꾸밀 수 있음 → dispatch-end 가 직접 재서 저장 ⑤ 같은 절에 CPU 낱말이 있으면 자원 대조가 먼저 무효 처리 ⑥ pid 확인은 정본 재사용 ⑦ 새 범주 대신 기존 조건 강화 ⑧ «간섭 구간 따로 표시·끊긴 표본 합산 금지» 는 측정 기록 쪽 — 안 하는 것에 명시 ⑨ 기록 때 이미 끝난 pid·Stop 비용.

1. 완료 조건: `BLOCKED: 측정 간섭: pid <Windows pid> …` 기록 때 dispatch-end 가 psutil 로 그 pid 를 직접 재서 `interferer={pid, create_time}` 를 이벤트에 저장 (사유 글의 값은 쓰지 않음 · `hard` 에 넣지 않음).
   `dispatch_recent_blocked` 는 Stop 마다 ⓐ 후보 본문(state.json runnable text · 원장 항목 text)이 측정 작업(실측·벤치·p95·ABBA·부하 비교)이고 ⓑ 그 pid 가 살아 있고 create_time 이 같을 때만 제외 · 아니면 즉시 재후보.
2. 실패 경로: 정상(pid 종료 → 다음 Stop 재후보) / 예외(psutil 없음·조회 예외 → interferer 미기록 = 제외 안 함) / 강제 종료(pid 사라짐 → 재후보) /
   반쯤 쓴 기록(pid 없음·숫자 아님 → interferer 없음) / 기록 때 이미 끝난 pid → 미기록 / 동시 실행(pid 재사용 → create_time 다름 → 재후보) /
   구멍 차단: 자기 프로세스·조상 사슬 pid → 미기록 · create_time 이 기록 시각보다 TTL(90분) 넘게 이전 → 미기록 · 명령줄에 pytest·gate-isolated·regression-gate 가 없으면 미기록(실제 무거운 시험만).
3. 반례 시험(먼저 작성 · 옛 판 실패 확인): ① 살아 있는 pytest 자식 + 측정 후보 → 제외 ② 그 자식 종료 → 재후보 ③ pid 없음 → 제외 안 함 ④ create_time 다름(재사용 모사) → 재후보
   ⑤ 측정 아닌 후보 + 살아 있는 pid → 제외 안 함 ⑥ 조상 pid(os.getppid) → 미기록 ⑦ pytest 아닌 오래 사는 프로세스 → 미기록 ⑧ psutil 조회 예외 → 제외 안 함.
4. 영향받는 곳: `_dispatch_cli` end 기록(:3438 근처) · `dispatch_recent_blocked`(:3208) · 소비처 tool-dispatch `_runnable_left`·`independent_next` · 전파 IFRS·ICMAI(같은 파일 · psutil 없으면 종전 동작) · 다른 PC 없음 · `ORCH_BLOCKED_CANCEL_TTL_MIN` 그대로.
5. 이번에 안 하는 것: 측정 기록 쪽 «간섭 구간 따로 표시·끊긴 표본 합산 금지»(측정 도구 소관 · 별도) · CPU 임계 변경 · 기아 상한(starvation_hold_max) 변경 · 일반 개발 후보 보류 허용 · `_hold_reason_audit` 범주 추가(감사는 그대로 · 이 경로는 interferer 칸만 봄).
