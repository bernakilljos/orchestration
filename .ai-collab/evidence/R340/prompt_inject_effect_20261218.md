# R340#2 프롬프트 훅 주입 항목별 효과 측정 (2026-12-18)

## 판단
훅 본문은 줄이지 않는다. 줄일 대상은 주기 반복 프롬프트에 붙는 주입이다.
- [확인] 주입 576회 · 1,474,826자 중 1,319,375자(89%)가 20분 주기 cron 프롬프트에 붙었다. 사용자 입력 분류는 70회 · 91,986자(6% · 평균 1,314자)다.
- [확인] 주기 프롬프트용 제외 장치(`prompt/_common.py` 의 `[LOOP]` 판정)는 이미 있으나, 해당 cron 문구가 `[LOOP] ` 로 시작하지 않아 걸리지 않았다.
- [확인] 이 cron 주입은 12-10 이 마지막이다 (12-13 · 12-17 은 0건).
- 조치: 같은 cron 을 다시 만들 때 문구를 `[LOOP] ` 로 시작한다. 코드 변경 없음.

## 한계
- 일치율은 «주입문이 이름을 댄 파일·명령이 다음 프롬프트 전 도구 호출에 나왔는가» 로, 말투·판단에 준 영향은 [미측정] 이다. 일치 0 이 효과 없음의 증명은 아니다.
- «새로 쓰기 시작» 도 인과가 아니라 시간 순서다.
- 이 PC 에 남은 14일 이내 대화 기록 3개만 대상이다. «사용자 입력» 에는 다른 세션 메시지·한도 해제 안내가 일부 섞여 있다.
- 종전 54K자/일(R340 보고)과는 집계 범위가 달라 증감으로 비교하지 않는다.

## 출처별
```
주기 반복(cron) 452 회 1319375 자 89% 평균 2918
사용자 입력 70 회 91986 자 6% 평균 1314
백그라운드 완료 알림 52 회 61921 자 4% 평균 1190
압축 뒤 이어가기 2 회 1544 자 0% 평균 772
```

## 항목별
```
기록 3 주입 576 글자 1474826 일평균 122902 {'2026-11-29': 230319, '2026-11-30': 71016, '2026-12-01': 4717, '2026-12-03': 119055, '2026-12-04': 273215, '2026-12-05': 62453, '2026-12-07': 133326, '2026-12-08': 213996, '2026-12-09': 206247, '2026-12-10': 106055, '2026-12-13': 47611, '2026-12-17': 6816}
횟수|글자|비중|이름있고 뒤에 도구있음|일치|새로 쓰기 시작|머리
347|198339|13.4%|184|5|4|## 관련 이전 대화 (자동 조회 - DB) || ## 관련 이전 대화 (자동 조회 - DB) / - [8df52304#865 user] C:\work\orchestration_v1 에서 git fetch 후 origin/main 에 새 커밋이 있
280|139160|9.4%|143|0|0|[대상 확정 REQUIRED — #순위] || [대상 확정 REQUIRED — 0순위] / ★ 첫 응답 첫 줄 형식 (매 지시 필수): 대상: <path> (kit/설정/target/글로벌) — 바로 진행 (틀리면 사용자가 정정 · 확인 기다리
390|125200|8.5%|234|38|33|[협업 폴더 미처리 · 대기 루프 꺼짐 · #분 전 확인] || [협업 폴더 미처리 · 대기 루프 꺼짐 · 1분 전 확인] / - 리뷰 R375: 판정 changes_requested → 지적 사항 수정·시험·push·보고 (`.ai-collab/reviews/
400|120507|8.2%|189|7|6|## 관련 세션 요약 || ## 관련 세션 요약 / - [8df52304] user:C:\work\orchestration_v1 에서 git fetch 후 origin/main 에 새 커밋이 있으면 git pull (CLAU
280|89040|6.0%|0|0|0|[auto-planner ENFORCED] || [auto-planner ENFORCED] / 사용자 메시지에 작업 지시-결함 지적-점검 키워드 감지. 5단계 의무 발동: / 1) 전수조사 — 인접 시스템-전역까지 모든 위치 훑기 (단일 후보로 
251|75573|5.1%|120|0|0|[#중 재사용 ★# commit] 유사 과거: 'git pul || [4중 재사용 ★10 commit] 유사 과거: 'git pull하고 전파해 This session is being continued fro...' → '...'\n[4중 재사용 ★10 memory
300|68683|4.7%|155|0|0|[감정-상황 자동 매핑] || [감정-상황 자동 매핑] / [install 언급] -> install 순서 (kit 편집 -> commit -> sync -> install -> 검증). pre-install-lock.sh 감지
305|65842|4.5%|145|1|0|[Memory 자동 recall — kw=키워드 / rag=의 || [Memory 자동 recall — kw=키워드 / rag=의미] 관련 학습 (재발 방지): / - (kw) ?? .claude/hooks/force-restart-stale-watchdog.sh.
271|53658|3.6%|134|0|0|★ 대응: || ★ 대응: /   1) 지금까지 대응이 부족했는지 인정 /   2) /explainlikeim5 톤으로 재설명 (고급 용어 금지 · 비유 우선) /   3) /loop 자동 발동 검토 (반복 작업 
87|50675|3.4%|66|0|0|## 재사용 가능한 해결책 (자동 조회) || ## 재사용 가능한 해결책 (자동 조회) / - [commit - ★10] 문제: git pull하고 전파해 This session is being continued from a previous c
331|49996|3.4%|184|8|6|[SUGGEST] 관련 skill/tool 참고 (R# · 자 || [SUGGEST] 관련 skill/tool 참고 (R337 · 자동 실행 아님): /   - guide.txt + CLAUDE.md + settings.json 3-set 준수
278|46982|3.2%|139|0|0|★ 매핑 SoT: plugins/exec_orch/skills || ★ 매핑 SoT: plugins/exec_orch/skills/user-emotion-auto-response.md / ★ 개별 감지 hook: detect-deflection.sh (회피), de
280|44800|3.0%|0|0|0|금기: || 금기: / - 대상 확정 없이 실행 착수 (0순위 위반) / - 부분 처리 (한 파일만 보고 답변) / - 검증 X 하고 완료 보고 / - 사용자에게 결정 떠넘기기 (크리티컬 5가지 외) / - 회
272|32368|2.2%|136|0|0|★ 상세 카탈로그: docs/install/README.md  || ★ 상세 카탈로그: docs/install/README.md § Section 4 / ★ 사용자 지시가 여러 단계면 위 command 로 통합 제안 — 사용자가 몰라서 놓치지 않도록 (2026-08
282|30442|2.1%|0|0|0|[중복 요청 감지 — 유사도 # 키워드 · #회+ 반복] || [중복 요청 감지 — 유사도 3 키워드 · 3회+ 반복] / ★ 자동 발동: /explainlikeim5 (5살 톤·일상 비유·짧게 재설명). 사용자가 못 알아들어서 반복 중 = 설명 방식 결함.
271|28455|1.9%|134|0|0|관련 룰: .claude/rules/user-emotion.m || 관련 룰: .claude/rules/user-emotion.md (3회+ → explainlikeim5) /          .claude/rules/consistency.md § 기준 일관성
161|26791|1.8%|45|0|0|[사용량 위임 L#] 세션 #% · 주간 #% ≥ #% (주간 || [사용량 위임 L1] 세션 49% · 주간 93% ≥ 90% (주간 기준) — 구현·리팩터·단순 반복은 codex 로 넘겨라 — task-instruction.md 작성 후 `python .clau
290|24650|1.7%|0|0|0|(관련 있을 때만 적용 · 단어 일치만으로 실행·위임하지 않음 || (관련 있을 때만 적용 · 단어 일치만으로 실행·위임하지 않음 — execution-contract §7 · R337 · 종전 '지금 즉시 반영-실행')
277|23185|1.6%|139|0|0|[효율화 제안 — 이렇게 하면 줄일 수 있습니다] || [효율화 제안 — 이렇게 하면 줄일 수 있습니다] / ★ /exec_orch - /godmode - /orcauto-start - /exec_status
280|22680|1.5%|0|0|0|[MoE 자동] Claude 직접 처리 (기본 — 설계-복잡  || [MoE 자동] Claude 직접 처리 (기본 — 설계-복잡 추론-결정-도구 호출은 Claude (Extended Thinking 1M ctx))
51|14586|1.0%|26|2|2|[규칙 리마인드 — #번째 프롬프트] || [규칙 리마인드 — 10번째 프롬프트] / 0. **대상 확정 우선** — 첫 응답 첫 줄에 "대상: <path>" 명시. kit/설정/target/글로벌 4갈래. 확정 전 grep-Read-Edi
34|11709|0.8%|28|0|0|[#중 추천 · 최근 #turn 패턴] /guard-save( || [2중 추천 · 최근 10turn 패턴] /guard-save(1) · /exec_status(1)\n[4중 재사용 ★10 commit] 유사 과거: 'git pull하고 전파해 This sessi
280|8960|0.6%|143|0|0|자동 발동 트리거: auto-planner.md skill || 자동 발동 트리거: auto-planner.md skill
62|8385|0.6%|0|0|0|<system-reminder> || <system-reminder> / <tools-used-before-summary>Ar / - [fc1e95b7#505 assistant] 대상: C:\work\orchestration_v1 · 
58|7292|0.5%|57|1|1|[대기 루프 꺼짐 (표시 없음) · 협업 미처리 없음 (#분  || [대기 루프 꺼짐 (표시 없음) · 협업 미처리 없음 (19분 전 확인)] / → `python -X utf8 .claude/scripts/ai-collab-report.py wait --inter
43|7204|0.5%|18|0|0|[사용량 위임 L#] 세션 #% · 주간 #% ≥ #% (세션 || [사용량 위임 L2] 세션 97% · 주간 63% ≥ 95% (세션 기준) — 구현·리팩터·단순 반복 → codex, 검증·문서·대량 조사 → gemini (task-instruction.md 필수
23|6795|0.5%|21|0|0|[#중 추천 · 최근 #turn 패턴] /exec_status || [2중 추천 · 최근 10turn 패턴] /exec_status / [5중 외부신호] git unstaged 18건 ≥ 10 → /validate·/sec-scan 후 commit 묶기 권장 / [
18|5715|0.4%|18|0|0|[#중 추천 · 최근 #turn 패턴] /install-mcp || [2중 추천 · 최근 10turn 패턴] /install-mcp · /sec-scan · /exec_status / [5중 외부신호] git unstaged 39건 ≥ 10 → /validate·/
2|3716|0.3%|1|0|0|{"hookSpecificOutput":{"hookEventN || {"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"[대상 확정 REQUIRED — 0순위]\n★ 첫 응답 
6|2641|0.2%|3|0|0|[Memory 자동 recall] 관련 학습 (재발 방지): || [Memory 자동 recall] 관련 학습 (재발 방지): / - (kw) CMD가 실행하는 .bat/.cmd 파일은 ASCII 전용 — 한글 주석·출력 넣으면 mojibake로 깨져 명령 실행 
6|2250|0.2%|6|1|1|[협업 폴더 미처리 · 대기 루프 꺼짐 · #분 전 확인 ·  || [협업 폴더 미처리 · 대기 루프 꺼짐 · 0분 전 확인 · 원격 확인 실패 = 최신 여부 UNKNOWN] / (원격 확인 시간 초과 — 마지막으로 받아 둔 origin/main 기준) / - 리뷰
7|1919|0.1%|0|0|0|[로그 오류 자동 점검 — 상태줄 «오류/경고» 의 원인] 최 || [로그 오류 자동 점검 — 상태줄 «오류/경고» 의 원인] 최근 24h 새로 생기거나 반복되는 문제: /   - ERROR ×1 (quality-self-check.log) 2026-12-13 10
```
