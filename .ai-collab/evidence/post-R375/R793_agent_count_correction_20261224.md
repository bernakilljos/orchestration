# R793 Q03 — 에이전트 현황 정정 (2026-12-24 18:1x · 기준 main 9cddf436 · 문서만)

- 계기: 임시 독립 검토자 Claude 정정 지시(기준 722fb4d1) · 같은 날 CLI 답변이 «플러그인 후보 63» 과 «에이전트 수» 를 한 표에 섞음
- 재현: `.claude/config/agent-manifest.yaml` 의 `agents` 목록 집계 · `pytest .claude/scripts/tests/test_q03_*.py .claude/scripts/tests/test_r793_plugin_dup_copies_20261223.py`

## 1. 에이전트 (역할) — [확인 · 18:1x CLI 재집계]
| 구분 | 수 | 근거 |
|---|---|---|
| 선언 | 52 | `agent-manifest.yaml` `agents` · 전부 kind=role |
| 활성 | 32 | activation=active (PM·기획·설계·개발·프론트·백엔드·DB·디자인·UI/UX·퍼블리셔·QA·보안·성능·문서·교육·미디어 등) |
| 메인 | 1 | activation=main (team-lead = 메인 Claude) |
| 연결 필요 | 19 | activation=requires_binding (사주·로또·쇼핑·자격증·금융·생활·인테리어·내부통제·감사 등) — 각 프로젝트의 실제 자료(예: 사주 = 만세력 계산 규칙)를 연결해야 켜지는 설계 · 고장 아님 |
| 시험 | 125 passed | q03 7파일 + r793 1파일 (18:1x 실행) |

- 정정: 같은 날 CLI 답변의 «교육·미디어 등 전문 사업 에이전트는 만들지 않음» 은 틀림 — education·media 는 활성 역할로 있음
- 실제 로드 40 (검토자 실측 · 이번에 다시 세지 않음 [미재현])

## 2. 플러그인 후보 (에이전트와 별개)
- «63» = 로드맵 **플러그인 후보** 수 (`Q03_roadmap63_dedupe_20261224.md`) · 에이전트 수와 한 표에 섞지 않는다
- C4(정본 없음) 33개 재분류 후보 (검토자 제안 · 정본 파일 존재만 확인 대상):
  | 후보 | 이미 있는 정본 |
  |---|---|
  | ai_finetune | `.claude/skills/ai-finetune-pipeline.md` |
  | db_migrate | `.claude/skills/skill-32-db-migration.md` |
  | db_query-opt · data_quality | `.claude/agents/dba.md` |
  | i18n_locale | `.claude/skills/skill-31-i18n.md` |
  | cost_dashboard · ai_embedding | 원래 뜻 확인 뒤 분류 (지금 분류 안 함) |
  - 나머지 26개: 실제로 없음 · 지금 만들지 않음 · 나중에 만든다면 DB 백업 · ISMS-P 점검 · 부하 시험 먼저 (검토자 추천)

## 3. 옛 숫자
| 숫자 | 정리 |
|---|---|
| 57 | 0f9b60c1(10-02) 시점 원본 38 + 배포 19 파일 · 재계산 완료 (검토자 이력 재집계 [검토자 실측]) |
| 46 | main 이력에 해당 파일 수 없음 (44 다음 54) · «출처 없음» 으로 종료 제안 — 사용자 확인 뒤 닫음 |

## 4. 남은 일 (새 역할·플러그인 만들지 않음)
- 활성 역할 3개(qa · performance · document)에 실제 작은 일을 맡겨 결과·비용 기록 (선택만 확인됐고 실제 성과 기록은 없음)
- 순서: 승인 위임 보완 → 훅 프로세스 줄이기 → 두 차선 다음
