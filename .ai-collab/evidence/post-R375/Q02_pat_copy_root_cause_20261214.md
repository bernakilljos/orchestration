# Q02 (R792) · 저장소 루트 PAT 사본 «Usersja205.git-credentials» 원인 (2026-12-14 · 토큰 원문 미포함)

기준선 Q02 «GitHub PAT 2건 — Usersja205.git-credentials L1~2» 의 원인 실측. 파일 내용은 열지 않음 (줄 수·토큰 형식 개수만).

| 확인 | 결과 |
|---|---|
| 파일 | 저장소 루트 `Usersja205.git-credentials` · 135바이트 · 2줄 · 토큰 형식 2 · 12-14 07:41 생성 [확인] |
| Git 추적 | `.gitignore:113 *git-credentials` 로 무시 · `git log --all` 이력 0 = 커밋·push 된 적 없음 [확인] |
| 원인 | 전역 `~/.gitconfig` `credential.https://github.com.helper store --file=C:\Users\<user>\.git-credentials` — git 설정 값의 `\` 는 이스케이프라 경로가 `C:Users<user>.git-credentials`(드라이브 상대) 로 해석 → **push 때마다 현재 작업 폴더에 PAT 사본 생성** [확인: 설정 원문 · 생성 시각 = 이 세션 push 직후] |
| 같은 설정의 다른 줄 | `credential.helper store --file=C:/Users/<user>/.git-credentials` (슬래시) = 정상 경로 |
| 영향 | 무시 규칙이 없는 다른 저장소에서 push 하면 그 저장소에 PAT 사본이 생겨 커밋될 수 있음 [추정] |
| 조치 | 전역 설정·사용자 파일 변경 금지 원칙으로 **수정·삭제 안 함** · 사용자에게 크리티컬(시크릿) 보고 · 수정안 = 그 줄 경로를 슬래시로 |
