# R375@ccbeb1aae1da5681: 결정문 판정의 최종 증거 묶음 (2026-12-31)

지시 3d7f3731 의 1번에 대한 답이다. 코드는 60d867c3 이후 바꾸지 않았다.

## 코드 위치

파일 `.claude/scripts/ai-collab-report.py`, blob `3ba62222ca6358169c82573fac5fbc2bd3c84013` (60d867c3 과 현재 HEAD 가 같다)

| 역할 | 함수 | 줄 |
|---|---|---|
| 실제 Git 소비: 원격 조상 확인, 이 작업본이 만든 커밋 거부, 커밋이 추가한 줄만 읽기 | `_user_decision_commit` | 2027 |
| 결정이 가리키는 범위 판정 | `_decision_unit` | 2295 |
| USER-DECISION 절에서 key 와 기준 찾기 | `_decision_section_names` | 2435 |
| 표본, 반려, 모르는 낱말 거부 | `_sampled_or_rejected` | 2522 |

`cmd_review_item_criterion` 이 `user_accepted` 를 기록하기 전에 `_user_decision_commit` 을 부른다.

## 시험 실행 원본

이 PC(Windows 11, Python 3.14.2)에서 2026-12-31 00:55~01:01 에 실행했다. 336건 통과, 실패 0, 건너뜀 0. 전체 nodeid 와 결과는 `ccbeb1aa_nodeids_20261231.txt` 에 있다(한글 값은 pytest 가 `\u` 꼴로 적는다).

| 요구 | 시험 | 건수 | 시험 파일 blob |
|---|---|---|---|
| 8자리 key 앞의 미등록 낱말 거부 | `test_design_checks_20261230.py::test_unknown_word_before_short_key_is_refused` | 15 | 0d1e5ceb |
| 정상 목록 유지 | `test_design_checks_20261230.py::test_plain_decision_on_short_key_is_kept` | 9 | 0d1e5ceb |
| 번호가 붙은 절 제목 | `test_design_checks_20261230.py::test_numbered_section_title_is_a_known_lead` | 12 | 0d1e5ceb |
| 제외, 표본, 반려 표현 거부와 정상 결정 유지 | `test_ccbeb1aa_decision_exclusion_20261228.py` 전체 | 270 | b8d5ec38 |
| 실제 git 저장소를 거치는 세 꼴 거부와 정상 수용 | `test_ccbeb1aa_decision_exclusion_20261228.py::test_git_path_rejects_three_forms_and_keeps_normal` | 1 (위 270 에 포함) | b8d5ec38 |
| 부모 52603ca4 의 반례와 git 경로 | `test_52603ca4_*` 3파일 전체 | 30 | 7ba66021, d0c51df9, d2c9198b |

`test_design_checks_20261230.py` 는 작업 폴더에 관계없는 시험 1개가 더해져 있다. 위 3개 시험의 본문은 60d867c3 과 같다.

전체 게이트(트리 223d878f, 코드 지문이 60d867c3 과 같음)에서도 계획 11,739건 중 실패 0건이었다.

## 실제 결정문으로 확인

2cc5598e(USER-DECISION-20261231)를 근거로 `_user_decision_commit` 을 불렀다(읽기만).

| key | 기준 | 결과 |
|---|---|---|
| 5b3bc151 | 설치롤백_격리 | 수용 |
| 0c626a65 | 다른PC적용 | 수용 |
| fc9d6559 | 상황별검증 | 수용 |
| e94a469f | 독립주체인증_기준없음호환, 산물Git출처검증 | 거부 (결정문이 «포함하지 않는다» 고 적음) |
| ccbeb1aa | 독립판정 | 거부 (결정문이 «별도다» 라고 적음) |
| 8f39808f | 독립채점 | 거부 (결정문에 없음) |

기존 기록 보존: 줄 12,135개와 key 318개의 110,646조합에서 옛 판과 고친 판의 판정이 달라진 것은 0건이다(`closure_20261230.md` 2절).

## 한계

- 자연어 판정이라 모든 문장을 증명한 것은 아니다. 모르는 꼴은 거부하는 쪽으로 만들었다.
- 리눅스에서는 이번에 실행하지 않았다.

요청: 독립 판정.
