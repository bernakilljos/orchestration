# 위험 작업 승인 (HITL · 공통 핵심)

> DB 스키마·감지 정규식·자동 진행 예외 표 등 상세는 키트 저장소의 `approval-gate-rules-kit.md`.

**위험 명령은 사용자 승인(`/approve <요청 ID>`) 뒤에만 실행한다.** 승인은 사용자가 직접 입력할 때만 기록된다 — Claude 가 대신 승인하지 않는다.

| 카테고리 | 예 |
|---|---|
| data_loss | `DROP TABLE` · `rm -rf` · `git reset --hard` · 비가역 삭제 |
| security | `curl … \| bash` · `sudo` · 키·토큰 노출 · 권한 상승 |
| cost | 대량 Batch API · 대량 클라우드 복사 |
| system | `npm publish` · `docker push` 운영 · OS 설정·레지스트리 변경 |
| irreversible | main 강제 push · `terraform apply -auto-approve` · 운영 배포 |

- 승인은 1회 · 30분 · 같은 명령 · 같은 폴더. 스크립트 내용이나 HEAD 가 바뀌면 다시 승인받는다.
- 일반 파일 읽기·쓰기·로컬 commit·origin 일반 push 는 자동 진행한다 (비밀값 검사는 유지).

## 승인 만료
승인은 30분 · 대기 요청은 24시간이 지나면 만료된다. 만료되면 다시 요청한다.

## 금지
1. 감지 결과를 무시하고 실행 2. 승인 게이트 우회 3. 사용자 미응답 시 자동 진행 4. 만료된 승인 재사용
- 승인 안내에는 `/approve <id>` 만 쓴다. 승인 문자열·비밀값은 안내·로그·보고 어디에도 쓰지 않는다.
