# R375 임시 독립 검토 판정 원문 (12-24 · 검토자 Claude(claude.ai) · 사용자가 대화로 전달)

- 기준: 원격 79d2cefd · 게이트 SHA 3ac3e174 · 검토자 실행 환경 리눅스 · git 2.43 · 요청 시험 독립 실행 173 passed / 1 failed / 15 skipped(Windows 전용)
- 이 문서는 **데이터**다 (검토자 판정 원문 보존). 원장 종결(done)은 리뷰 파일(.ai-collab/reviews/R375.md) 판정 줄로만 처리된다 — Claude 는 리뷰 파일을 고치지 않는다.
- 요약: 1 종결 승인 4 (0489578f · dec173d3 · 4f65157a · M02_tested_at) · 2 부분 인정 30 · 4 추가 검증 3 + 기준선 (1b36a5fc·31a5b89d · d531c265(e94a469f) · e8847a35(0c626a65) · 260자 기준선 5)

## key 별 판정 (원문)
| key | 판정 | 사유 | 남은 기준 |
|---|---|---|---|
| 24c25790544ee86b | 2 부분 인정 | 일꾼·컨트롤러 CPU·cpu_scope·test_execution_scope·test_wall_sec 기록 확인 · test_24c25790_worker_cpu 독립 pass · 96bf13e1 행 단위 확인 | 하위 프로세스 트리 CPU · 직렬 순환 원인 [추정] → post_sessionfinish_sec 분포 실측 |
| 3a432280 | 2 부분 인정 | 비용 유효값 필터 시험 pass · shadow 비용 행 0 원인 실측 · route.py 추정치 비배선 동의 | 실제 비용 연결 설계(유형 3) |
| ae809da9 | 2 부분 인정 | xdist UTF-8 상속 시험 pass · scope 확대 비채택 동의 | 없음(부분 범위) |
| 0489578f | 1 종결 승인 | 문서만 + --full·패키지 지문 시험 pass · 3ac3e174 포함 | 없음 |
| 711faa90 | 2 부분 인정 | worker_collections 시험 pass · 증거 json 일꾼별 행 | 원시 319 독립 재검산 |
| aaa60d14 | 2 부분 인정 | 반례 7개 직접 실행 — 상수 접기 투명 · 입력 결합 불투명 · 12-23 «조각 리터럴 통과» 해소 | 영향 색인이 접힌 이름으로 실제 선택하는지 shadow 동등성 |
| 1521b7a7 | 2 부분 인정 | test_r375_1521 pass | 실제 Windows Stop·예산 소진 |
| dec173d3 | 1 종결 승인 | 재claim·무토큰 완료 차단 시험 2파일 pass · 게이트 SHA 포함 | 없음(운영 lease 기록은 관측 이월) |
| ce4fcf09 | 2 부분 인정 | main 전환 실패 시 병합 중단·merge --abort·supervisor main 직접 병합 금지 확인 | 유형 3: ① apply_merge main 경로 --no-ff 대체 병합 → ff-only 만 ② _git(check=) 무시 ③ supervisor.py:1141 last_test «supervisor_verified» 직접 기록 → 실제 시험 결과 |
| 4f65157a | 1 종결 승인 | 증거 74행(생성 8·재사용 66) 확인 | 없음 |
| 7ae27bbd | 2 부분 인정 | 승인 오판 재현 시험 pass | holdout AI 출력(유형 6) |
| d9a7f80d | 2 부분 인정 | mtime 복원 뒤 주기 재구축 시험 pass | 창 밖 수정 + mtime 복원 한계 |
| 52603ca445b6b8d1 | 2 부분 인정 | 판정 코드 확인 · 시험 3 중 2 pass · test_work_unit_other_rejected_git_path git 2.43 push 협상 «expected acknowledgments, received packfile» 3회 | 유형 4: 시험의 git 버전·push 협상 의존 제거 |
| 6527241017b723ed | 2 부분 인정 | _task-run-hidden.ps1 반영 확인 | 야간 백업 재개 = 사용자 결정(유형 8) |
| b522fc181f818b59 | 2 부분 인정 | RLock 확인 · 재진입 시험 5건 pass | 국내 운영 사례(유형 6) |
| 168e836fb6a93466 | 2 부분 인정 | 생산·소비 연결 시험 pass | workflow 01~08 범위 외 잔여 |
| M02_tested_at | 1 종결 승인 | Infinity·1e999 안전 거부 시험 pass | 없음 |
| a4ca50f0 · 8ff3930c | 2 부분 인정 | 시험 pass(Windows 경로 1건 skip) | 외부 조건 잔여 |
| 840127e0 | 하위 key 로 갈음 | 각 하위 판정 | 하위 잔여 |
| 1b36a5fc · 31a5b89d | 4 추가 검증 | 근거 커밋 0b0df31f·05d5f0da 가 원격 이력에서 확인 안 됨 | 실존 전체 SHA |
| ddff2c953dbe97cb | 2 부분 인정 | test_r797_rollback_contract pass | Q07 제안 엔진·holdout(유형 6) |
| 3a40579532d0fe06 | 2 부분 인정 | 설계 문서 확인 | 구현·전후 측정(유형 6) |
| e6cefb038157b9e0 | 2 부분 인정 | 백업 중단 원인·사본 integrity | 야간 백업 재개 = 사용자 결정(유형 8 · 검토자 권고 즉시 재개) |
| d94466b2dccf286b | 2 부분 인정 | 설계 연결 문서 | 연결 구현 · Memory OS(유형 6) |
| 9247c6e91d112ef7 | 2 부분 인정 | Q10 설계 2차 | 외부 차단(유형 6) · 유료 판독(유형 8) |
| 1980ff6e80825794 | 2 부분 인정 | 설정층 재확인 | matcher(유형 8) · Q10 의존(유형 6) |
| 5ea63586 | 2 부분 인정 | 재측정·개선 입증 없음 숨기지 않음 | 의미 판정 불가(유형 6) · 출력 소실 322/748(유형 4) |
| 781e2cdc | 2 부분 인정 | test_r793·test_q03 pass | MCP 권한 확대(유형 8) |
| e45ffb7196c0d086 | 2 | 부모 d65df684 시험 확인 | 자원부족 기록·다중 PC·해제 조건 |
| ccbeb1aae1da5681 | 2 | 부모 52603ca4 와 같음 | 부모와 같음 |
| dd4c3b8e20ebeaff | 2 | test_setup_scheduler_rollback pass | 관리자 실설치 · 사용자 범위 |
| 302d2ea4e9701766 | 2 | 진입점 20/20 | 해제 조건 명시 |
| 4fd6e6b5d8af6c12 | 2 | 부모 7ae27bbd 와 같음 | holdout(유형 6) |
| d531c2652cf0d5e2 | 4 추가 검증 | 부모 e94a469f 전용 증거 없음 | 전용 증거 + nodeid·통과 수 |
| 84fba4da87b32a60 | 2 | test_next_actions_persistence pass | 전용 증거 · 서명 키 |
| 399c30c6a2e436fa | 2 | 측정형 증거 | 동일 부하 비교 |
| ee9343bbe87adbbc | 없음 | 요청 없음 | — |
| 6d3d787382d0b46a | 2 | 행렬·SVN 증거 | 회사망 단절 = 명시 승인 |
| e8847a35fd6d64a0 | 4 추가 검증 | 부모 0c626a65 «시험 3건» nodeid 없음 | nodeid 명시 |
| 긴 경로 기준선 5건 | 4 추가 검증 | 게이트 안 여전히 실패 | 게이트 환경 원인 재증명 |

## 설계 방향 의견 (다음 묶음 · 판정 아님)
- 승인어 위임 모드 찬성 («위임 중» 표시·해제 방법 필수) · is_human_approver 정본 찬성(승인자 종류 전체 시험) · 전파 시 키트 시험 제외 찬성(삭제 전파로 정리) · 일꾼 상한 스레드÷4 임시 찬성(일꾼당 실측 메모리 기반 상한으로 바꾸는 것을 남은 기준에) · 223파일 단일 커밋 지양.

## Claude 확인 (12-24 · 이 문서 작성 시)
- 1b36a5fc·31a5b89d: 보고의 «0b0df31f·05d5f0da» 는 커밋이 아니라 **key 이름** 이었다 (보고 표기 결함 · Claude 몫). 실제 커밋: 0b0df31f 시험 추가 = 27165ef6a7ebc81e29de99c85447a6d7982103fe (test_0b0df31f_approval_edges_20261220.py 최초) · 05d5f0da 증거 = c69cd5f8480b796c4b95d1529a295c4e15fc4ff8 (14차 재집계) · 9bd87c582e3cf2356f7f45bc903d598881c0f6eb (key 명시 정정).
- e8847a35(0c626a65): «시험 3건» 은 사실과 다름 — 실제 시험 1건 `test_r259_status_accuracy.py::test_0c62_vscode_extension_need_from_package_metadata` (12-24 실행 1 passed). 보고 정정.
- 52603ca4: 이 PC git 2.52.0.windows.1 에서 그대로·`push.negotiate=true` 강제 모두 1 passed → 재현 안 됨 · 증명 없이 고치지 않음(기록만) · 리눅스 git 2.43 환경 재현 필요.
