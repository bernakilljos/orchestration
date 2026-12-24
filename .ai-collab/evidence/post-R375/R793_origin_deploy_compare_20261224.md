# R793@8219a9b4 (검토 P1) — 에이전트 원본 ↔ 배포본 실제 비교 + 등록기 호출 fixture (2026-12-24)

- 검토 원문: «D1 model inline comment 파싱 및 등록 frontmatter·capability·원본/배포 정합부터 보완 … 원본/배포 목록 실제 비교·호출 fixture를 제출 … 미승인 MCP 도구 확대 금지 … 타 프로젝트 전파 구현 제외»
- 스크립트 `R793_origin_deploy_compare_20261224.py` (읽기 전용 · 파일 수정 0 · 모델 호출 0) · 결과 `R793_origin_deploy_compare_20261224.json`
- 재사용: `lib/agent_registry._parse_frontmatter`·`load_agents`·`MODEL_ALIAS`·`TOOL_CAPS`
- D1(값 뒤 `# 주석`) 코드는 이미 main 에 있음: `agent_registry.py` `_strip_comment` (3ac3e174) · 시험 `test_q03_frontmatter_comment_20261223.py` — 이번 비교에서 주석 잔재 0 [확인]

## 1. 원본/배포 비교 [확인]

| 칸 | 수 |
|---|---|
| 배포본 = 원본 중 하나와 바이트 동일 (same) | 27/27 |
| 같은 이름 원본끼리 내용 다름 (origin_split) | 0 |
| 배포본만 있음 · 원본만 있음 · 다름(drift) | 0 · 0 · 0 |

- 원본 49파일(README 1 제외 · 같은 이름 여러 플러그인 포함) → 고유 이름 27 = 배포본 27 · key 별 배포 원본 경로는 JSON `compare[].deploy_source`

## 2. 호출 fixture — 등록기가 dispatch 에 넘기는 값 [확인]

| 항목 | 결과 |
|---|---|
| 등록 역할 | 40 (`.md` 27 + 선언 파일 역할) |
| 모델 값에 주석 잔재 | 0 |
| capability 0 | 0 |
| 모델 ID 형식 아님 | 2 — `judge`·`code-reviewer` `model: fable` → 별칭 미등록이라 `fable` 그대로 넘김 |

- `fable` 별칭은 이미 승인 대기 항목(`agent-manifest` `pending_approval: fable-alias` · 설계서 § 8-5 · 모델 정책)이라 이번에 바꾸지 않음 — 사용자 승인 뒤 `MODEL_ALIAS` 1줄
- MCP 도구·권한 확대 없음 · 타 프로젝트 전파 없음 (검토 지시대로)

## 3. 남은 것

- `fable` 별칭: 사용자 승인 대기 (위)
- «52 선언과 실제 활성화·의존·권한·검증 분리» 는 d522e0a0(R793 Q03 현황 정정) 표에서 제출 · 활성 역할 3개(qa·performance·document) 실사용 기록은 그 문서 § 4 의 남은 일
