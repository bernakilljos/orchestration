# Q03 전문 Agent 전체 설계서 — 2026-12-23 (설계만 · 소스 무변경)

- 작성: Fable(설계) → Opus(구현). § 7 작업 목록대로 개발한다.
- 기준 원본(사용자 승인): `origin/main:.ai-collab/reviews/R375.md` 1530~1604행
  (AGENT-SPECIALIZATION · AGENT-CONTENT-ROLES · AGENT-DOMAIN-HOOK-ROUTING · AGENT-HUMAN-DEVELOPMENT · DOMAIN-ASSET-REUSE-TRANSFER · DOMAIN-DB-PACKAGE-REGISTRY · CAPABILITY-LIFECYCLE-COVERAGE) + `post-R375-roadmap.md` 19·89·116~124행.
- 범위(12-23 사용자 «전파 대상은 안 해도 돼 · 우리는 인프라랑 설계 담당»): **kit 몫만** — 공통 템플릿 · capability · 평가 계약 · 등록기 · 역할 선언 · 시험. 다른 프로젝트 안의 구현·전파는 **제외(전파 대상)**.
- 조사 범위: kit 저장소만. 다른 저장소는 읽지 않았다.
- 표기: [확인]=이번에 직접 읽거나 실행 · [추정] · [미확인] · [제안]=사용자 결정 전 기본안.

## 0. 결론 먼저

| 질문 | 답 |
|---|---|
| Agent 가 몇 개인가 | **역할 후보 52개** = 공통 20 + 도메인 21 + 추가 후보 3 + 로드맵 19행에만 있는 8 |
| 40개냐 50개냐 | 사용자 승인 원본은 **40**(공통 19 + 도메인 21 · 1566행). 같은 원문 1603행이 공통에 Cleanup & Lifecycle 을 더해 41, 1570~1572행 «40은 상한이 아님»의 추가 후보 3개로 44, 로드맵 19행에만 있는 이름 8개를 더하면 52 |
| «26개»는 무엇이었나 | 로드맵 19행의 이름 수. 승인 원본(40)이 아니며 Audio·Video·Media·AI/RAG·Monitor·Team Lead·Cleanup·도메인 다수가 빠진 목록 |
| «46개» | 출처 미복원 [미확인] (12-13 조사: 지시 문구 외 근거 없음) |
| «57개» | 2026-10-27 시점 파일 수(원본 38 + 배포 19). 역할 수가 아님. 같은 기준 현재 60 [확인] |
| 지금 kit 에 실제 있는 것 | 정의 파일 20종(README·예시 포함) = 역할 18개. 등록되어 호출 가능한 것 **14개** [확인 · `load_agents()` 실행] |
| 52개 대비 현황 | 있음 4 · 부분 13 · 없음 35 |

역할이 아닌 것: 1603행의 책임 후보 9개(Dependency·Configuration·Compatibility·Recovery·Knowledge Curator·Data Quality·Integration·Research·Governance)는 원문이 «후보마다 별도 Agent 생성 금지»라고 적었다 → capability 꼬리표로 기존 역할에 붙인다(§ 3.3).

지시 충돌 1건(보고): 로드맵 124행 «신규 18/26/46개 일괄 생성 금지» · 원문 1566행 «40은 고정 파일/프로세스 의무 아님» ↔ 오늘 사용자 «다 하라». 이 설계는 **52개 전부를 선언(카탈로그)으로 만들되** 파일·프로세스는 늘리지 않고(선언 파일 1개), 프로젝트 데이터·엔진이 있어야 정확한 19개는 «선언만 · 비활성»으로 둔다. 선언 생성과 운영 활성화를 분리하라는 원문 조건(로드맵 121행 4번)을 그대로 지킨다.

## 1. 현재 kit 실측 [확인]

`load_agents()` 실행 결과 14개:

| 이름 | 파일 | 능력 | 모델 값 |
|---|---|---|---|
| judge | agent-01-judge.md | read·execute | `'fable  # 2026-12-04 사용자 …'` ← 결함 D1 |
| monitor | agent-05-monitor.md | read·execute | 기본값 |
| designer | agent-06-designer.md | read·edit·execute | 기본값 |
| code-reviewer | agent-07-code-reviewer.md | read·execute | `'fable  # …'` ← 결함 D1 |
| test-runner · explorer | agent-08 · agent-09 | read·execute | sonnet |
| brainstorming-partner · coach · data-scientist · ml-engineer · pm · python-pro · typescript-pro | 같은 이름 .md | read·edit·execute | sonnet |
| llm-architect | llm-architect.md | read·edit·execute | opus |

- 미등록(머리말 없음) 4개: agent-01-team-lead · agent-02-implementer · agent-03-reviewer · agent-04-architect. (12-13 기록의 «미등록 6»에서 monitor·designer 가 그 뒤 등록됨.)
- 결함 D1: `agent_registry._parse_frontmatter`(55행)가 값 뒤 `# 주석`을 지우지 않아 judge·code-reviewer 의 모델 값이 주석까지 든 문자열이다. `run_dag`(313행)가 이 값을 그대로 dispatch 에 넘긴다. 12-13 증거 § 7 에 기록된 뒤 미수정.
- 결함 D2: designer 설명은 «Canva·Figma»인데 tools 에 MCP 가 없어 위임하면 못 쓴다(12-20 실측). 권한 확대라 승인 대기 — 이 설계는 건드리지 않고 § 8 에 둔다.
- 선언 파일 소비자는 이미 있다: `agent_registry.MANIFEST_CANDIDATES`(81행 · `.claude/config/agent-manifest.yaml|json`) · `_manifest_agents`(85행) · `agent_sdk.load_agent_manifest`(187행). 파일 자체는 아직 없다. PyYAML 6.0.3 설치됨.
- 선택 호출부: `run_dag` 299행 `select_agent(t["needs"], t["skills"], agents)` · `agent_sdk.select_agent_v2` 179행 · `platform_api.py` 151행(목록만) · CLI `select`.
- 디자인 검증 자산: `design-gate.py`(277행 · 기준 PNG 대비 픽셀 차이·해제 잠금·기록) · `capture-window.ps1`(지정 창 1개만) · `render-screens.py`(kit 문서용 HTML 만) · `smoke-test-screen.sh` · Playwright MCP.
- 성능 자산: `independent_verifier.perf_gate`(4868행 · `perf-budget.json` + `.local.json`) · `hook-profile.py` · `/performance` 명령 · `skill-35-performance-profiler.md` · `Q01_perf_baseline_20261214.md`. Agent 정의는 없다.

## 2. 역할 현황표 (52개)

판정 기준: **있음** = 등록되어 호출 가능한 정의가 그 책임을 직접 맡음 · **부분** = 인접 정의만 있거나 파일은 있는데 미등록 · **없음** = Agent 정의 없음(명령·skill·참고자료만 있는 경우 포함).
(12-13 표 «있음 5 · 부분 8 · 없음 13»과 다른 이유: 그때는 26개 대상이었고 미등록 파일도 «있음»으로 셌다.)

### 2.1 공통 20 (원문 1560·1603행)

| # | 역할 | 현황 | kit 근거 | 구현 방식(§ 3.4) |
|---|---|---|---|---|
| 1 | PMO | 있음 | pm.md | 연결(pm) |
| 2 | Team Lead | 부분 | agent-01-team-lead.md 미등록 · 메인 Claude 역할 | 메인(선택 대상 아님) |
| 3 | Architect | 부분 | agent-04-architect.md 미등록 · llm-architect | 기존 .md 에 머리말 추가 |
| 4 | Implementer | 부분 | agent-02(Codex 절차) 미등록 · python-pro · typescript-pro | 자체 선언(등록기 전용) |
| 5 | Frontend | 부분 | typescript-pro | 자체 선언 + .md 생성 |
| 6 | Backend | 부분 | python-pro | 자체 선언 + .md 생성 |
| 7 | DBA | 부분 | architect 본문의 DB 트리거뿐 | 자체 선언 + .md 생성 |
| 8 | Designer | 있음 | designer (D2 권한 불일치) | 연결(designer) |
| 9 | AI/RAG | 부분 | llm-architect · ml-engineer · data-scientist · `ai_rag` 플러그인 | 연결(3개) |
| 10 | QA | 부분 | test-runner · `test_gen` | 자체 선언 + .md 생성 |
| 11 | Reviewer | 있음 | code-reviewer · judge (agent-03 은 Gemini 절차) | 연결(2개) |
| 12 | Security | 부분 | `sec_scan`·`sec_guidance` 명령 | 자체 선언 + .md 생성 |
| 13 | Performance | 없음 | `/performance`·skill-35·perf_gate (Agent 아님) | 자체 선언 + .md 생성 |
| 14 | DevOps | 부분 | monitor | 자체 선언 + .md 생성 |
| 15 | Monitor | 있음 | monitor | 연결(monitor) |
| 16 | Document | 없음 | `design_word/pdf/excel/ppt`·`doc_auto` 명령 | 자체 선언 + .md 생성 |
| 17 | Audio | 없음 | `exec_voice`·`music_studio` 명령 | 자체 선언(등록기 전용) |
| 18 | Video | 없음 | `design_video` 명령 | 자체 선언(등록기 전용) |
| 19 | Media | 없음 | `mcp_media`·`mcp_image` | 자체 선언(등록기 전용) |
| 20 | Cleanup & Lifecycle | 없음 | `cleanup-pollution.sh`·`own-cleanup.py`·`/cleanup` | 자체 선언(등록기 전용) |

### 2.2 도메인 21 (원문 1560·1566행)

| # | 역할 | 현황 | kit 자산 | kit 에서의 상태 |
|---|---|---|---|---|
| 21 | Lotto | 없음 | 없음 | 선언만 · 비활성 |
| 22 | Saju | 없음 | 없음 | 선언만 · 비활성 |
| 23 | Internal Control | 없음 | legal-compliance-toolkit.md | 선언만 · 비활성 |
| 24 | Audit | 없음 | 같은 참고자료 | 선언만 · 비활성 |
| 25 | Risk Management | 없음 | skill ai-risk-lighthouse | 선언만 · 비활성 |
| 26 | Compliance | 없음 | legal-compliance-toolkit.md | 선언만 · 비활성 |
| 27 | Legal & Regulation | 없음 | 같은 참고자료 | 선언만 · 비활성 |
| 28 | Robotics/ROS2 | 없음 | iot-embedded-toolkit.md | 선언만 · 비활성 |
| 29 | Physical AI | 없음 | skill ai-physical-world-models | 선언만 · 비활성 |
| 30 | Digital Twin | 없음 | 없음 | 선언만 · 비활성 |
| 31 | Quantum Computing | 없음 | skill ai-quantum-ml | 선언만 · 비활성 |
| 32 | Career/HR | 없음 | 없음 | 선언만 · 비활성 |
| 33 | AI FinOps | 없음 | `cost-dashboard.py`·`lib/pricing.py`·`/token-stats` | 활성 |
| 34 | Notification | 없음 | 없음 | 선언만 · 비활성 |
| 35 | Orchestration | 없음 | kit 전체(exec_orch) — Agent 정의는 없음 | 활성 |
| 36 | Education | 없음 | `/teacher` 명령 · lms-elearning-toolkit.md | 활성 |
| 37 | Psychology | 없음 | 없음 | 활성(비임상) |
| 38 | Communication | 없음 | 없음(communication-messaging-toolkit 은 메신저 기술) | 활성 |
| 39 | Cognitive Training | 없음 | 없음 | 활성 |
| 40 | Personal Coaching | 부분 | coach.md(커리어 코칭 중심) | 연결(coach) |
| 41 | Human Relations | 없음 | 없음 | 활성 |

### 2.3 추가 후보 3 (원문 1572행 «40은 상한이 아님»)

| # | 역할 | 현황 | kit 자산 | kit 에서의 상태 |
|---|---|---|---|---|
| 42 | Global/Language | 없음 | `/translate` · i18n-localization-toolkit.md | 활성 |
| 43 | Hardware/Embedded/Edge | 없음 | iot-embedded-toolkit.md | 선언만 · 비활성 |
| 44 | Technology Research | 없음 | `/scout` · explorer · academic-research-toolkit.md | 활성 |

### 2.4 로드맵 19행에만 있는 8 (승인 원본 40에 없는 이름)

| # | 역할 | 현황 | kit 자산 | kit 에서의 상태 |
|---|---|---|---|---|
| 45 | 사업/서비스 기획 | 부분 | brainstorming-partner · pm | 자체 선언(등록기 전용) |
| 46 | UI/UX (디자인 검증 담당) | 부분 | designer | 자체 선언(등록기 전용) |
| 47 | 퍼블리셔 | 없음 | `design_web` 명령 | 자체 선언(등록기 전용) |
| 48 | 쇼핑 | 없음 | ecommerce-toolkit.md | 선언만 · 비활성 |
| 49 | 자격증 | 없음 | 없음 | 선언만 · 비활성 |
| 50 | 금융 | 없음 | finance-trading-toolkit.md | 선언만 · 비활성 |
| 51 | 생활 | 없음 | 없음 | 선언만 · 비활성 |
| 52 | 인테리어 | 없음 | 없음 | 선언만 · 비활성 |

로드맵 19행의 나머지 18개 이름은 위에 흡수: PM→1 · 아키텍트→3 · 개발→4 · 프론트엔드→5 · 백엔드→6 · DB→7 · 디자인→8 · QA→10 · 코드리뷰→11 · 보안→12 · 성능→13 · DevOps→14 · 문서화→16 · 미디어→19 · 사주→22 · 로또→21 · 교육→36 · Physical AI→29.

### 2.5 기존 kit 정의 18개의 행방 (제거·임의 통합 없음)

pm→1 · team-lead→2 · architect→3 · implementer(agent-02)→4 의 Codex 경로로 유지 · python-pro→4·6 · typescript-pro→4·5 · designer→8 · llm-architect·ml-engineer·data-scientist→9 · test-runner→10 · reviewer(agent-03)·code-reviewer·judge→11 · monitor→15 · brainstorming-partner→45 · coach→40 · explorer→후보 밖 유틸(그대로 유지 · 44번이 조사 때 재사용).

### 2.6 숫자 기록 차이표

| 기록 | 값 | 세는 대상 | 이 설계와의 관계 |
|---|---|---|---|
| 원문 1531행 | 15 | 기본 6 + 전문 9 | 포함 |
| 원문 1555행 | 19 | + Document·Audio·Video·Media | 포함 |
| 원문 1560행 | 34 | 공통 19 + 도메인 15 | 포함 |
| 원문 1566행 | 40 | + 인간 개발 도메인 6 | 포함(승인 기준) |
| 원문 1603행 | 41 | + Cleanup & Lifecycle | 포함 |
| 원문 1572행 | +3 | Global/Language 등 | 포함 |
| 로드맵 19행 | 26 | 이름 나열(확정 총수 아님) | 18개 흡수 · 8개 추가 |
| 12-13 조사 | 18 | kit 실제 역할 | 전부 유지 |
| 감사 문서 | 57(현재 60) | 파일 수(사본 포함) | 역할 수 아님 |
| 사용자 기억 | 46 | 출처 미복원 | [미확인] — 52개 표로 빠진 이름을 확인받는 것이 유일한 복원 경로 |

## 3. 공통 설계

### 3.1 원칙 (원문 조건 그대로)

1. 정본은 선언 파일 1개. 역할 52개를 파일 52개·프로세스 52개로 만들지 않는다.
2. kit 은 틀(역할 선언·capability·도구/권한·평가 계약)만 가진다. 사업 규칙·데이터·엔진은 각 프로젝트 소유.
3. 업무 규칙은 도메인 역할, 구현은 개발 역할, 시험은 QA, 판정은 독립 Reviewer. 자기 결과를 자기가 판정하지 못한다.
4. 선언 생성 ≠ 운영 활성화 ≠ 권한 확대. 활성화·권한 확대는 기존 승인 계약.
5. 기존 호출자의 동작을 바꾸지 않는다: 역할이나 capability 를 지정하지 않은 선택은 지금과 같은 후보군·같은 결과.

### 3.2 선언 스키마 — `.claude/config/agent-manifest.yaml` (새 파일)

기존 `load_agent_manifest` 가 읽는 모양(`agents: {id: {...}}`)을 유지하고 키만 더한다. 기존 키: name · capabilities · description · model · tools · timeout_sec · estimated_memory_gb.

```yaml
schema_version: 1
eval_types: [computed, fact, measured, visual, test, artifact, interpretation]   # § 3.5 — 코드가 아니라 여기서 읽는다
perf_compare: {min_runs: 5, min_gain_pct: 5, min_gain_abs: 0}                    # § 5.3 [제안 값]
design_review: {rubric: {...}, min_reviewers: 2}                                 # § 4.4
agents:
  performance:
    name: performance
    group: common              # common | domain | extra | roadmap
    source: "R375.md:1560"     # 이 역할이 어느 기록에서 왔는지
    kind: role                 # 이 키가 있으면 «역할 선언» (없으면 종전 방식 항목)
    activation: active         # active | requires_binding | main
    surface: subagent          # subagent(.md 도 생성) | registry(등록기 전용)
    implemented_by: []         # 기존 .md Agent 로 연결할 때만 (예: pmo → [pm])
    description: "…"           # 언제 부르는지 · 언제 부르지 않는지
    capabilities: [read, execute]        # 도구 능력 (agent_registry.TOOL_CAPS 의 키)
    tools: [Read, Grep, Glob, Bash]      # ALL_TOOLS 안에서만 · MCP 는 승인 뒤
    specialties: [perf.profile, perf.compare, compat.runtime]   # 전문 capability (§ 3.3)
    stacks: [dynamic]          # 스택은 실행 때 탐지 · 이름 고정 금지
    model: null                # 없으면 등록기 기본값 · 모델 이름을 역할에 박지 않는다
    inputs:  [{name: target, required: true}, {name: baseline_ref, required: false}]
    outputs: [{name: findings, type: measured}, {name: proposal, type: artifact}]
    eval:
      enforce: true
      required_types: [measured]          # 이 근거 종류의 주장이 1개 이상 있어야 함
      forbid_claims: []                   # 출력에 있으면 위반인 문구(정규식)
      judged_by: reviewer                 # 자기 자신 금지 · 카탈로그에 있는 역할
    permissions:
      write_scope: []                     # 비면 쓰기 없음 (제안만)
      forbid: []                          # 예: [actuation, firmware_write]
    budget: {timeout_sec: 3600, estimated_memory_gb: null}
    version: "1.0.0"
    instructions: |
      (시스템 프롬프트 본문)
```

프로젝트 연결 지점(틀만 제공 · kit 에는 파일을 두지 않음): `.claude/config/agent-manifest.local.yaml` — `perf-budget.local.json` 과 같은 방식. 덮어쓸 수 있는 키는 `activation` · `binding`(엔진 진입점·참조 데이터 이름/버전/지문·소유 프로젝트) · `permissions.write_scope`(좁히기만) · 새 역할 추가뿐. `tools`·`capabilities` 를 넓히는 덮어쓰기는 거부하고 오류에 남긴다. 각 프로젝트가 이 파일을 채우는 일은 **제외(전파 대상)**.

### 3.3 capability 등록 (specialties)

- 도구 능력(read·edit·execute·web)은 지금처럼 tools 에서 도출. 전문 capability 는 `specialties` 문자열 목록(`영역.동작`)으로 선언한다.
- 1603행 책임 후보 9개는 역할이 아니라 여기에 싣는다:

| 책임 후보 | capability | 붙는 역할 |
|---|---|---|
| Dependency | deps.audit | security · devops |
| Configuration | config.sot | devops · orchestration |
| Compatibility | compat.runtime | performance · devops · dba |
| Recovery | recovery.verify | devops · cleanup |
| Knowledge Curator | knowledge.curate | ai-rag · document |
| Data Quality | data.quality | dba · qa |
| Integration | integration.contract | backend · architect |
| Research | research.compare | technology-research |
| Governance | governance.policy | compliance · orchestration |

- 선택: 작업이 `role` 또는 `specialties` 를 주면 그것을 가진 활성 Agent 만 후보. 없으면 `None` 과 사유(«부족한 역량: …» · «비활성: 연결 필요») — 조용히 다른 Agent 로 대체하지 않는다.
- 작업이 둘 다 주지 않으면 역할 선언 항목은 후보에서 빠진다(종전 후보군 그대로).

### 3.4 구현 방식

| 방식 | 뜻 | 해당 | 수 |
|---|---|---|---|
| 연결 | `implemented_by` 로 기존 .md Agent 에 역할·평가 계약만 붙임. 도구·모델·본문은 .md 그대로(권한 변화 없음) | 1·8·9·11·15·40 | 6 |
| 메인 | 메인 Claude 가 맡는 역할. 카탈로그에만 있고 선택 대상 아님 | 2 | 1 |
| 머리말 추가 | 기존 .md 를 등록 | 3 | 1 |
| 자체 선언 + .md 생성 | 선언이 정본. 메인 세션 Agent 도구로도 부르게 `plugins/exec_orch/agents/<이름>.md` 를 선언에서 생성(손으로 쓰지 않음) | 5·6·7·10·12·13·14·16 | 8 |
| 자체 선언(등록기 전용 · 활성) | `run_dag` 로만 실행. .md 없음(세션마다 Agent 목록 설명이 늘어나는 비용 회피) | 4·17·18·19·20·45·46·47 + 33·35·36·37·38·39·41·42·44 | 17 |
| 선언만 · 비활성 | 프로젝트 연결 전에는 선택되지 않음 | 21~32(33 제외)·34·43·48~52 | 19 |

합계 6 + 1 + 1 + 8 + 17 + 19 = 52. 구현 뒤 등록·호출 가능한 수: .md 14 + architect 1 + 생성 8 = 23(Agent 도구), 등록기 전용 17 → kit 안에서 선택 가능한 Agent 40, 선언만 19, 메인 1.
(역할 52 ≠ Agent 40+19+1=60 인 이유: 연결 역할 6개가 기존 .md 9개에 붙고 explorer·test-runner·python-pro 등 기존 Agent 가 그대로 남기 때문.)

### 3.5 평가 계약 — 계산·사실과 해석을 가른다

Agent 는 결과 끝에 아래 블록을 낸다. 등록기는 이 블록만 기계로 검사한다(문장 채점 아님).

````text
```role-output
{"role": "saju",
 "claims": [
   {"id": "c1", "type": "computed", "statement": "…", "evidence": {"cmd": "…", "exit_code": 0, "inputs": {…}, "output": "…"}},
   {"id": "c2", "type": "interpretation", "statement": "…", "uncertainty": "전통 해석 · 검증 불가", "based_on": ["c1"]}
 ],
 "not_verified": ["…"]}
```
````

| type | 필수 근거 | 통과 조건 |
|---|---|---|
| computed | cmd · exit_code · inputs · output | exit_code 0 · 같은 입력 재실행으로 같은 값(재계산 가능) |
| fact | source(URL 또는 파일:줄) · checked_at | 출처가 비면 위반 |
| measured | before · after · 양쪽 conditions · runs · metric | § 5.3 비교 통과 |
| visual | png_sha256 · screen_id · viewport · state · commit_sha | § 4.3 기록에 같은 지문 존재 |
| test | cmd · exit_code · passed · failed | exit_code 와 failed 가 서로 맞음 |
| artifact | path · sha256 | 파일 존재 · 지문 일치 |
| interpretation | uncertainty(비어 있지 않음) | 다른 주장의 근거가 될 수 없음 · `required_types` 를 채우지 못함 |

- 위반 처리: `eval.enforce` 가 참이면 그 작업은 `failed`(사유 `contract: …`). 블록이 없어도 `failed`. 계약 없는 기존 .md Agent 호출은 검사하지 않는다(종전 동작).
- 판정 분리: `judged_by` 가 자기 이름이면 선언 자체를 거부.
- 사실 표기는 기존 `failure-mode.md` 5종·`independent_verifier.FACT_TAG_RULE` 문구를 instructions 머리에 그대로 넣는다(새 규칙 문구를 만들지 않음).

### 3.6 역할 사슬 (원문 «규칙=도메인 · 구현=개발 · 시험=QA · 판정=Reviewer»)

`agent_sdk.build_role_chain(task_prefix, prompt, domain_role=None, write_paths=(), simple=False) -> (List[TaskInput], List[str])`
- simple=True: 역할 1개 작업만(«단순 작업은 단일 역할 우선»).
- 기본: `rules`(domain_role · read 전용) → `impl`(implementer · allow_paths=write_paths · Writer=1) → `test`(qa) → `judge`(reviewer), 각 `depends_on` 은 앞 단계. domain_role 이 없으면 rules 생략.
- domain_role 이 비활성이면 빈 목록 + 오류(«연결 필요»). 시험은 가짜 dispatch 로만(유료 호출 없음).

## 4. 디자인 Agent · 디자인 검증 설계 (로드맵 89행 계약)

### 4.1 역할 분담

| 일 | 역할 | 쓰기 |
|---|---|---|
| 시안·자산 제작, 디자인 시스템 반영 | designer(#8 · 기존) | 있음 |
| 화면 목록화·캡처·평가·전후 비교 | uiux(#46 · 신규 · read+execute) | 증거 폴더만 |
| 마크업·반응형 구현 | publisher(#47) · frontend(#5) | 있음 |
| 독립 판정 | reviewer(#11) + ChatGPT 독립 검토 | 없음 |

제작자(designer)와 검증자(uiux)를 분리한다. uiux 는 `eval.required_types: [visual]`.

### 4.2 대상

- kit 몫: 검증 틀(명령·기록 형식·점수 규칙)과 **kit 웹 관제 화면** 적용. 사용자가 준 관제 이미지(기준본) 위치는 이번에 찾지 못했다 [미확인] — Opus 가 `docs/screens/`·세션 첨부 경로에서 먼저 확인하고, 없으면 `reference: UNKNOWN` 으로 기록.
- Resume · AiTokenDash · INotification · 사주 화면 등 각 제품에 이 틀을 돌리는 일은 **제외(전파 대상)**. 틀은 제품 이름·포트를 모르는 채로 동작해야 한다(인자로만 받음).
- .NET 2.0 은 비교 기준본일 뿐이다.

### 4.3 절차와 기록 — `design-gate.py` 에 명령 추가 (새 스크립트 없음)

| 단계 | 명령(추가) | 내용 |
|---|---|---|
| 1 시작 판정 | `trigger <제품> [--done N --total M]` | 진행률 50%↑ = REVIEW_DUE · 분모 없음 = UNKNOWN · 화면이 뜨면 EARLY_OK. 개발을 멈추게 하지 않는다(출력만) |
| 2 화면 목록 | `screens-add <제품> --kind menu|route|tab|popup|modal|detail|error|empty --path <경로> [--url|--file …]` | 화면 ID = `<제품>:<kind>:<경로 슬러그>` 로 안정 생성. 발견 자체는 uiux Agent 가 라우트·메뉴 소스를 읽어 수행 |
| 3 캡처 기록 | `capture-record <제품> <화면ID> <png> --viewport 1440x900 --state default --sha <커밋> [--masked]` | PNG 는 `.claude/state/design-review/<제품>/<커밋>/`(git 미추적). 기록 줄에 png_sha256·화면 ID·viewport·state·커밋·마스킹 여부. 같은 지문 = 재기록 생략(비용 제어) |
| 4 검토 묶음 | `review-pack <제품> --sha <커밋>` | 목록 대비 캡처 누락 화면을 `missing` 으로 내고 검토용 JSON 생성. `masked: false` 는 외부 전달 목록에서 제외 |
| 5 평가 기록 | `review-record <제품> <화면ID> --by <평가자> --scores <json> [--notes …]` | 평가자별로 따로 저장. 같은 평가자가 다시 쓰면 덮지 않고 회차 추가 |
| 6 점수 | `score <제품> --sha <커밋>` | 화면별·제품별 점수 + 검증 범위(평가 화면 수/발견 화면 수). 평가자 수 미달·범위 100% 미만 = `PARTIAL` + 미검증 화면 목록 · 캡처 0 = `UNMEASURED`(종료 코드 3) |
| 7 전후 비교 | 기존 `image <이름> <png>` 재사용 | 같은 화면 ID·viewport·state 끼리만 비교 |

기록 위치: `.ai-collab/evidence/design/<제품>/screens.json` · `captures.jsonl` · `reviews.jsonl` (추가만 · PNG 는 넣지 않는다). 시험은 `DESIGN_REVIEW_ROOT` 환경 변수로 위치를 바꾼다.
캡처 수단: 웹 화면은 Playwright headless(보이는 창 없음). 데스크톱 창은 `capture-window.ps1 -Title` 로 승인된 창 하나만.

### 4.4 평가 기준 [제안 · 사용자 확인 대상]

선언 파일 `design_review.rubric` 에 둔다(코드에 숫자를 박지 않는다). 기본안 100점: 레이아웃·정렬 15 · 간격·밀도 10 · 타이포 10 · 색·대비 15 · 컴포넌트 일관성 15 · 상태 화면(빈·오류·로딩) 10 · 반응형 10 · 접근성 15.
자동 측정 항목(대비 비율·넘침·console 오류·기준 대비 픽셀 차이)은 `measured` 근거, 나머지는 평가자 점수. 기존 Q13 60지표에 디자인 항목이 있으면 그 ID 에 연결 [미확인 — Opus 가 `Q13_quality_baseline_20261214.md` 확인].
98점은 목표다. `score` 가 점수와 PASS/FAIL 을 함께 내는 조건은 «검증 범위 100% + 평가자 수 충족 + 캡처 지문 일치»뿐이고, 그 전에는 어떤 문서에도 달성으로 쓰지 않는다.

### 4.5 ChatGPT 독립 검토 연결

- ChatGPT 는 원격 저장소를 읽어 검토한다(기존 `.ai-collab/reports`·`reviews` 흐름). 캡처를 보게 하려면 마스킹된 PNG 를 원격에 올려야 한다 → **외부 게시 = 사용자 승인 필요**(§ 8).
- 요청 문서(기존 보고 양식에 절 추가): 제품 · 커밋 · 화면 ID 목록 · viewport · state · 기준본(또는 UNKNOWN) · 평가 기준표 · 미검증 화면.
- 회신(시안 이미지·구현 명세: 레이아웃/간격/타이포/색/컴포넌트/상호작용/반응형/접근성)은 `review-record --by chatgpt` 로 기록 → designer 가 기존 디자인 시스템에 반영 → uiux 가 같은 화면 ID 로 재캡처해 전후 비교.
- 이미지 생성·파일 전달이 실제로 되는지는 capability 확인 항목. 안 되면 `BLOCKED`/`UNKNOWN`. 실제 생성 이미지와 SVG 대체물은 기록의 `asset_kind` 로 구분한다.

## 5. 개발 Agent · 성능 Agent 설계

### 5.1 개발 계열

| 역할 | 도구 능력 | specialties | 필수 근거 | 금지·경계 |
|---|---|---|---|---|
| architect(3) | read·execute | arch.design · integration.contract | artifact(설계서) + fact | 코드 직접 수정 |
| implementer(4) | read·edit·execute | impl.code · impl.refactor | test + artifact | allow_paths 밖 쓰기 · 시험 기대값을 통과용으로 바꾸기 |
| frontend(5) | read·edit·execute | fe.component · fe.state · fe.a11y | test + visual | 디자인 토큰 밖 임의 색·간격 |
| backend(6) | read·edit·execute | be.api · be.domain · integration.contract | test | 응답 계약 무단 변경 |
| dba(7) | read·execute | db.schema · db.query · db.index · data.quality · compat.runtime | measured 또는 test | 쓰기 없음(DDL·DML 은 제안만 · 실행은 승인 뒤) |
| qa(10) | read·execute | qa.plan · qa.regress · qa.repro · data.quality | test | 실패를 재시험 통과로 지우기 |
| security(12) | read·execute | sec.review · sec.secret · deps.audit | fact + test | 쓰기 없음 · 외부 전송 없음 |
| devops(14) | read·execute | ops.deploy · ops.ci · config.sot · recovery.verify · deps.audit | test | 배포·재시작·push 는 제안만(기존 승인 계약) |
| document(16) | read·edit·execute | doc.write · doc.render · knowledge.curate | artifact | 기존 검증기(verify-docx-structure 등) 통과 없이 완료 |
| publisher(47) | read·edit·execute | pub.markup · pub.responsive | test + visual | 디자인 시스템 밖 스타일 |
| planner(45) | read | plan.service · plan.acceptance | artifact + fact | 구현 지시 없이 범위 확대 |
| cleanup(20) | read·execute | cleanup.residue · recovery.verify | test | 삭제 실행(목록 제안만 · 기존 정리 엔진이 실행) |
| audio(17) · video(18) · media(19) | read·execute | audio.* · video.* · media.* | artifact(포맷·길이 검증) | 모델 설치·다운로드(미승인) |

판정은 전부 `judged_by: reviewer`. 스택(Python·Java/Spring·.NET·JS/TS)은 instructions 에서 «실제 파일로 탐지»하게 하고 선언에 고정하지 않는다.

### 5.2 성능 Agent (#13 · 로드맵 119행 계약)

- 절차(instructions 고정 순서): ① 병목 식별(측정으로 · 추측 금지) ② 실제 소스·호출부·프로파일 확인 ③ 최소 수정 **제안**(직접 수정하지 않음 → implementer 에 전달) ④ 같은 조건 전후 측정 ⑤ reviewer 독립 판정.
- 도구 능력 read·execute(쓰기 없음). specialties: perf.profile · perf.compare · perf.sql · perf.memory · perf.concurrency · perf.llm_context · compat.runtime.
- 다루는 범위(instructions 목록): 시간/공간 복잡도 · 중복 연산·I/O·프로세스 생성·import·객체 할당 · 런타임별 특성 · SQL·인덱스·N+1 · 캐시 무효화 · 비동기·Lock · 메모리/GC · 시험 수집/fixture · LLM 컨텍스트·토큰·도구 호출.
- 재사용: 측정 항목은 `perf_gate` 가 읽는 `perf-budget.json`/`.local.json` 형식 그대로 · 훅은 `hook-profile.py` · 기준선은 `Q01_perf_baseline_20261214.md`. 새 측정 엔진을 만들지 않는다.
- 호출 조건: 작업이 `role: performance` 또는 `specialties: [perf.*]` 를 줄 때만. 작은 변경에 자동으로 끼우지 않는다.

### 5.3 전후 비교 규칙 — `role_contract.compare_measurements(before, after, policy)`

입력 한 쪽: `{"metric": "p95_ms", "lower_is_better": true, "values": [..], "correctness": {"passed": N, "failed": M}, "conditions": {"sha": …, "cmd": …, "machine": …, "load": …}}`.

| 검사 | 실패 시 판정 |
|---|---|
| `conditions` 에서 `sha` 를 뺀 나머지가 양쪽 같음 | `incomparable` |
| 양쪽 values 개수 ≥ policy.min_runs | `insufficient` |
| correctness 가 나빠지지 않음(failed 증가·passed 감소 없음) | `regressed` |
| 중앙값 개선 폭 ≥ min_gain_pct 그리고 ≥ min_gain_abs | 미달이면 `no_gain`(보류·롤백 권고) |
| 위 전부 통과 | `improved` |

policy 는 선언 파일 `perf_compare:` 절에서 읽는다. 지표 이름은 자유 문자열 — 코드에 목록을 두지 않는다.

## 6. 도메인 역할 선언 (21 + 추가 3 + 로드맵 5) — kit 은 틀과 계약만

공통: 도구 능력 read(계산 엔진 호출이 필요한 역할만 +execute) · 쓰기 없음 · `judged_by: reviewer` · 구현이 필요하면 § 3.6 사슬.

| 역할 | 목적 | 필수 근거 | forbid_claims · forbid | 연결 때 채울 것(틀) |
|---|---|---|---|---|
| lotto | 확률·통계·데이터 검증 | computed | «당첨 보장 · 적중 확률을 높임 · 반드시 나옴» 류 | 통계 엔진 진입점 · 데이터 버전 |
| saju | 역법·만세력 계산과 전통 해석을 나눠 제시 | computed (해석은 interpretation) | 해석을 사실처럼 단정 · 개인 기록 저장 | 계산 엔진 진입점 · 참조 표 이름/버전/지문 |
| internal-control · audit · risk-management · compliance · legal-regulation | 통제·감사·위험·규제 요건을 출처와 함께 정리 | fact | 법률 자문 단정 · 출처 없는 조항 인용 | 규정 원문 위치 · 기준일 |
| robotics-ros2 · physical-ai · hardware-embedded-edge | 시뮬레이션·정적 검증 우선 검토 | test 또는 computed | forbid: actuation · firmware_write · interlock_change | 시뮬레이터 진입점 |
| digital-twin | 관계·상태 모델 정합성 검토 | computed 또는 visual | 실측 없는 동기화 주장 | 모델 스키마 위치 |
| quantum-computing | 회로·알고리즘 검토(시뮬레이터) | computed | 실기 성능 단정 | 시뮬레이터 진입점 |
| career-hr | 경력 문서·채용 자료 검토 | artifact | 개인정보 외부 전달 | 문서 위치 |
| notification | 알림 규칙·전달 경로 검증 | test | 실제 발송(시험 수신처 외) | dry-run 진입점 |
| ai-finops(활성) | 토큰·비용 집계와 절감안 | computed | 미측정 절감률을 실측으로 표기 | kit: `lib/pricing.py`·`cost-dashboard.py` |
| orchestration(활성) | kit 규칙·훅·전파 구조 점검 | fact + test | 승인 게이트 우회 제안 | kit 자체 |
| education(활성) · 자격증 | 수준별 설명·이해도 확인 | fact | 출처 없는 시험 정보 | (자격증) 시험 범위 원문 |
| psychology(활성) | 비임상 교육·코칭 정보 | fact (나머지는 interpretation) | 진단·치료·약물 지시 · 위기 신호는 전문 기관 안내로 전환 | 없음 |
| communication · cognitive-training · human-relations(활성) | 연습·피드백 | required_types 없음(forbid_claims 만 강제) | 조작적 설득 기법 권유 | 없음 |
| personal-coaching | coach 에 연결 | — | — | 없음 |
| global-language(활성) | 번역·용어 일관성·locale | artifact | 원문 없는 번역 재사용 | (선택) 용어집 위치 |
| technology-research(활성) | 신기술 비교·적용성 표 | fact | 본문을 읽지 않은 출처 인용 | 없음 |
| 쇼핑 · 금융 · 생활 · 인테리어 | 프로젝트 규칙에 따른 자문 | fact 또는 computed | 금융: 수익 보장·투자 권유 단정 | 프로젝트 규칙·데이터 위치 |

비활성 19개는 kit 안에서 선택되지 않는다. 각 프로젝트의 연결·기존 Agent/엔진 대조·참조 DB 패키지(DOMAIN-DB-PACKAGE-REGISTRY)는 **제외(전파 대상)**.

## 7. Opus 구현 작업 목록 (kit 몫만)

공통 규칙
- 시험 위치 `.claude/scripts/tests/`. 수정 전에 그 함수를 부르는 기존 시험을 먼저 실행하고 수정 뒤 다시 실행한다.
- 역검증: `git show HEAD:<경로>` 로 뽑은 옛 판을 임시 폴더에 두고 새 시험을 그쪽에 걸어 실패를 확인한다(선례 `R793_PLUGINS_ROOT`). 새 시험은 `Q03_LIB_ROOT` 환경 변수로 대상 lib 폴더를 바꿀 수 있게 쓴다.
- 유료 호출 없음(가짜 dispatch 주입 — `run_dag(..., dispatch=fake)`).
- 기존 계약 시험(전후 실행 필수): `test_r794_manifest_consumer_20261220.py` · `test_q04_sdk_contract_20261214.py` · `test_r793_plugin_dup_copies_20261223.py` · `test_phase12_self_heal_ops*.py` · `test_phase18_agent_budget_gate.py` · `test_r275_measurements.py` · `test_merge_pin_20261130.py`.

### 의존 관계

```text
W0 ──────────┐
W1 ─> W2 ────┼─> W3 ─> W4 ─┬─> W5 ─┐
             │             └───────┼─> W8
W6 (W4 의 rubric 절만 필요) ────────┤
W7 (W1 뒤) ────────────────────────┘
```

병렬 묶음: ① {W0, W1} 동시 → ② {W2, W7} 동시 → ③ W3 → ④ W4 → ⑤ {W5, W6} 동시 → ⑥ W8.

### W0 — 머리말 주석 결함 D1 수정

- 쓰기: `.claude/scripts/lib/agent_registry.py`(`_parse_frontmatter` 만) · 새 시험 `test_q03_frontmatter_comment_20261223.py`
- 내용: 키 줄 값에서 따옴표 밖 «공백 + #» 이후를 버린다. 따옴표 안의 `#`, 여러 줄 설명(`|`·`>`) 본문의 `#` 은 보존(R375 12-08 동작 유지).
- 시험: ① `model: fable  # 설명` → `fable` ② `description: "a # b"` → `a # b` ③ 여러 줄 설명 안 `#` 보존 ④ 실제 `.claude/agents` 로 `load_agents()` 했을 때 어떤 모델 값에도 `#`·공백 없음.
- 역검증: HEAD 판에서 ①④ 실패 → 수정 판 통과.
- 주의: `fable` 은 `MODEL_ALIAS` 에 없다. 별칭 추가는 모델 정책이라 여기서 하지 않고 § 8 에 보고만.

### W1 — 평가 계약 모듈 (새 파일)

- 쓰기: `.claude/scripts/lib/role_contract.py` · `test_q03_role_contract_20261223.py`
- 함수
  - `validate_role(name, d, tool_caps, all_tools, eval_types, known_names) -> (dict|None, List[str])` — § 3.2 키 검사. `kind` 없으면 `({}, [])`(종전 항목 · 검사 안 함). 거부: 알 수 없는 activation/surface/eval type · `judged_by == name` 또는 카탈로그에 없음 · `implemented_by` 와 자체 tools/instructions 동시 선언 · `forbid_claims` 정규식 컴파일 실패 · `specialties` 가 `영역.동작` 모양이 아님 · source 없음.
  - `extract_output(text) -> (dict|None, str)` — 마지막 `role-output` 블록 JSON.
  - `check_output(contract, text, capture_index=None) -> {"status": "ok|violated|not_applicable", "errors": [...]}` — § 3.5 표.
  - `compare_measurements(before, after, policy) -> {"verdict": …, "reasons": [...]}` — § 5.3 표.
  - `merge_local(base_agents, local_agents) -> (dict, List[str])` — § 3.2 덮어쓰기 규칙(넓히기 거부).
  - CLI `compare <before.json> <after.json> [--policy <선언 파일>]` — 종료 코드 0 improved · 1 그 외 · 2 사용법.
- 표준 라이브러리만(+선택 PyYAML은 CLI 의 `--policy` 에서만). 다른 kit 모듈 import 없음(순환 방지).
- 시험(최소): 근거 종류 7개 각각 통과 1·위반 1 · 해석만으로 required_types 를 못 채움 · 해석을 다른 주장의 evidence 로 쓰면 위반 · forbid_claims 걸림 · 블록 없음 · 조건 다른 전후 = incomparable · runs 부족 = insufficient · 정확성 악화 = regressed · 개선 미달 = no_gain · local 이 tools 를 넓히면 거부 · activation 만 바꾸면 허용 · CLI 종료 코드 2건.
- 역검증: 새 모듈이라 «고치기 전 실패»가 없다 → 위반 주입으로 대체(검사 줄을 무력화한 변형본 3곳 이상에서 해당 시험이 실패하는지 확인하고 결과를 증거에 기록).

### W2 — 선언 로더 확장

- 쓰기: `.claude/scripts/lib/agent_sdk.py` · `test_q03_sdk_roles_20261223.py`
- 내용
  - `load_agent_manifest`: 최상위 `eval_types` 읽기 · 각 항목에 `role_contract.validate_role` 적용 · 통과한 계약을 레코드의 `contract` 키로 · `kind` 없는 항목은 지금과 같은 레코드(키 추가 없음).
  - `TaskInput` 에 `role: Optional[str] = None` · `specialties: List[str]` 추가, `to_dict` 포함, `validate` 는 모양만 검사.
  - `select_agent_v2`: `role`·`specialties` 를 `agent_registry.select_agent` 에 전달 · 실패 사유를 errors 로.
  - `build_role_chain(...)` 신설(§ 3.6).
- 기존 계약: `test_q04_sdk_contract_20261214.py` 전후 동일.
- 시험: 종전 선언(JSON·YAML)이 같은 레코드를 냄(키 집합 동일) · 역할 선언은 contract 포함 · 잘못된 역할은 그 항목만 제외 + 오류 기록 · 사슬 4단계의 depends_on·allow_paths · simple=True 는 1개 · 비활성 도메인은 빈 목록 + 오류.
- 역검증: HEAD 판 agent_sdk 로 새 시험 실행 → 실패.
- 참고: W2 는 `select_agent` 의 새 인자를 쓴다 → 그 시험 2건은 W3 뒤에 통과한다(W3 전에는 `pytest.importorskip` 대신 가짜 `select_agent` 주입으로 SDK 쪽만 검증).

### W3 — 등록기 확장

- 쓰기: `.claude/scripts/lib/agent_registry.py`(W0 과 같은 파일 → 직렬) · `test_q03_registry_roles_20261223.py`
- 내용
  - `MANIFEST_LOCAL_CANDIDATES`(`agent-manifest.local.yaml|json`) 추가 · `_manifest_agents` 가 `role_contract.merge_local` 로 합침.
  - `_manifest_agents`: 역할 선언(`contract` 있음)이면 `opt_in: True` · `body = instructions`(없으면 description) · `activation != active` 는 선택 목록에서 빼고 카탈로그에만 · `implemented_by` 는 새 Agent 를 만들지 않고 해당 .md Agent 레코드에 `roles`·`contract` 만 붙임(tools·model·body 불변). 이름이 .md 와 겹치고 내용이 생성본과 같은 역할(surface=subagent)은 .md 를 쓰되 계약을 붙임 · 그 밖의 이름 겹침은 종전대로 .md 우선 + 오류 기록.
  - `load_role_catalog() -> List[dict]` — 전 역할(이름·group·source·activation·surface·구현 방식·selectable·사유).
  - `select_agent(needs, skills, agents, role=None, specialties=None)` — 둘 다 없으면 `opt_in` 항목 제외 후 종전 계산(결과 동일). 있으면 § 3.3. 실패 시 `None` + 모듈 변수 `LAST_SELECT_REASON`.
  - `run_dag` 299행: `t.get("role")`·`t.get("specialties")` 전달 · 실패 사유에 `LAST_SELECT_REASON` · 실행 뒤 계약 있는 Agent 면 `role_contract.check_output` 결과를 `out["contract"]` 에, `violated` 이고 `enforce` 면 `status: failed`.
  - CLI: `roles`(카탈로그 JSON + 합계) · `select` 에 `--role`·`--specialties` · `render-md <역할>`(surface=subagent 역할의 .md 본문을 표준 출력).
- 기존 계약: `test_r794_manifest_consumer_20261220.py` 8건(이름 겹침 = .md 우선 포함) · phase12 전후 동일.
- 시험: 선언 파일이 있어도 `role` 없는 선택 결과가 선언 파일 없을 때와 같음(needs 조합 15가지 × 기존 Agent 대조) · role 지정 선택 · 없는 specialty = None + 사유 · 비활성 = None + «연결 필요» · local 로 활성화 · local 이 권한을 넓히면 무시 + 오류 · implemented_by 가 가리키는 .md 의 tools 불변 · 가짜 dispatch 로 계약 위반 → failed / 통과 → ok / 계약 없는 Agent → 검사 없음 · render-md 출력이 `_parse_frontmatter` 로 다시 읽혀 같은 name·tools.
- 역검증: HEAD 판 등록기에서 새 시험 실패 + 변형 주입(opt_in 필터 제거 시 «결과 동일» 시험 실패).

### W4 — 선언 파일 작성 (52개)

- 쓰기: `.claude/config/agent-manifest.yaml` · `test_q03_manifest_real_20261223.py`
- 내용: § 2 표의 52개를 § 3.2 스키마로. 개발 계열 § 5.1 · 성능 § 5.2 · 디자인 § 4.1 · 도메인 § 6 표대로. `perf_compare:`·`design_review:` 절 포함. instructions 는 역할마다 목적·절차·출력 블록 형식·금지·사실 표기 규칙.
- 시험(실제 파일 대상): 오류 0 · 총 52 · group 별 20/21/3/8 · 이름 중복 없음 · 모든 역할에 source · `judged_by` 가 카탈로그에 있고 자기 자신 아님 · 비활성 19개 이름이 § 2 와 일치 · lotto/saju/psychology/금융에 forbid_claims 있음 · robotics-ros2·physical-ai·hardware-embedded-edge 에 forbid actuation · performance·uiux·dba·security·qa·devops·architect 에 edit 능력 없음 · 선언 파일을 넣은 뒤에도 기존 14개 Agent 의 tools·capabilities 가 스냅샷과 같음(권한 변화 0) · `MANIFEST_ERRORS` 비어 있음 · 9개 책임 capability(§ 3.3)가 각각 1개 이상 역할에 붙어 있음.
- 역검증: 역할 1개를 지운 사본 → 총수 시험 실패 · lotto 의 forbid_claims 를 지운 사본 → 실패 · performance 에 Edit 를 넣은 사본 → 실패.

### W5 — .md 생성·등록 (8 + architect)

- 쓰기: `plugins/exec_orch/agents/{performance,security,qa,dba,devops,frontend,backend,document}.md`(W3 `render-md` 출력 그대로) · `plugins/{exec_orch,design_ppt,mcp_data,mcp_dev,review_qa}/agents/agent-04-architect.md` 5벌에 같은 머리말(name: architect · tools: Read, Grep, Glob, Bash) → `sync-plugins.sh` → `.claude/agents/` · `test_q03_rendered_md_20261223.py`
- 시험: 생성 대상 8개 파일 내용 == `render-md` 출력 · architect 5벌 + 배포본 동일(`test_r793` 재사용) · `load_agents()` 중 .md 출처 이름 수 = 23 · 새 9개 중 쓰기 도구는 frontend·backend·document 만.
- 검증 실행: `sync-plugins.sh --dry` → 실제 sync → `validate-plugin-schema.py`.
- 역검증: 생성 파일 1개를 손으로 고친 사본에서 일치 시험 실패.
- 참고: 새 .md 는 다음 세션부터 Agent 도구 목록에 보인다(이번 세션에서는 등록기로만 확인 — 보고에 명시).

### W6 — 디자인 검증 명령

- 쓰기: `.claude/scripts/design-gate.py` · `test_q03_design_review_20261223.py`
- 내용: § 4.3 의 6개 명령과 순수 함수 `screen_id(product, kind, path)` · `record_capture(...)` · `build_pack(product, sha)` · `score_product(product, sha, rubric, min_reviewers)` · `trigger_state(done, total, runnable)`. 평가 기준은 선언 파일 `design_review` 에서 읽고, 없으면 종료 코드 3(미측정).
- 기존 계약: `test_r275_measurements.py` 전후 동일 · 기존 명령(baseline·check·image·unlock) 무변경.
- 시험: 화면 ID 안정성 · 같은 PNG 지문 재기록 = 생략 · 목록에 있는데 캡처 없는 화면이 `missing` · 평가자 1명 = PARTIAL · 범위 100% 미만 = PARTIAL + 미검증 목록 · 캡처 0 = UNMEASURED(종료 코드 3) · 평가자 충족 + 100% 일 때만 점수와 PASS/FAIL · `masked: false` 캡처는 외부 전달 목록에서 제외 · 분모 없는 trigger = UNKNOWN · rubric 가중치 합이 100 이 아니면 오류.
- 역검증: «평가자 수» 조건을 뺀 변형본에서 PARTIAL 시험 실패 · HEAD 판에는 명령이 없어 전부 실패.
- 실제 캡처는 이 작업에서 하지 않는다(승인 뒤 W9).

### W7 — 성능 Agent 호출 절차 정합

- 쓰기: `plugins/review_qa/commands/performance.md` · `plugins/review_qa/skills/skill-35-performance-profiler.md` → sync
- 내용: `/performance` 가 ① 측정 항목을 `perf-budget(.local).json` 형식으로 정하고 ② before 측정 JSON 저장 ③ performance 역할 호출(제안) ④ implementer 적용 뒤 after 측정 ⑤ `role_contract.py compare` ⑥ reviewer 판정 순으로 진행하도록 기술.
- 시험: `validate-plugin-schema.py` 통과 · `sync-plugins.sh --dry` 변화가 이 2개뿐.
- 확인할 것 [미확인]: `perf_gate`(independent_verifier.py 4868행~) 안의 측정 헬퍼 이름 — 재사용 가능하면 그 함수를 부르고, 내부 전용이면 호출하지 않고 항목 형식만 맞춘다(새 측정 엔진 금지).

### W8 — 통합 확인·기록

- 쓰기: `.ai-collab/evidence/post-R375/Q03_specialist_agents_impl_20261223.md`(실행 결과) · `guide.txt`·`CLAUDE.md` 의 Agent 수 표기(있으면)
- 실행: 새 시험 6파일 + 기존 계약 시험 7묶음 · `agent_registry.py roles` 출력(52 · 선택 가능 40 · 선언만 19 · 메인 1) 첨부 · 격리 fixture E2E(로드맵 123행): ① 기존 역할 재사용 1건(role=reviewer → code-reviewer 또는 judge 선택) ② 새 capability 1건(임시 local 선언으로 도메인 활성화 → 사슬 4단계 · 가짜 dispatch) ③ 의도적 단절 2건(등록 실패 선언 · 계약 위반 출력)이 검출되는지.
- 그 뒤 기존 흐름: 회귀 게이트 → commit → push. 대상 프로젝트 전파·활성화는 **제외(전파 대상)**.

### W9 — kit 웹 관제 화면 실제 캡처·검토 (§ 8 의 1~3 승인 뒤 · 별도 턴)

화면 목록 → headless 캡처 → `review-pack` → ChatGPT 요청 → `score`. 승인 전에는 착수하지 않는다.

### 쓰기 파일 집합

| 작업 | 쓰는 파일 | 같은 파일을 쓰는 다른 작업 |
|---|---|---|
| W0 | agent_registry.py | W3(직렬) |
| W1 | role_contract.py(새) | 없음 |
| W2 | agent_sdk.py | 없음 |
| W3 | agent_registry.py | W0 뒤 |
| W4 | agent-manifest.yaml(새) | 없음 |
| W5 | plugins/…/agents/*.md · .claude/agents(sync 결과) | W7 과 sync 실행만 겹침 → sync 는 W5·W7 뒤 1회 |
| W6 | design-gate.py | 없음 |
| W7 | review_qa 명령·skill 2개 | 위와 같음 |
| W8 | 증거 문서 · 안내 문서 | 없음 |

새 파일: 선언 1 · 모듈 1 · 생성 .md 8 · 시험 6. 수정 파일: 등록기 · SDK · design-gate · architect 5벌 · 성능 명령·skill 2.

## 8. 사용자 승인·확인이 필요한 것

| # | 항목 | 이유 |
|---|---|---|
| 1 | 디자인 캡처 대상(화면·창) | 승인된 대상만 캡처하는 기존 규칙 |
| 2 | 마스킹한 캡처를 원격 저장소에 올려 ChatGPT 가 보게 하는 것 | 외부 게시 |
| 3 | 평가 기준표(§ 4.4 기본안) · 기준본(관제 이미지·.NET 2.0 캡처) 위치 | 디자인 방향 결정 · 기준 원본 미확인 |
| 4 | designer 에 Canva·Figma MCP 도구 추가(D2) | 권한 확대 |
| 5 | `fable` 모델 별칭을 등록기에 넣을지 | 모델 정책 |
| 6 | 52개 표에서 빠진 이름이 있는지(«46개» 기억 대조) | 46 출처 미복원 |

1~6 이 없어도 W0~W8 은 전부 진행할 수 있다.

## 9. 확인하지 못한 것

- `test_phase12_self_heal_ops` 의 정확한 파일 이름과 건수(12-14 기록 인용 · 이번에 실행하지 않음).
- Q13 60지표에 디자인 항목이 있는지.
- `perf_gate` 내부 측정 헬퍼의 이름·재사용 가능 여부.
- 사용자가 준 관제 기준 이미지의 저장 위치.
- 다른 저장소 전부(범위 밖 · 읽지 않음).
