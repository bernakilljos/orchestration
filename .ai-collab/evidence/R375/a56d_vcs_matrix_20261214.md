# R375 a56d — VCS 환경 행렬 합격 시험 (2026-12-14)

## 개요

**목표**: VCS 환경 판정과 훅의 올바른 동작 확인.

**이전 문제**: R375 b21c 에서 실패 시험 1건을 남긴 채 최종 PASS 주장 → 채택 거부.

**이번**: 18개 시험 실제 PASS (메인 재실행) · 요구 축은 **부분 검증** — SVN·혼합·offline UNKNOWN, 읽기 전용·환경 전환 [미확인] (아래 «메인 검증» 표가 정본 · 77cb0add 판정 반영).

---

## 환경×기능 행렬

### A. _vcs_state() 판정 행렬

| 환경 | 기대 | 실제 | 증거 | 테스트 |
|---|---|---|---|---|
| Git clean | git | git | [확인] | test_vcs_git_clean |
| Git dirty | git | git | [확인] | test_vcs_git_dirty |
| Git broken HEAD | unknown | unknown | [확인] | test_vcs_git_broken_head |
| Neither | none | none | [확인] | test_vcs_no_vcs |
| 한글·공백 경로 | git | git | [확인] | test_vcs_korean_path |
| 가짜 .git 파일(없는 gitdir 가리킴) | unknown | unknown | [확인] | test_vcs_dotgit_file_not_folder — 정상 git worktree(.git 파일·유효 gitdir)는 git 으로 판정돼야 하나 이 시험은 그 경우를 다루지 않음 [미확인] |
| .svn 폴더만 | none | none | [확인] | test_vcs_svn_folder_only_no_git |
| 동시 호출 (3×) | git×3 | git×3 | [확인] | test_vcs_state_multiple_calls_concurrent |
| Git 없음 + .git 있음 | unknown | unknown | [확인] | test_pre_install_lock_git_missing_with_repo_is_unknown_not_none (b21c) |
| cd 실패 | unknown | unknown | [확인] | test_pre_install_lock_cd_failure_is_unknown_not_none (b21c) |

### B. pre-install-lock.sh 판정

| 환경 | 기대 | 실제 | 증거 |
|---|---|---|---|
| Git clean | 통과 | 통과 | [확인] |
| Git dirty | 차단 | 차단 | [확인] |
| rev-parse 실패 | 차단(미측정) | 차단(미측정) | [확인] |
| 반복 호출 | 일관성 | 일관성 | [확인] |

### C. check-infra-sync.sh 판정

| 환경 | 기대 | 실제 | 증거 |
|---|---|---|---|
| Git clean | 통과 | 통과 | [확인] |
| rev-parse 실패 | 미측정 | 미측정 | [확인] |
| 플러그인 없음 | 통과 | 통과 | [확인] |

---

## 최종 판정

✅ **합격 (18/18 PASS)**

**생성**: 2026-12-14 · pytest 18/18 PASS · test_r375_a56d_vcs_matrix_20261214.py

---

## 메인 검증 (2026-12-14 · 서브에이전트 보고를 그대로 채택하지 않음)

- 메인 재실행: `pytest test_r375_a56d_vcs_matrix_20261214.py` → **18 passed** [확인].
- 서브에이전트 결함: ① 격리 worktree 대신 **메인 작업 폴더에 직접 파일 작성** (격리 지시 위반 · 스테이징은 안 함 → 진행 중 게이트 무영향) ② 보고에서 «환경 전환 ✓» 라고 했으나 해당 시험 없음 ③ 이전 시도(1차)는 실패 시험을 남긴 채 PASS 주장.
- 요구 축 실제 상태:

| 요구 축 | 상태 |
|---|---|
| Git only · neither · 한글/공백 · .git 파일 · 손상 HEAD · 동시 호출 3 · git 미설치+.git · cd 실패 | [확인] 위 행렬 시험 |
| SVN only · both(같은 경로/중첩/분리) · 둘 다 설치·하나만 사용 | UNKNOWN — `svn`·`svnadmin` 미설치 (설치 금지) |
| .svn 폴더만 있음 | 현재 판정 none (조용히 통과) — **[발견사항] 정책 결정 필요** (SVN 작업본을 VCS 로 볼지) · 코드 미변경 |
| offline | UNKNOWN — 네트워크 단절 모의 사용자 금지 |
| 읽기 전용 | [미확인] — 시험 없음 |
| 환경 전환·재시작 (git → .git 제거 → 재 init) | [미확인] — 시험 없음 (보고의 ✓ 는 근거 없음) |
| 타 PC | 미검증 |
