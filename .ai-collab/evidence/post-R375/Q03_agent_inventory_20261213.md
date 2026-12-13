# Q03 전문 Agent 목록 정리 (준비 단계) — 2026-12-13

- 범위: 목록 정리만. agent 파일·코드 추가/수정 없음, 커밋 없음.
- 근거 데이터: 같은 폴더 `Q03_agent_inventory_20261213.json` (저장소 밖 임시 폴더 스크립트 `inventory.py`·`roadmap_count.py`·`assemble.py` 출력).
- 로드맵 요구: «확정 총수 아님 · 없는 역할 임의 확정 금지 · 46/57 차이표» (`.ai-collab/post-R375-roadmap.md:18-19,43`).

## 1. 총수 [확인]

| 구분 | 개수 | 비고 |
|---|---|---|
| 원본 `plugins/*/agents/*.md` | 41 파일 | 16개 플러그인 · 서로 다른 파일명 20 (README 1·_template 1 포함) |
| 배포본 `.claude/agents/*.md` | 19 파일 | |
| 둘 다 있고 해시 동일 | 19 | 해시 다름 0 |
| 원본만 | 1 | `plugins/exec_orch/agents/README.md` (색인 문서 · agent 아님) |
| 배포만 | 0 | |
| frontmatter `name` 있는 등록 가능 subagent | 12 | brainstorming-partner, coach, code-reviewer, data-scientist, explorer, judge, llm-architect, ml-engineer, pm, python-pro, test-runner, typescript-pro |
| frontmatter 없음(Claude Code·`agent_registry.load_agents` 가 건너뜀) | 7 | agent-01-team-lead, 02-implementer, 03-reviewer, 04-architect, 05-monitor, 06-designer, agent-example |

- 그 밖의 위치: `setup/templates`·`setup/modules` 에 agent 정의 없음, 사용자 글로벌 agents 폴더 0개 [확인]. `.claude/scripts/lib/agent_registry.py` 는 `.claude/agents` 만 읽는 소비자.
- 실제 역할 수(템플릿·README 제외, 중복 사본 1개로): **18** (등록 12 + 미등록 파이프라인 역할 6).

## 2. 원본 ↔ 배포 대조 [확인]

불일치 0건. 원본 사본 중복: implementer ×9, architect ×5, designer ×4, team-lead ×3, reviewer ×3, monitor ×3 → 동일 해시 사본 21개 (배포 시 1개로 합쳐짐). 누락 복원 대상 없음 (2026-11-23 `50775bf7` 에서 pm·coach·brainstorming-partner 원본 복원 완료 이력).

## 3. 역할 중복 후보 [추정 · 설명문 기준]

| 묶음 | 파일 | 겹침 |
|---|---|---|
| 리뷰 | agent-03-reviewer · agent-07-code-reviewer · agent-01-judge | 보안·품질 리뷰 / PR 리뷰 / 채점 |
| 총괄·기획 | agent-01-team-lead · pm | 범위·계획·승인 |
| 구현 | agent-02-implementer · python-pro · typescript-pro | Codex 워커 vs 언어 전문가 |
| 설계 | agent-04-architect · llm-architect | 일반 vs LLM 설계 |
| 데이터·ML | data-scientist · ml-engineer | 분석 vs 운영 ML |
| 탐색 | agent-09-explorer | Claude Code 내장 Explore 와 겹침 |

## 4. 확인 목록 대응 (agent 파일 기준 · skill/command 는 agent 로 세지 않음)

| 역할 | 판정 | 근거 (`.claude/agents/`) |
|---|---|---|
| PM | 있음 | pm.md |
| 사업/서비스 기획 | 부분 | brainstorming-partner.md, pm.md (사업기획 전담 없음) |
| 아키텍트 | 있음 | agent-04-architect.md(미등록), llm-architect.md |
| 개발 | 있음 | agent-02-implementer.md(미등록), python-pro.md, typescript-pro.md |
| 프론트엔드 | 부분 | typescript-pro.md (언어 전문) |
| 백엔드 | 부분 | python-pro.md (언어 전문) |
| DB | 부분 | agent-04-architect.md (DB 스키마 트리거만) |
| 디자인 | 있음 | agent-06-designer.md(미등록) |
| UI/UX | 부분 | agent-06-designer.md |
| 퍼블리셔 | 없음 | — |
| QA | 부분 | agent-08-test-runner.md, agent-03-reviewer.md, agent-01-judge.md |
| 보안 | 부분 | agent-03-reviewer.md (리뷰 항목) · plugins/sec_scan·sec_guidance 는 agent 아님 |
| 성능 | 없음 | — |
| 코드리뷰 | 있음 | agent-07-code-reviewer.md |
| DevOps | 부분 | agent-05-monitor.md(미등록 · 헬스체크·rollback) |
| 문서화 | 없음 | plugins/doc_auto 는 agent 아님 |
| 사주·로또·쇼핑·교육·자격증·금융·생활·미디어·인테리어 | 없음 | — (교육: coach.md 는 커리어 코칭 · 미디어: music_studio·mcp_media 는 agent 아님) |
| Physical AI | 없음 | skill `plugins/exec_orch/skills/ai-physical-world-models.md` 만 |

합계: 있음 5 · 부분 8 · 없음 13 (26개 중). install 대상 프로젝트(예: lottoclaude) 고유 agent 는 조사 범위 밖 [미확인].

## 5. 46개 · 57개 기록

| 기록 | 출처 | 집계 기준 |
|---|---|---|
| 57 | `docs/ORCHESTRATION_AUDIT_2026-10-27.md:23` (커밋 `5e49da4b`, 2026-10-27) | 그 커밋 시점 `plugins/*/agents/*.md` 38(README·_template·플러그인별 동일 사본 포함) + `.claude/agents/*.md` 19 = 57 — git ls-tree 재계산 일치 [확인]. 고유 역할 수가 아니라 파일 수. 같은 기준 현재 60 |
| 46 | [미확인] | 저장소 md/txt/json, git log 제목·본문(전 브랜치), orca.db 텍스트 컬럼(읽기 전용) 검색 — 지시 문구(`.ai-collab/reviews/R375.md:1959`, post-R375-roadmap) 외 출처 없음. 원본 46개 목록 미복원 |

## 6. 로드맵(docs/2026-04-19/로드맵.md) 원문 재집계 [확인]

| Phase | 헤더 표기 | 요약표 | 원문 세부 항목 실제 수 | 현재 plugins/ 에 같은 이름 존재 |
|---|---|---|---|---|
| 1 | 4개 | +3 | 4 (### 1.1~1.4) | 4: exec_scheduler, mcp_social, cost_youtube, design_web |
| 2 | 13개 | +13 | 16 (표 5+3+4+2+2) | 3: mcp_queue, design_pdf, design_video |
| 3 | 10개 | +10 | 43 (코드블록 10 묶음) | 1: ai_rag |
| 합계 | — | 26 | **63** | 8 |

- Phase 3 의 «10개» 는 카테고리(ai_·sec_·infra_·…) 수, 세부 이름은 43 [확인]. Phase 2 «13» 과 16 차이는 «spec 생성됨» 표기 3개(mcp_queue·design_pdf·design_video) 추가 때문으로 보임 [추정].
- 로드맵 이름과 다른 이름으로 존재: sec_scan·sec_guidance(↔sec_*), test_gen(↔test_*) — 대응 여부 미판정.
- 현재 plugins/ 디렉터리 37개 (_template 제외).

## 7. 범위 밖 발견 (제안만 · 미수정)

- `agent-01-judge.md`·`agent-07-code-reviewer.md` 의 `model: fable  # …` 줄 주석을 `agent_registry._parse_frontmatter` 가 지우지 않음 → `agent_registry.py list` 출력 model 값이 주석까지 포함된 문자열 [확인]. DAG dispatch 시 모델 이름 오류 가능 [추정].
- frontmatter 없는 6개 파이프라인 역할은 subagent 로 호출 불가 — Q04(Common SDK) 에서 처리 여부 결정 필요.
