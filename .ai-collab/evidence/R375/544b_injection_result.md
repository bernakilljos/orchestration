# R375 544b050e — 수정 뒤 새 세션 주입 실측 (2026-12-12)

- 수정 커밋 8a72d9ff (12-11) 이후 처음 시작한 세션 7266e913 (12-11 23:4x~) 의 UserPromptSubmit 주입 전수
- 명령: `python -X utf8 .ai-collab/evidence/R375/544b_injection_measure.py <세션 jsonl>` (세션 기록 원본은 사용자 설정 폴더라 저장소 밖 · 측정 스크립트와 결과만 커밋)
- 결과: `{"injections": 14, "avg_chars": 1398, "max_chars": 4519, "total_chars": 19581, "line_4x_reuse": 0, "injections_with_repeated_line": 0}`
- 수정 전(12-11 보고): 20분 안 숫자만 다른 재주입 815문단·412KB · 매 프롬프트 «[4중 재사용 ★10 hook]» 2줄 · 글자 `\n`
- 수정 후: «[4중 재사용» 주입 줄 0 · 한 주입 안 같은 줄 반복 0 회차 · 주입 총량 위 total_chars
