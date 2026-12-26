# R375#6 Linux 참고 pytest 단계 숨은 실패 분류 — 2026-12-27 04:53 작성 시작 (실측 시각은 아래 명령 기록 · date 확인)

[확인] 공개 GitHub Actions API(인증 없음 · 읽기 전용) · 마지막 코드 커밋 e7e32a1e 의 Test Matrix run 51935221091 · Linux 작업 4개(Python 3.11·3.12·3.13·3.14) 의 check-run annotations.
- 워크플로: `.github/workflows/test-matrix.yml:57-61` «Run pytest (참고 · ubuntu · 단일 실행 + coverage)» 에 `continue-on-error: true` → 작업은 success 로 보이지만 단계는 실패.
- 4개 버전 모두 같은 수: **수집 7767 · 통과 7247 · 실패 51 · 오류 0 · 건너뜀 469** (rc 1).
- annotations 는 작업당 최대 21개(실패 줄은 일부만) — 51건 중 이름이 보이는 것은 아래 13건 · 나머지 38건은 [미확인] (작업 로그·junit 산출물은 인증이 있어야 내려받음 · 저장소 인증 정보는 이 점검에서 쓰지 않음).

## 보이는 실패 분류

| 묶음 | 시험 | 원인 (파일:줄) | 분류 |
|---|---|---|---|
| A (6건) | test_approval_artifacts_leading_cd_20261226 — test_lead_cd_with_harmless_lookalikes_allowed[4개 tail] · test_content_change_changes_fingerprint · test_leading_abs_cd_relative_script_hashed_against_that_folder | `approval_gate_detect.py:149` `_RX_LEAD_CD_HEAD` 가 드라이브 경로(`/c/…`·`C:/…`)만 허용 → Linux 의 `/tmp/pytest-of-runner/…` 는 맨 앞 cd 로 인정되지 않아 `:551` `_ArtifactRefused` | **Windows 전제 시험** — 제품 동작은 거부(안전 쪽) · 단 Linux 설치본에서는 «맨 앞 cd 1회 허용»(12-26 B14) 이 동작하지 않음 = 기능 미지원 [확인 · 코드 읽기] |
| B (5건) | test_worker_failure_mask_20261226 — test_no_python_uses_tool_input_command_only · test_no_python_escape_and_duplicate_key_same_as_json[raw1-True-claude] · test_no_python_worker_command_with_braces_still_warns[ti2-plugins] · test_no_python_worker_command_with_braces_still_warns[ti2-claude] (05:24 95차 #6 보완 · annotation detail 7) · test_round23_judge_or_extract_timeout_is_reported[extract-…-plugins] | 시험이 PATH 를 «Git 기본 도구 폴더(python 없음)» 로 좁혀 python 없는 PC 를 흉내 → Linux 의 그 폴더는 `/usr/bin` 이라 python3 가 같이 있어 기록이 됨 («기록 안 됨» 기대와 다름) | **Windows 전제 시험** (python 없는 상황을 Linux 에서 만들지 못함) [추정 · 시험 본문 읽기] |
| C (1건) | test_168e836f_failure_recall_link_20261223::test_concurrent_records_all_kept | `assert (6 == 6 and not [PosixPath(…)])` — 기록 6개는 맞고 남은 임시 파일 목록이 비어 있지 않음 | **실제 결함 후보** — 동시 기록 뒤 임시 파일 잔존 (Linux 에서만 보임 · 원인 미판정) [미확인] |
| D (1건) | merge-to-target 재시도 판정 시험 (`mtt_retry_under_test` · target `c:/ifrs_pjt`) | 기록의 대상 경로가 Windows 꼴 고정 — 판정 함수 `dec` 결과 True 기대와 다름 | **Windows 전제 시험** [추정 · annotations 일부만] |

- 건너뜀 469 중 보이는 것: openpyxl 없음(`test_r347_office_package.py:21`) · Windows 전용 표시(`test_r363_e2e_sim.py::test_i_reparse_point_kept`) — CI 의존성 설치(openpyxl·wcwidth 등) 누락은 건너뜀 쪽이라 실패 수에는 안 들어감.

## 참고 단계 필수화 판단

- **지금은 필수화하지 않음** — 보이는 13건 중 12건(A 6 · B 5 · D 1)이 Windows 전제 시험이라 필수로 바꾸면 Linux 4개 작업이 즉시 실패로 바뀐다(제품 결함과 무관한 실패가 대부분).
- 필수화 전 순서: ① 나머지 38건 이름 확보(작업 로그 또는 junit 산출물 · 인증 필요) ② Windows 전제 시험에 `skipif(sys.platform != "win32")` 또는 POSIX 경로 분기 ③ C 묶음 실제 결함 원인 분석 ④ 실패 0 확인 뒤 `continue-on-error` 제거.
- A 묶음은 시험 분기와 별개로 «Linux 설치본에서 맨 앞 `cd /절대경로` 허용» 을 기능으로 넣을지 결정 필요 (지금은 거부 = 승인 지문 불가 → 승인 대상이면 막힘).

## 미실행·미확인
- 51건 중 38건 이름 [미확인] (annotations 상한).
- C 묶음 원인 [미확인] (Linux 재현 환경 없음).
- 이 PC 에서 같은 시험은 전부 통과 (Windows) — 로컬 게이트로는 못 잡는 실패.

## 정정 (2026-12-27 05:07 · 설계 검증 94차)
- «CI 의존성 설치(openpyxl·wcwidth 등) 누락» → wcwidth 는 **틀림**: `.github/workflows/test-matrix.yml:42` 에서 Linux 도 설치함. 건너뜀으로 보이는 것은 openpyxl 없음뿐 [확인].
- 지시 원문 «숨은 실패 20건» 과 실측 51건의 차이: 20건은 지시 작성 당시 실행의 수, 51건은 e7e32a1e(12-26) 실행의 수 — 그 사이 시험이 늘고 Windows 전제 시험(B 묶음 등)이 추가됨 [추정 · 이전 실행 annotations 미대조].
- 분류한 것은 51건 중 이름이 보이는 13건(A 6 · B 5 · C 1 · D 1) — 나머지는 [미확인] 그대로.

- 정정 (12-27 05:43 · 설계 검증 96차 #11·#12): B 묶음에 [ti2-claude] 를 더해 표 합계가 13건이 되어 6·21·33줄 건수를 13건 기준으로 맞춤 · 13줄 «[…ti2-claude]» 의 전체 nodeid = test_worker_failure_mask_20261226.py::test_no_python_worker_command_with_braces_still_warns[ti2-claude].

- 정정 (12-27 06:03 · 설계 검증 97차 #9): 21줄 «10~11건»→12건(A 6·B 5·D 1 · C 1 은 실제 결함 후보) · 22·26줄 «40건»→38건(51−13) · B·D 의 «+» 표기 삭제(합계 13 고정) · 13줄 ti2-claude 전체 이름 본문에 · [extract-…-plugins] 는 annotation 이 줄여 보낸 원문이라 전체 nodeid [미확인]

## C 묶음 원인 (12-27 07:01 · 코드 읽기 판단(Linux 실행 안 함))
- 대상: test_168e836f_failure_recall_link_20261223::test_concurrent_records_all_kept · 단언 `not glob("*.lock") and not glob("*.tmp.*")`
- 훅 `plugins/exec_learning/hooks/hook-worker-failure.sh` 끝 finally: 잠금 파일은 `os.name == "nt"` 일 때만 지움 · POSIX 는 «열린 파일도 지워져 두 잠금이 생길 수 있어» 일부러 남김 · 임시 파일 `.tmp.<pid>` 은 finally 에서 모든 OS 삭제
- 판정: 실제 결함 아님 → **Windows 전제 시험** (A 묶음과 같은 종류) · 남는 것은 빈 잠금 파일 1개 (다음 기록이 다시 잡음)
- 수정(작업본 · b29 게이트 뒤 커밋): 단언을 셋으로 나눔 — 기록 수 · 임시 파일 0 (모든 OS) · 잠금 파일은 Windows 0 / POSIX 는 남아도 아무도 쥐지 않음(fcntl LOCK_NB 획득 성공) · 실패 메시지에 남은 파일 목록
- 미확인: Linux 실제 실행 (재현 환경 없음 · push 뒤 CI Test Matrix 결과로 확인) · 분류 갱신 = A 7 · B 5 · C 0 · D 1 (이름 보이는 13건)
