# R793 Q03 — 63 로드맵 후보 중복 제거 기준 · 실제 비교 (2026-12-24 03:06 · HEAD e409f675 · 읽기 전용 · 소스 변경 없음)

- 요구: 리뷰 781e2cdc(12-23 14:51) P1 «63 plugin 후보 중복 제거 기준과 원본/배포 목록 실제 비교·호출 fixture 제출»
- 재현: `python -X utf8 .ai-collab/evidence/post-R375/Q03_roadmap63_dedupe_20261224.py` (종료 0 = 63개·정본 파일 전부 존재)
- 이름 63개 = 12-13 `Q03_agent_inventory_20261213.json` roadmap.names 재사용 (로드맵 원문 재집계 · 다시 파싱 안 함)

## 기준 (먼저 맞는 것 하나)
| 기준 | 뜻 | 수 |
|---|---|---|
| C1 | 같은 이름 plugin 있음 | 8 |
| C2 | 이름은 달라도 같은 기능 정본이 있음 → 새로 만들지 않음 (정본 파일 존재를 스크립트가 확인 · 같은 기능 판단은 사람 = [추정]) | 15 |
| C3 | kit 범위 밖 — 생활·사업 업무 도메인 = 설치 대상 프로젝트 몫 (12-23 사용자 «kit = 인프라·설계») [추정 분류] | 7 |
| C4 | 후보 유지 — 정본 없음 · 필요해지면 새로 (지금 만들지 않음) | 33 |

## 원본/배포 목록 실제 비교 (Agent) [확인 · 12-24 실측]
- 원본 `plugins/*/agents/*.md` 48파일 → 고유 이름 27 · 배포 `.claude/agents/*.md` 27 · 이름 차이 0
- 같은 배포 이름 원본 사본 내용 일치: 12-23 eb4ff31d `Q03_plugin_dup_copies_20261223.md` (294그룹 중 1그룹 불일치 → 정합 · 시험 `test_r793_plugin_dup_copies_20261223.py` HEAD 판 1 fail → 작업본 1 pass)

## 대조표
| 이름 | 기준 | 근거 |
|---|---|---|
| exec_scheduler | C1 | plugins/exec_scheduler |
| mcp_social | C1 | plugins/mcp_social |
| cost_youtube | C1 | plugins/cost_youtube |
| design_web | C1 | plugins/design_web |
| cost_instagram | C2 | .claude/commands/ig-upload.md |
| cost_blog | C2 | .claude/commands/design_web-blog.md |
| cost_affiliate | C4 | 정본 없음 |
| cost_dashboard | C4 | 정본 없음 |
| cost_saas | C4 | 정본 없음 |
| perf_monitor | C2 | .claude/commands/performance.md |
| perf_loadtest | C4 | 정본 없음 |
| perf_optimize | C2 | .claude/commands/performance.md |
| mcp_payment | C4 | 정본 없음 |
| mcp_analytics | C4 | 정본 없음 |
| mcp_ai | C4 | 정본 없음 |
| mcp_queue | C1 | plugins/mcp_queue |
| design_pdf | C1 | plugins/design_pdf |
| design_video | C1 | plugins/design_video |
| growth_ab | C4 | 정본 없음 |
| growth_funnel | C4 | 정본 없음 |
| ai_rag | C1 | plugins/ai_rag |
| ai_vectordb | C2 | .claude/commands/exec_offline-vector.md |
| ai_finetune | C4 | 정본 없음 |
| ai_eval | C2 | plugins/eval_quality |
| ai_embedding | C4 | 정본 없음 |
| sec_ismsp | C4 | 정본 없음 |
| sec_audit | C2 | .claude/commands/security.md |
| sec_secret | C2 | plugins/sec_scan |
| sec_compliance | C4 | 정본 없음 |
| sec_pentest | C4 | 정본 없음 |
| infra_aws | C4 | 정본 없음 |
| infra_cost | C4 | 정본 없음 |
| infra_iam | C4 | 정본 없음 |
| infra_backup | C4 | 정본 없음 |
| infra_migrate | C4 | 정본 없음 |
| data_crawl | C2 | plugins/mcp_web |
| data_etl | C4 | 정본 없음 |
| data_lake | C4 | 정본 없음 |
| data_quality | C4 | 정본 없음 |
| edu_curriculum | C4 | 정본 없음 |
| edu_slide | C2 | plugins/design_ppt |
| edu_exercise | C4 | 정본 없음 |
| edu_vibe | C4 | 정본 없음 |
| test_unit | C2 | plugins/test_gen |
| test_e2e | C2 | .claude/commands/validate.md |
| test_contract | C4 | 정본 없음 |
| test_mutation | C4 | 정본 없음 |
| db_migrate | C4 | 정본 없음 |
| db_backup | C4 | 정본 없음 |
| db_replicate | C4 | 정본 없음 |
| db_query-opt | C4 | 정본 없음 |
| life_lotto | C3 | 설치 대상 프로젝트 몫 [추정] |
| life_finance | C3 | 설치 대상 프로젝트 몫 [추정] |
| life_saju | C3 | 설치 대상 프로젝트 몫 [추정] |
| life_diary | C3 | 설치 대상 프로젝트 몫 [추정] |
| biz_corp | C3 | 설치 대상 프로젝트 몫 [추정] |
| biz_contract | C3 | 설치 대상 프로젝트 몫 [추정] |
| biz_pitch | C2 | .claude/commands/pitch.md |
| biz_ir | C3 | 설치 대상 프로젝트 몫 [추정] |
| i18n_translate | C2 | .claude/commands/translate.md |
| i18n_locale | C4 | 정본 없음 |
| i18n_seo | C2 | .claude/commands/design_web-seo-meta.md |
| i18n_market | C4 | 정본 없음 |
