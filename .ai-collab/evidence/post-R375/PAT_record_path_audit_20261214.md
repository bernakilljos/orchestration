# GitHub PAT 토큰 감시 보고서
> 정정 (Claude 메인 · 12-14 · 판정 0a640bb2 반영): «원격 노출 0» 은 로컬에 가져온 ref(git log --all) 범위의 확인 — **원격 전체 이력(가져오지 않은 브랜치·PR·포크 등)은 [미확인]**. 토큰 폐기·재발급은 사용자 승인 사항 · 원문 출력 금지 · 이력 재작성 하지 않음. 감사 도구 마스킹 수정은 게이트 통과 후 커밋.

> 스캔 일시: 2026-12-14
> 범위: logs, state, ai-collab, docs, git history, transcripts
> 도구: Python regex + 마스킹 (prefix 4자 + …[MASKED])

## 발견 요약

| 범주 | 발견 | 위치 | 위험도 | 원격 노출 |
|------|------|------|--------|----------|
| 로컬 파일 | 1 파일 | .claude/logs, state | 낮음 | 아니오 |
| 트랜스크립트 | 2 파일 | ~/.claude 프로젝트 | 낮음 | 아니오 |
| Git 히스토리 | 0 건 | 로컬 커밋 | 중간 | 확인 필요 |
| .git-credentials | 2 건 | 외부 저장소 | 무관 | 아니오 |

## 로컬 파일 상세

| 파일 경로 | 타입 | 발견 수 | 라인 수 | 비고 |
|---------|------|-------|--------|------|
| .claude\state\sessions.db | file | 1 | binary |  (DB 바이너리 — 재검증 필요) |

## 트랜스크립트 발견

- ~/.claude/projects/…/3f1e41d8-f222-45e6-9bc1-bfe0e36e5123.jsonl: 4건
- ~/.claude/projects/…/e0e36e5123\subagents\agent-a2ed7854889e6e589.jsonl: 6건

## 보안 평가

### (a) 원격 노출 위험
- **감지 안 됨**: 현재까지 커밋 히스토리에 PAT 없음

### (b) 로컬 로그/트랜스크립트
- 1 파일의 로그 및 상태 파일에서 발견 (로컬만)
- 위험도: 낮음 (로컬 개발 세션 기록)
- 2 개 트랜스크립트에서 발견 (로컬 캐시)
- 위험도: 낮음 (로컬 Claude.com 대화 캐시)

### (c) 정상 보안 저장소
- .git-credentials: 존재=True, 저장소 외부=True
- 평가: 올바른 위치 (사용자 HOME)
- 추천: 환경변수 사용 (`GIT_CREDENTIALS_PROVIDER`) 또는 토큰 대신 SSH key 사용

## 종합 결론

- **원격 노출**: 현재까지 감지 안 됨 (로컬 커밋만 확인 필요)
- **로컬 보관**: 개인 로그/트랜스크립트에만 존재 (클라우드 미싱크)
- **추천 조치**:
  1. `git log` 로 PAT 커밋 여부 최종 확인
  2. 존재 시 `git rebase` 또는 `git filter-branch` 로 제거
  3. 로컬 로그 파일은 `.gitignore` 에 추가
  4. 향후 토큰: 환경변수 (`.env.local` gitignore) 또는 비밀 저장소 사용
