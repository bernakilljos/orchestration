# b14ada78 — compose 서비스의 DB 종류 판정 (2026-12-28)

완료 조건(R375 리뷰 6474행): `docker compose restart <서비스>`에서 서비스가 어떤 DB인지 compose 파일로 확인하고, 모르면 충돌 가능(UNKNOWN)으로 본다.

## 구현 [확인]
- `lib/agent_registry.py`: `_compose_files`(읽을 파일 확정) → `_compose_services`(읽기) → `_compose_db_kind`(image 판정) → `derive_resources`
- 이름만으로 DB임을 아는 서비스(mysql 등)는 종전과 같다. 모르는 이름만 파일로 확인한다.
- 확인 못 하면 `db-server:@?` 쓰기로 잡아 모든 서버형 DB 작업과 겹치지 않게 한다.

| 상황 | 판정 |
|---|---|
| image 가 mysql·mariadb·percona | mysql |
| image 가 postgres·postgis·timescale·pgvector | postgres |
| 그 밖의 확정된 image (nginx·redis) | DB 아님 |
| 파일 없음·문법 오류·모르는 태그·여러 파일 중 하나 못 읽음 | UNKNOWN |
| 서비스 없음·build·extends·image 이름이 변수 | UNKNOWN |
| 종류를 모르는 DB 이미지(corp/icm-db), DB 데이터 폴더·포트만 보임 | UNKNOWN |
| COMPOSE_FILE(환경·.env·명령)·--project-directory·--env-file | UNKNOWN |
| 한 작업에 compose 명령이 20개를 넘음 | 넘은 것은 UNKNOWN |

## 외부 근거 [확인] (Docker 공식 문서 · Context7 로 본문 확인 · 2026-12-28)
- 기본 파일 이름: docs.docker.com/compose/intro/compose-application-model
- COMPOSE_FILE 과 상위 폴더 탐색: docs.docker.com/compose/how-tos/environment-variables/envvars
- override 합침: docs.docker.com/compose/how-tos/multiple-compose-files/merge

## 실행 [확인]
- compose 시험 45건 통과. 옛 판으로 돌리면 27건 실패한다(횟수 상한 시험 2건을 넣기 전 기준).
- 개발 중 찾은 결함: compose 명령 2,000회 반복 때 CPU 0.1초 → 5초대. 확인 횟수 상한 20으로 고쳐 0.11~0.25초.
- 속도 시험 132·135 각 1건이 게이트 부하 중 3초를 넘었다. 같은 입력의 CPU 시간은 옛 판과 새 판이 같다(1.5~1.6초, 0.16~0.20초).

## 기대값 변경 1건
`test_compose_with_db_service_and_non_db_service`는 compose 파일 없이 `web`을 DB 아님으로 봤다. 완료 조건과 어긋나므로, 시험이 `web: image nginx` 파일을 두고 확인하도록 바꿨다. 기대 결과(병렬 허용)는 그대로다.

## 확인하지 않은 것
- docker 를 실제로 실행하지 않았다. 변수 전체 해석은 하지 않는다.
- `agent_registry` 관련 시험 25개 파일을 한 번에 끝내지 못했다(570초 제한). 끝의 3개 파일은 따로 돌려 96건 통과했다. 앞부분은 출력 끝만 봐서 전체 결과를 확인하지 못했고, 묶음 게이트의 전체 회귀로 확인한다.
