# 보이는 창 금지 (공통 핵심)

> 근거 사례·훅 시험은 키트 저장소의 `no-visible-windows-kit.md`.

1. 테스트·검증·서버 재기동은 창 없이: `run_in_background` · PowerShell `-WindowStyle Hidden` · bash 에서 cmd 의 start 는 `MSYS_NO_PATHCONV=1 cmd //c 'start "" /b …'` 만.
2. 시험으로 띄운 프로세스는 끝나면 닫는다. 원래 떠 있던 서버는 원래 방식으로 되돌린다.
3. 실행할 `.bat`·`.cmd`·`.ps1` 안에 `/b` 없는 start·`cmd /k` 가 있는지 먼저 본다 (창이 뜬다).
4. 사용자가 원할 때만 `ALLOW_VISIBLE_WINDOW=1`. 훅 `block-visible-windows` 가 강제한다.
