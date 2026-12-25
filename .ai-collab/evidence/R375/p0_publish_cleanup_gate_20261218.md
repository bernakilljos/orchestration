# 기존 (승인어) P0 — 전파 솔루션 정상 게시 차단 긴급 조사 (2026-12-18)

- 지시: `.ai-collab/reviews/R375.md` «기존 (승인어) P0 — 전파 솔루션 정상 게시 차단 긴급 보완 조사» (f2a3c573)
- 기준: kit `e5f0bf61`→`f2a3c573` (게이트 파일 `approval_gate_detect.py` aec6246a · `approval-gate.py` c96d0e30)
- 생산 코드 변경 없음 · 자체 조사(구현자) = 독립 판정 아님

## 1. 실제 사건 자료 — [미확인]

| 항목 | 결과 |
|---|---|
| 이 PC 의 ICMAI 세션 기록 (`~/.claude/projects/C--ICMAI-PJT`) | 대화 기록 0건 (memory 폴더만) → 사건은 다른 PC 에서 발생 [확인] |
| ICMAI 승인 대기 (`approval-gate.py list`, ICMAI 판) | 0건 [확인] |
| `C:\ICMAI_PJT` 안 Git·SVN 작업본 | 없음 (PJT·Project·테스트용 모두 `.git`/`.svn` 없음) [확인] |
| RPA SVN 게시 스크립트 원문·삭제 경로·막힌 명령 원문 | [미확인] — 다른 PC 의 대화 기록 또는 `approval_requests` 행이 필요 |

## 2. 게이트 판정 재현 (격리 사본 · 대상 원본 쓰기 없음)

재현: `python -X utf8 .ai-collab/evidence/R375/p0_publish_cleanup_gate_probe_20261218.py <kit 루트> <빈 작업 폴더>`
(게시 스크립트 모양을 흉내 낸 파일을 작업 폴더에 만들고 `_scan_scripts`·`detect_risk` 판정만 부른다)

| 게시 스크립트 형태 | kit 최신 (aec6246a/c96d0e30) | ICMAI 전파본 (b8fa5161/9f35000a · 격리 복사) |
|---|---|---|
| `svn update` + `svn add` + `svn commit` 만 | 통과 | 통과 |
| `.ps1`: `Remove-Item -Recurse .\dist` + `svn commit` | **승인 요구** (스크립트 안 Remove-Item -Recurse) | **승인 요구** |
| `.ps1`: `$env:TEMP\rpa_pub` 재귀 삭제 + `svn commit` | **승인 요구** | **승인 요구** |
| `.sh`: `rm -rf ./build` + `svn commit` | **승인 요구** | **승인 요구** |
| `.sh`: `shutil.rmtree('build')` + `svn commit` | **승인 요구** | **승인 요구** |
| `.bat`: `rd /s /q dist` / `rmdir /s /q build` + `svn commit` | 통과 (**탐지 안 됨**) | 통과 (탐지 안 됨) |
| 명령줄 `svn delete old_dir && svn commit` | 통과 | 통과 |

[확인] 결론:
1. 정상 게시(`svn commit`)만으로는 막히지 않는다 — `approval-gate-rules.md` 107행 계약대로.
2. **게시 스크립트 안에 재귀 삭제가 한 줄이라도 있으면, 삭제 대상이 작업본 안 빌드 산출물(dist·build)이나 TEMP 여도 스크립트 전체가 data_loss 로 승인 요구** — 사용자 보고 증상과 같은 구조. 원인 위치: `approval_gate_detect.py` `_scan_scripts` 가 본문 전체를 `detect_risk` 에 넘기고, `RISK_PATTERNS["data_loss"]` 의 `Remove-Item -Recurse`·`rm -r`·`rmtree` 는 대상 경로를 보지 않는다.
3. 구버전 전파와 최신 kit 의 판정이 같다 → 이번 형태들에서는 **전파 버전 차이가 원인 아님** (다만 ICMAI 전파본은 kit 보다 뒤처져 있음: 게이트 파일 3개 해시 불일치).
4. 같은 종류 반대 방향 빈틈: cmd 의 `rd /s`·`rmdir /s` 는 어떤 판에서도 탐지되지 않는다 (위험 삭제 미탐).

## 3. 보완 후보 (기술 수정 발행 아님 · 독립 판정 요청)

| # | 후보 | 효과 | 위험·전제 |
|---|---|---|---|
| A | 게시 스크립트에서 정리 단계를 분리 (게시 스크립트 = svn 만 · 정리는 별도 단계) | 게이트 변경 0 · 정상 게시 즉시 자동 | 대상 스크립트 수정 = 업무 소스 → 사용자/대상 승인 |
| B | 스크립트 안 재귀 삭제의 **대상 경로를 해석**해, 리터럴 상대 경로이면서 정규화 결과가 스크립트 작업본 안 + 링크·junction 아님 + 버전 관리 밖(svn status `?`/ignored 또는 git untracked/ignored)인 경우만 «작업본 산출물 정리» 로 통과 · 변수·와일드카드·상위 경로·외부·불명확은 그대로 승인 | 정상 게시+정리 자동 | 게이트 완화 — 반례 시험(링크·junction·`..`·변수·버전 관리 중 파일·혼합 저장소) 필수 · 독립 판정 전 착수 안 함 |
| C | `$env:TEMP`/`tempfile` 아래 정리는 기존 `own-cleanup.py`·`routine_kind` temp_delete 계약(경로 집합 일치·링크 X) 재사용 | TEMP 정리 형태 자동 | 현재 temp_delete 는 `%TEMP%/claude` 아래 + 사용자 지시 일치일 때만 → 범위 확장은 판정 필요 |
| D | `rd /s`·`rmdir /s` 를 data_loss 패턴에 추가 (D21 같은 종류) | 위험 삭제 미탐 해소 | 승인 요구가 늘어남 — B 와 함께여야 사용자 목적(정체 제거)과 충돌 안 함 |
| E | ICMAI 전파본을 kit 최신으로 재전파 | 버전 불일치 해소 | 이번 증상 해결에는 무관 · 기존 전파 승인 절차 |

## 4. 다음에 필요한 것

- 실제 사건 원문(다른 PC): ICMAI 세션의 막힌 명령·`approval_requests` 행·게시 스크립트 경로 — 이것이 있어야 A~D 중 어느 것이 실제 원인에 맞는지 확정된다.
- 판정 요청: 위 2절 원인 확인과 3절 후보 중 착수 범위(권장 = A 또는 B+D 묶음).
