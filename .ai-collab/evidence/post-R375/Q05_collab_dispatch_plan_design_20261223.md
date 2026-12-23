# Q05 (R795) 설계 — 협업 지시 수신 시 작업 단위 분류 · 모델 등급 · 서브에이전트 배정 계획 자동화 (12-23)

사용자 지시(12-23): «ChatGPT 한테 개발하거나 할 때도 분류를 해서 서브에이전트 가동하는 거 되어 있어 안 되어 있어? 안 되어 있을 거 같아 · 증명해서 너가 설계하고 push 하고 ChatGPT 한테 후 보고로 검증받아».
범위: kit 인프라·설계 (전파 대상 제외 · 사용자 12-23). 연결: Q05 «Multi-Agent 동적 선택·handoff·자원 admission» (post-R375-roadmap.md 35행) · Q03/W 전문 Agent 52 역할 설계(`Q03_specialist_agents_design_20261223.md`).

## 1. 현재 상태 증명 [확인]

| 확인 | 실제 동작 | 근거 |
|---|---|---|
| 분류기 `classify-task.py` | 사용자 프롬프트에만 호출 · 결과는 «[MoE 자동] … 권장» 문구 주입뿐 | `.claude/hooks/user-prompt-auto-planner.sh:48·82` |
| 협업 지시 수신 `ai-collab-report.py` (poll·queue·wait) | 분류기·배정 도구 호출 0 | `grep classify-task\|auto-dispatch .claude/scripts/ai-collab-report.py` → 0건 |
| 배정 도구 `auto-dispatch.py` | Codex·Gemini 워커 큐(task-instruction) 용 · 워커는 사용자 결정으로 기본 꺼짐 | 실행 계약 § 4 «워커 기본 사용 안 함 (12-11)» |
| 서브에이전트 | 훅은 Agent 를 띄울 수 없음 — 메인 Claude 의 Agent 도구 호출만 | Claude Code 훅 계약 (훅 = 명령 실행·문맥 주입·차단) |
| 오늘 실측 (대화 기록 12-23) | 훅 주입 149회 중 MoE 문구 41회 = «Claude 직접 처리» 35 · «Haiku 권장» 6 · 단위 분류·배정 계획 0회 · Agent 호출 36회(opus 21 · fable 12 · sonnet 3) 전부 메인이 손으로 | 이 세션 jsonl 집계 |
| 결과 | 단위 쪼개기·등급·쓰기 파일 겹침 판단을 매번 손으로 → Q01~Q13(R791~R803) 하루 미개발 · 같은 파일 두 에이전트 겹침 조정 3회(agent_sdk.py·request-ledger.py·supervisor 시험) | `dev_failure_rootcause_20261223.md` |

결론: **«분류 → 서브에이전트 가동» 자동 경로는 없다.** 분류기는 안내 문구만 내고, 협업 지시 경로에는 연결조차 없다.

## 2. 설계 — 배정 계획(dispatch plan) 생산 → 주입 → Stop 확인

훅이 Agent 를 직접 띄울 수 없으므로 «자동화» = ① 계획을 결정론적으로 만들고 ② 메인에게 그대로 실행할 호출을 주입하고 ③ 배정 안 된 단위가 남으면 Stop 에서 1회 막는 것.

### 2-1 계획 생산 `ai-collab-report.py plan <ID>` (기존 CLI 의 하위 명령 · 새 파일 없음)
- 12-23 30분 설계 검증 보완: 초안은 새 CLI 를 만들었으나 기존 `auto-dispatch.py`(분류 → 지시서 → 큐)·`classify-task.py`(규칙 분류) 재사용 검토가 빠졌다(F6) → 분류 = `classify-task.classify` 그대로 호출 · 계획 생산은 협업 지시를 이미 읽는 `ai-collab-report.py` 의 하위 명령 · `auto-dispatch.py` 는 워커 큐 전용이라 그대로 둔다(워커 기본 꺼짐).
- 입력: 협업 지시(.ai-collab/requests/<ID>.md)·리뷰 잔여(dev_residual)·원장 items(request-ledger items · 번호 줄 = 단위)·로드맵 Q 행.
- 단위마다: `unit_id` · 원문 줄 · 종류(설계/구현/측정/문서/확인) · 쓰기 파일 후보(원문의 경로·함수 + 같은 key 이전 커밋 git log --grep 파일) · 의존(원문 «선행/의존» · 같은 파일) · 중복(같은 key·파일의 기존 커밋/증거 = 생략 후보).
- 등급(기존 규칙 그대로 · 하드코딩 아닌 설정 `.claude/config/model-tier-policy.json`): Fable = 사용자 지정 6건(04046372·b0361511·0f9c207f·ff5e4d78·b3429394·deddbd9c)·사용자 명시 · Opus = 설계·복잡 · Sonnet = 구현 · Haiku = 단순 확인 (사용자 12-22·12-23 지시).
- 역할: Q03 52 역할 카탈로그(`agent_registry.load_role_catalog` · W3)에서 단위 종류·도메인으로 선택 · 도메인 규칙 → implementer → qa → reviewer 사슬(`build_role_chain` · W2).
- 병렬 묶음: 쓰기 파일 집합이 겹치지 않는 단위끼리 (Writer=1 · execution-contract § 7) · 동시 수 = `repair_sandbox.agent_counts_by_memory` (RAM 표 · 오늘처럼 사용자 상향 시 그 값).
- 회귀 필요 여부: 기존 gate-split 판정(코드/문서) 재사용 — 문서·측정 단위는 게이트 없이 doc-publish.
- 출력: `.claude/state/dispatch-plan/<ID>.json` (로컬 · 전파 금지) + 사람이 읽는 표.

### 2-2 주입 (기존 훅 재사용 · 새 훅 없음)
- `ai-collab-report.py poll/queue` 가 새 지시·리뷰를 낼 때 계획을 만들고, 기존 «협업 폴더 미처리» 주입 줄 아래에 «지금 배정할 단위 N개» 와 그대로 쓸 Agent 호출 요약(모델·쓰기 파일·금지 파일·산출물)을 붙인다.
- Stop 의 `independent_next` 안내에도 같은 계획의 미배정 단위를 첫 후보로 (R375 후보만 보던 결함 보완 — Q 과제 포함).

### 2-3 확인 (기존 dispatch 원장 재사용)
- 단위 배정 = 기존 `request-ledger.py dispatch-start <ID>#<unit>` (generation token · stale 거부 계약 그대로).
- Stop: 계획 단위 중 «배정 가능(의존 충족·자원 여유) 인데 dispatch-start 없음» 이 남으면 1회 차단(«판정 없음 = 1회 차단» 과 같은 무한 차단 방지) · 사용자 «멈춰»·작업량 제한·메모리 blocked 면 차단 안 함.
- 완료 = dispatch-end done + 단위 증거 경로 · 계획 대비 진척(완료/배정/미배정)을 상태줄 기존 «요청» 값에만 반영(레이아웃 동결 유지).

## 3. 시험 (역검증 포함 · 구현 시)
1. 계획: 번호 7개 지시 → 단위 7 · 쓰기 파일 겹침 2쌍 → 병렬 묶음 분리 · Fable 6건 key 만 fable · 나머지 정책대로.
2. 중복: 같은 key·같은 파일 기존 커밋이 있으면 «생략 후보» 로 표시(재개발 X).
3. 협업 경로: poll 이 새 지시를 낼 때 계획 파일 생성 + 주입 문구 포함 (수정 전: 0 → 후: N).
4. Stop: 미배정 단위 + 자원 여유 → rc 2 1회 · stop_hook_active 재실패 → 통과+경고 · «멈춰» 지시 → 통과.
5. 기존 계약: classify-task·user-prompt-auto-planner·independent_next·dispatch 시험 전후 동일.

## 4. 하지 않는 것
- 훅이 Agent 를 직접 띄우는 척 X (불가) · 워커(Codex·Gemini) 자동 기동 X (사용자 결정 12-11) · 새 상주 프로세스 X · 상태줄 레이아웃 변경 X · 전파 대상 작업 X · 유료 호출 자동 X.

## 5. 검증 요청 (ChatGPT)
- 1절 «자동 경로 없음» 증명과 2절 설계가 Q05 범위·기존 승인 계약(Writer=1·RAM 표·워커 기본 꺼짐·Fable 6건)과 맞는지 판정해 주세요. 승인되면 2-1 → 2-2 → 2-3 순서로 구현·역검증·게이트 후 보고합니다.

## 6. 구현 순서 A/B (risk-based-planning)
| 안 | 방식 | 리스크 | 근거 |
|---|---|---|---|
| A (보수·순차) | 2-1 계획 CLI 단독 → 실사용 1주 표본(계획 vs 실제 배정 대조) → 2-2 주입 → 2-3 Stop 확인 | 등급 1 — 읽기 전용 CLI · 실패해도 기존 흐름 그대로 | 계획 산출만 새 파일 · Stop 판정 불변 |
| B (공격·병행) | 2-1·2-2 같은 게이트 묶음 · 2-3 은 다음 게이트 | 등급 2 — 주입 문구가 잘못되면 잘못된 배정 안내가 매 턴 반복 | 주입은 기존 «협업 미처리» 줄 확장 · 역검증 시험 3·4 로 문구·차단 경로 고정 · 되돌리기 = 주입 1곳 |
Claude 판단: **B** (사용자 «답답하다·빨리» · 등급 2 · 시험 3·4 와 무한 차단 방지 재사용으로 증명 가능) — 2-3(Stop 차단)은 2-1·2-2 실사용 확인 뒤 다음 게이트.
