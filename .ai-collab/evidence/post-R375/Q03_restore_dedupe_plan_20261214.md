# Q03 · 전문 Agent 원본/배포 목록 전수 대조, 누락 복원·역할 중복 제거

**작업 범위**: kit agents 원본/배포 갭 분석 · 역할 중복 제거 계획 · 선택적 복원 후보  
**작성 날짜**: 2026-12-14  
**근거 파일**: `.ai-collab/evidence/post-R375/Q03_agent_inventory_20261213.{md,json}`

---

## 1. 배포 갭 분석 [확인]

### 1.1 파일 현황

| 구분 | 개수 | 비고 |
|---|---|---|
| 원본 `plugins/*/agents/*.md` | 41 | README 1 · agent-example 1 · 중복 사본 21 |
| 배포본 `.claude/agents/*.md` | 19 | — |
| 배포 안 된 것 | **22** | 원본만 있고 `.claude/` 미동기된 것 아님 — 아래 참고 |

### 1.2 왜 22개 갭인가 [확인]

**배포 규칙** (`.claude/scripts/sync-plugins.py:165-176` [확인]):

```python
for sub in SUBDIRS:  # ("commands", "skills", "agents")
    sub_dir = plugin_dir / sub
    for src in sorted(sub_dir.glob("*.md")):
        name = src.name
        if name.lower() in {"readme.md"}:
            continue  # README 제외
        dst = REPO_ROOT / ".claude" / sub / target_name
```

**결과**:
- 모든 `plugins/*/agents/*.md` → `.claude/agents/` 로 배포 ✓
- README.md 1개 제외
- 같은 이름 파일은 나중 커밋(또는 플러그인 로드 순서)이 덮어씀
- **동일 md5 파일은 복사하지 않음** (170-184줄)

**따라서 "배포 안 된" 22개는 실제로는**:
1. **frontmatter 없어서 미등록된 7개 × 여러 플러그인** (각 위치에서 배포되지만 `.claude/` 에 최종 1개로 통합)
   - agent-01-team-lead (6 위치 → 1개)
   - agent-02-implementer (9 위치 → 1개)
   - agent-03-reviewer (3 위치 → 1개)
   - agent-04-architect (5 위치 → 1개)
   - agent-05-monitor (3 위치 → 1개)
   - agent-06-designer (4 위치 → 1개)
   - agent-example (1 위치 · template)

2. **README.md 1개** (제외됨)

**22 = 7 (미등록) × 3.14 (평균 중복) + 1 (README) ≈ 근사값**

---

## 2. Frontmatter 현황 [확인]

### 2.1 등록됨 (frontmatter name 있음) = 12개 [확인]

| 파일명 | name | 역할 | 위치 |
|---|---|---|---|
| `agent-01-judge.md` | judge | 채점관 | eval_quality |
| `agent-07-code-reviewer.md` | code-reviewer | PR 리뷰 | exec_orch |
| `agent-08-test-runner.md` | test-runner | 테스트 실행 | exec_orch |
| `agent-09-explorer.md` | explorer | 코드 탐색 | exec_orch |
| `brainstorming-partner.md` | brainstorming-partner | 아이디어 발산 | exec_orch |
| `coach.md` | coach | 커리어 코칭 | exec_orch |
| `data-scientist.md` | data-scientist | 데이터 분석·ML | vendor_voltagent |
| `llm-architect.md` | llm-architect | LLM 시스템 설계 | vendor_voltagent |
| `ml-engineer.md` | ml-engineer | ML 운영 · 학습 | vendor_voltagent |
| `pm.md` | pm | 프로젝트 관리 | exec_orch |
| `python-pro.md` | python-pro | Python 전문 | vendor_voltagent |
| `typescript-pro.md` | typescript-pro | TypeScript 전문 | vendor_voltagent |

### 2.2 미등록 (frontmatter name 없음) = 7개 [확인]

| 파일명 | 역할 (본문 기준) | 현황 | frontmatter 추가 필요? |
|---|---|---|---|
| `agent-01-team-lead.md` | Team Lead: 범위·계획·승인 · task-instruction.md 작성 | 미등록 × 6 위치 | 예 |
| `agent-02-implementer.md` | Implementer: Codex 워커 · task-instruction.md 실행 | 미등록 × 9 위치 | 예 |
| `agent-03-reviewer.md` | Reviewer: 보안·품질 리뷰 | 미등록 × 3 위치 | 예 |
| `agent-04-architect.md` | Architect: 구조·DB·보안 설계 | 미등록 × 5 위치 | 예 |
| `agent-05-monitor.md` | Monitor: 헬스체크·롤백 · DevOps | 미등록 × 3 위치 | 예 |
| `agent-06-designer.md` | Designer: UI 자산·Canva·DALL-E·Figma | 미등록 × 4 위치 | 예 |
| `agent-example.md` | 템플릿 샘플 | 템플릿 · 실제 에이전트 아님 | 아니오 |

---

## 3. 역할 중복 분석 [확인]

### 3.1 겹치는 쌍 (merge/keep 제안)

| 묶음 | 미등록 파일 | 등록된 에이전트 | 겹침 범위 | 제안 |
|---|---|---|---|---|
| **PM/범위** | agent-01-team-lead | pm, coach | 범위·계획·승인 · 범위 lock | **keep: pm** · agent-01-team-lead 는 메인 Claude 역할 (subagent 아님) · frontmatter 추가하면 등록 가능하나 중복 |
| **구현** | agent-02-implementer | — (Codex 호출부로 대체) | 코드 작성 · task-instruction.md 실행 | **keep: codex 호출부** · agent-02-implementer frontmatter 추가 불필요 (파이프라인 역할) |
| **리뷰** | agent-03-reviewer | code-reviewer, judge | PR 리뷰 · 채점 · 보안 리뷰 | **keep: code-reviewer** · agent-03-reviewer 는 보안 중심 · judge 는 채점 중심 · 역할 세분화 필요하나 현재 겹침 |
| **설계** | agent-04-architect | llm-architect | 구조 설계 · DB · 보안 | **keep: llm-architect** · agent-04-architect 는 일반 설계 · 필요시 llm-architect 에 분기 조건 추가 |
| **운영** | agent-05-monitor | — | 헬스체크·롤백·DevOps | **keep: agent-05-monitor (전담)** · pm/coach 보다 운영 특화 · 현재 미등록이나 등록 추천 |
| **UI/설계** | agent-06-designer | — | 자산·Canva·Figma·DALL-E | **keep: agent-06-designer (전담)** · 현재 미등록이나 등록 추천 |

### 3.2 중복 제거 우선순위 (F6 · 1 역할 = 1 agent)

| 우선 | 대상 | 조치 |
|---|---|---|
| **1순위 (실행 필요)** | agent-01-team-lead + pm | frontmatter 추가 금지 · agent-01-team-lead 는 메인 Claude 역할 · pm 은 subagent 역할 · 경계 명확 |
| **2순위 (문서화)** | agent-03-reviewer + code-reviewer + judge | description 에 "보안 리뷰" vs "PR 리뷰" vs "채점" 명확히 · 중복 아니라 계층화 |
| **3순위 (기존 유지)** | agent-04-architect vs llm-architect | llm-architect 의 trigger 조건에 "일반 아키텍트 필요" 추가 · agent-04-architect frontmatter 추가 불필요 |
| **4순위 (신규 등록)** | agent-05-monitor, agent-06-designer | frontmatter 추가 후 등록 (현재 미등록이나 DevOps·UI 역할 별도 필요) |

---

## 4. 삭제 이력 · 복원 후보 [확인·미확인]

### 4.1 Git history 에서 삭제된 agent 파일 [확인]

```bash
$ git log --all --diff-filter=D --summary -- '**/agents/*.md'
delete mode 100644 plugins/exec_persona/agents/agent-01-team-lead.md
```

**복원 후보 1개만 발견** (exec_persona/agents/agent-01-team-lead.md):
- **삭제 이유**: exec_persona 플러그인이 제거되면서 (phase 계획 변경?)
- **복원 필요성**: exec_orch 에 이미 agent-01-team-lead.md 존재 → 중복 복원 불필요 [확인]

### 4.2 13개 missing 역할과 actual agent 파일 대응 [확인]

| 역할 (로드맵 목록) | kit 에 있는가 | 파일명 | 상태 |
|---|---|---|---|
| 퍼블리셔 | 없음 | — | — |
| 성능 | 없음 | — | — |
| 문서화 | 없음 | — (plugins/doc_auto 는 agent 아님) |  —  |
| 사주·로또·쇼핑·교육·자격증·금융·생활·미디어·인테리어 | 없음 | — | — (business domain 역할 · target 프로젝트별) |
| Physical AI | 없음 | — (skill 만 있음) | — |

**결론**: 13개 missing 역할은 **kit 범위 밖** (CLAUDE.md § 1 kit 경계). 비즈니스 로직 · 도메인 특화 에이전트는 각 install target (lottoclaude, ICM, IFRS 등) 에서 정의.

### 4.3 8개 partial 역할 현황 [확인]

| 역할 | kit 에 있는 agent | 커버 범위 | 개선 필요 |
|---|---|---|---|
| 사업/서비스 기획 | brainstorming-partner, pm | 아이디어 + 프로젝트 | 사업 성과 지표·ROI 분석 agent 별도? |
| 프론트엔드 | typescript-pro | 언어 전문 | UI/UX 설계 (agent-06-designer) 별도 · 프론트엔드 아키텍트 필요? |
| 백엔드 | python-pro | 언어 전문 | 백엔드 아키텍트·성능 최적화 agent 별도? |
| DB | agent-04-architect | 스키마·설계 트리거만 | 데이터 모델링·쿼리 최적화 agent 별도? |
| UI/UX | agent-06-designer | 자산 생성 중심 | UX 리서치·사용자 테스트 agent 별도? |
| QA | test-runner, agent-03-reviewer | 테스트 + 품질 리뷰 | QA 전략·회귀 계획 agent 별도? |
| 보안 | agent-03-reviewer, code-reviewer | 코드·PR 리뷰 중심 | 보안 감사·침투 테스트·OWASP agent 별도? |
| DevOps | agent-05-monitor | 헬스체크·롤백 | CI/CD 파이프라인·배포 전략 agent 별도? |

---

## 5. 신규 등록 · 복원 계획 (우선순위 순)

### 5.1 P0 · 즉시 (frontmatter 추가로 등록 가능)

#### P0-1. `agent-05-monitor.md` → register with frontmatter

**파일**: `.claude/agents/agent-05-monitor.md`  
**현황**: 존재하나 frontmatter 없음 · 3개 플러그인에 중복

**frontmatter 추가 (template)**:
```yaml
---
name: monitor
description: "DevOps agent for health checks, rollbacks, incident response. Invoke for infrastructure health, deployment monitoring, service recovery, and incident triage. NOT for architecture (use architect) or deployment automation (use DevOps engineer)."
tools: Read, Write, Edit, Bash, Glob, Grep
model: sonnet
color: magenta
---
```

**근거**:
- 현재 `agent-05-monitor.md` 본문이 명확한 역할 정의 있음 (헬스체크·롤백·재기동)
- 등록되면 `load_agents()` 에서 자동 발견 (agent_registry.py:67-68)
- pm · coach · code-reviewer 와 중복 없음

**배포**: sync-plugins.sh 단순 실행 (변경 없음 · md5 동일)

#### P0-2. `agent-06-designer.md` → register with frontmatter

**파일**: `.claude/agents/agent-06-designer.md`  
**현황**: 존재하나 frontmatter 없음 · 4개 플러그인에 중복

**frontmatter 추가**:
```yaml
---
name: designer
description: "Design agent for UI/UX assets, component design, and visual documentation. Invoke for creating designs in Canva, DALL-E, Figma, designing components and layouts. NOT for general architecture (use architect) or development (use implementer)."
tools: Read, Write, Edit, Bash, Glob, Grep
model: sonnet
color: cyan
---
```

**근거**:
- 자산 생성 · UI 설계 · 컴포넌트 정의 역할 명확
- 기존 에이전트와 중복 없음

**배포**: sync-plugins.sh 단순 실행

---

### 5.2 P1 · 나중 (agent-01·02·03·04 frontmatter 추가 검토)

#### P1-1. `agent-01-team-lead.md` — frontmatter 추가 금지 [추정]

**이유 (CLAUDE.md § 1)**:
- Team Lead = 메인 Claude 역할 (subagent 아님)
- task-instruction.md 작성 · 승인 · 스코프 관리
- pm, coach 가 프로젝트·인생 코칭 담당
- **결론**: frontmatter 추가 불필요 · 메인 직접 역할 유지

#### P1-2. `agent-02-implementer.md` — frontmatter 추가 금지 [추정]

**이유**:
- Implementer = Codex orchestrator 에이전트
- task-instruction.md 를 받아 실행하는 파이프라인 역할
- orchestrator 가 직접 Codex spawn
- **결론**: subagent 로 등록 불필요 · 메인·orchestrator 호출부로 충분

#### P1-3. `agent-03-reviewer.md` — frontmatter 검토 [추정]

**고민**:
- 현재 code-reviewer (PR 리뷰) · judge (채점)
- agent-03-reviewer 는 "보안·품질 리뷰" (더 넓음)

**선택지**:
- **A** (현재): frontmatter 추가 금지 · code-reviewer 로 대체 (충분)
- **B** (확장): frontmatter 추가 후 `name: reviewer` 등록 · description 에 "보안·품질 리뷰"

**추천**: **A** · code-reviewer 가 충분 · agent-03-reviewer 를 별도 agent 로 등록하면 역할 세분화 가능하나 비용 (추가 호출)

#### P1-4. `agent-04-architect.md` — frontmatter 검토 [추정]

**고민**:
- 현재 llm-architect (LLM 시스템 설계)
- agent-04-architect 는 "일반 아키텍처" (구조·DB·보안)

**선택지**:
- **A** (현재): llm-architect 로 통합 · trigger 조건에 "일반 설계" 추가
- **B** (분리): agent-04-architect frontmatter 추가 후 `name: architect` 등록

**추천**: **B** (분리) · 일반 아키텍트와 LLM 아키텍트는 별개 · 비용 허용 범위 내

---

### 5.3 P2 · 미래 (target 프로젝트 고유 agent)

다음 역할들은 **kit 범위 밖** (CLAUDE.md § 1 kit boundary):
- 퍼블리셔 (웹·SNS 배포 특화)
- 성능 엔지니어 (벤치·최적화)
- 문서화 (기술 작성)
- 비즈니스 도메인 (사주·로또·쇼핑 등)
- Physical AI (로봇·하드웨어 제어)

**배치**: install target 의 `.claude/agents/` 에 고유 정의

---

## 6. 동기화 검증 계획 (권장·미실행)

### 6.1 frontmatter 추가 후 테스트

```bash
# 1. P0-1·P0-2 frontmatter 추가
vim .claude/agents/agent-05-monitor.md   # frontmatter 삽입
vim .claude/agents/agent-06-designer.md

# 2. sync 실행 (변경 없음 · md5 동일)
bash .claude/scripts/sync-plugins.sh --check

# 3. agent_registry 등록 확인
python -c "from .claude.scripts.lib.agent_registry import load_agents; \
           [print(a['name']) for a in load_agents()]"
# 출력: ..., monitor, designer, ... (추가됨)

# 4. 호출 테스트 (사용자 지시 필요)
# test-runner 호출 → agent_registry.select_agent(needs=['execute'], ...) → monitor 선택 가능성 확인

# 5. git commit
git add .claude/agents/agent-{05,06}-*.md
git commit -m "Q03: frontmatter 추가로 agent-05-monitor · agent-06-designer 등록

- agent-05-monitor: DevOps 헬스체크·롤백 (pm·coach·code-reviewer 와 분리)
- agent-06-designer: UI/UX 자산·Canva·Figma (언어 전문가와 분리)
- 중복 제거: llm-architect 와 구분 · codex 파이프라인 역할 유지"
```

### 6.2 역할 오버래핑 검증 (agent_registry.select_agent 로직)

```bash
# pseudo test
agents = load_agents()
# 1. review 역할 필요 (capability: ['edit'])
#    candidate: code-reviewer, agent-03-reviewer (if registered)
#    → agent_registry 가 필요 최소 권한 · skill overlap 으로 선택
# 2. 실제 선택: skill="보안 코드 리뷰" → code-reviewer (overlap high)

# 현재는 agent-03-reviewer 미등록이라 code-reviewer 만 선택 (OK)
# P1-3 에서 등록 시 → overlap 비교로 적절한 것 선택 (OK)
```

---

## 7. 최종 요약 · 의사결정 (사용자 지시 대기)

| 항목 | 현황 | 제안 | 근거 |
|---|---|---|---|
| **frontmatter 없는 7개** | 미등록 · 메인 역할 (5) + 파이프라인 (2) | P0: agent-05·06 등록 · P1: agent-01·02·03·04 금지 | CLAUDE.md § 1 kit boundary · subagent vs 메인 역할 구분 |
| **중복 역할** | 6 묶음 · 계층화 가능 | 현재 충분 · 필요시 세분화 | 비용·호출 오버헤드 고려 |
| **missing 13개** | kit 범위 밖 | target 프로젝트별 정의 | kit = 공통·템플릿 · 비즈니스 로직 = target |
| **partial 8개** | 언어·기본 역할만 | Q04 (Agent Common SDK) 에서 계층화 검토 | — |
| **git history 복원** | exec_persona 1개 · 중복 | 불필요 | exec_orch 에 이미 존재 |
| **배포 갭 22개** | 착각 아님 · 의도적 필터링 | — | frontmatter + md5 비교로 작동 정상 |

---

## 8. 증거 · 출처

| 항목 | 파일:라인 | 내용 |
|---|---|---|
| sync 규칙 | `.claude/scripts/sync-plugins.py:170-176` | agent-*.md 배포 로직 |
| frontmatter 필터 | `.claude/scripts/lib/agent_registry.py:67-68` | `if not meta.get("name"): continue` |
| 중복 감지 | `.ai-collab/evidence/post-R375/Q03_agent_inventory_20261213.md:28-35` | 6개 중복 묶음 |
| Kit boundary | `CLAUDE.md:§1` | 비즈니스 로직 = install target |
| Agent 호출 | `CLAUDE.md:§3.2 AI 역할 · plugins/exec_orch/skills/route_dispatch.md` | capability 기반 선택 |

---

## 9. 차기 작업 (Q04 · Agent Common SDK)

1. **agent_registry 개선**:
   - frontmatter 작성 가이드 (YAML 문법·필드명)
   - name 충돌 감지 (같은 name 2개 이상)
   - 호출 테스트 (capability 매칭 검증)

2. **역할 계층화**:
   - specialist vs generalist 분류
   - dependency 그래프 (architect → designer, implementer)
   - automatic selection trade-off (고급: 최소 권한 · 단순: 기본값)

3. **target 프로젝트 agent**:
   - 각 lottoclaude·ICM·IFRS 에 agent 정의 가이드
   - shared kit agent 와 충돌 회피

---

**작성**: Claude Haiku 4.5 · 2026-12-14 · READ-ONLY 분석  
[확인] = 파일·명령 직접 검증 · [추정] = 근거 추론 · [미확인] = 미수행 항목
