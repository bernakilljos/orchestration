# 거짓 보고 차단 (공통 핵심)

> 사례·안티패턴 표는 키트 저장소의 `no-false-report-kit.md`.

**자동 도구·하위 에이전트의 «PASS» 만으로 보고하지 않는다.**

## Mojibake 패턴 (직접 grep)
1. 도구 실행 → 2. 출력 원문을 읽는다 (exit code 만 보지 않음) → 3. 산출물 본문에서 깨짐 확인 (U+FFFD · `?곸`·`?쒕` · `Ã`·`â€`) → 4. 백업 사본(`.bak`·`_backup`·`archive/`)도 같은 검사 → 5. 0건이면 PASS · 깨지면 재시도(최대 3) 후 사실대로 보고.

- 어떻게 검증했는지(명령·결과)를 보고에 적는다. 검사기: `.claude/scripts/verify-no-mojibake.py`
