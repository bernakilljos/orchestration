# R375#4 · b14ada78 — 끝난 실행의 기준 폴더가 남는 결함

필수 Windows CI 실패(daee2f7a)의 원인은 제품 쪽이다. `run_dag` 가 끝나도 기준 폴더(`_DAG_CWD`)가 남아, 다음 판정이 그 폴더의 compose 파일을 읽었다.
지시 20261229-1100 의 «CI 원인이 제품 결함이면 그때 다시 연다» 에 해당한다.

## 재현

임시 폴더 두 개를 썼다. 앞 폴더의 `web` 은 nginx, 지금 폴더의 `web` 은 postgres 다. 지금 폴더에서 PostgreSQL 시험(t0)과 `docker compose restart web`(t1)을 함께 시작할 수 있는지 물었다. DB·docker·모델 호출은 없다.

| 판 | 앞 실행 전 | 앞 실행이 끝난 뒤 |
|---|---|---|
| 올라간 판 (187dfa19) | t0 만 시작 | **t0 과 t1 을 함께 시작** · 자원에서 `db-server:postgres` 가 빠짐 |
| 이번 묶음 | t0 만 시작 | t0 만 시작 |

CI 에서 실패한 시험은 반대 방향이었다. t1 까지 함께 시작해야 하는데 막혔다. 그 방향은 이 스크립트로 재현하지 않았고, CI 로그와 값을 남겨 둔 재현(보고 본문)이 근거다. 폴더 배치가 반대면 막아야 할 DB 서버 재시작을 함께 시작한다. 따라서 «실패해도 충돌로 보는 안전한 쪽» 이라는 전제는 이 경우 맞지 않는다.

## 고친 것

- 기준 폴더를 실행마다 따로 두고, 정상 종료와 예외 모두에서 되돌린다(`_DAG_CTX`).
- 복원을 지키는 시험 `test_7ef56c5b_kill_resume_records_20261228.py::test_base_folder_is_restored_after_run` 이 이번 묶음에 있다. 예외로 끝난 경우의 시험은 다음 묶음에 넣는다.

## 확인하지 못한 것

- 필수 Windows CI 결과는 push 뒤에 확인한다.
- 짧은 경로(`RUNNER~1`)는 이 PC 에서만 확인했고 판정이 같았다.

재현: `python -X utf8 .ai-collab/evidence/R375/R375_4_stale_base_folder_20261229.py <lib 폴더> …`
