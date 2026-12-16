# R375 6f0ad2d3 — 형상관리 탐지 권한 거부 오판 수정 (46d2b9f6 후속 · 2026-12-16)

지시: 46d2b9f6 «6f0ad2d3 우선» — Python 3.14 pathlib 의 exists/is_file 은 OSError 를 False 로 처리하므로
`vcs_capability.detect` 의 exists+PermissionError 분기가 권한 실패를 none 으로 오판할 수 있음.

## 1. 확인 (원문 · 설치 버전 소스)

| 항목 | 근거 |
|---|---|
| 설치 Python | 3.14.2 |
| `pathlib.Path.exists` 설치 판 소스 | `return os.path.exists(self)` (follow_symlinks=True) — `inspect.getsource` 실측 |
| `os.path.exists` | OSError 시 False (표준 동작) |
| 실측 | `os.stat` 이 `.git` 에 PermissionError 를 내게 바꾸고 `Path('x/.git').exists()` → **False** (예외 안 올라옴) |
| 대상 코드 (수정 전) | `vcs_capability.py:69-72` `if (cur / mark).exists(): … except PermissionError: denied = True` → except 가 실행될 수 없음 |

## 2. 개발 전 증명 (반례 재현 · 수정 전 판)

- `test_6f0a_permission_denied_marker_is_unknown_not_none`: 표식 조회 권한 거부 → 수정 전 `kind == 'none'` (기대 unknown) **FAIL**
- `test_6f0a_found_provider_keeps_unobserved_scope`: git 발견 + 상위 .svn 권한 거부 → 수정 전 `KeyError: 'unobserved'` (미관측 범위 소실) **FAIL**
- `local_read_basis` 검사 1줄 → 수정 전 KeyError **FAIL**
- 수정 전 판 전체: 3 failed, 21 passed → 수정 후 24 passed

## 3. 보완 (최소 · 기존 계약 유지)

| 변경 | 내용 |
|---|---|
| `_marker_present` (신규 내부 함수) | `os.stat` 직접 — FileNotFoundError·NotADirectoryError 만 False · PermissionError·그 밖의 OSError 는 올림 |
| `detect` | 권한 거부·OS 오류 표식을 `unobserved` 목록으로 보존 · 발견 종류가 있어도 «일부 미관측» 사유 · 아무것도 못 찾고 미관측이 있으면 `unknown` (종전 none) |
| `_setting_mismatch` | none·unknown 에도 호출 (종전 = 표식이 있을 때만) · 미관측이면 «표식 없음» 대신 «미관측(권한 거부 · 부재 단정 X)» |
| `_cap` | `local_read` 값(문자열 상태)은 그대로 · `local_read_basis` = «도구 실행 확인(--version)만 · 저장소 실제 조회 아님» |

## 4. 소비자 대조 (권한 경계)

- `caps`·`local_read`·`user_allowed`·`setting_mismatch` 소비자 = **시험뿐** (`grep` 전 저장소 · 시험 제외 0건) → `ORCH_VCS_DENY` 미설정 allowed 가 실제 작업 승인으로 소비되지 않음 [확인]
- `detect()["kind"]` 소비자 7곳: unknown 으로 바뀌는 경우(권한 거부만) 모두 보수 처리 —
  `session_write_guard.py:173` none 일 때만 즉시 허용 → unknown 은 `changes()` 조회 후 known=False 면 None ·
  `save_solution.py:152` unknown → «형상관리 탐지 실패» 기록 · `request-ledger.py:1311` git 아니면 편집 기록 경로 ·
  `pre_commit_full_check.py:138` svn 루트 기준(변화 없음) · `sync-plugins.py:127` git 아니면 changes() (known 검사 유지)
- 표식을 찾은 경우의 kind 는 종전과 같음 (추가 필드만)

## 5. 남은 것

- 시험: `test_r375_88_vcs_capability.py` 24 passed (기존 22 + 신규 2 · 기존 1건에 1줄) · 역검증 수정 전 3 fail → 후 pass
- 필수 회귀(게이트)·push 는 이 문서 커밋 뒤 코드 커밋에서
- 독립 판정 요청 (Claude 자체 합격 아님) · subprocess timeout/returncode 계약은 종전 `_run` 그대로 (시간 초과 = 재시도 · OS 오류 = None)
