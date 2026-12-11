# R375 144a24ccdb42cf92 — 원본·복원 blob 직접 대조 결과 (2026-12-12)

명령: `python -X utf8 .ai-collab/evidence/R375/144a_blob_compare.py .` (git cat-file · 읽기 전용 · 범위 안 빈 줄 제외 · 글자·순서 그대로 비교)

```text
R363: 일치 · 원본 bc9c1446211a 12~12 비어있지 않은 줄 1 · 현재 aa83196e482d 148~148 비어있지 않은 줄 1
R364: 일치 · 원본 0e42bc3e87ed 12~12 비어있지 않은 줄 1 · 현재 f18eb3719b6b 93~93 비어있지 않은 줄 1
R365: 일치 · 원본 e33bf06ab744 12~12 비어있지 않은 줄 1 · 현재 0334ff524389 76~76 비어있지 않은 줄 1
R366: 일치 · 원본 91431ec21fd7 12~12 비어있지 않은 줄 1 · 현재 4958eba677dc 103~103 비어있지 않은 줄 1
R367: 일치 · 원본 a5c186867d69 12~20 비어있지 않은 줄 7 · 현재 d1e62a091c00 43~49 비어있지 않은 줄 7
R368: 일치 · 원본 2ac171ba4218 12~19 비어있지 않은 줄 6 · 현재 2e8be8cb9971 43~48 비어있지 않은 줄 6
R369: 일치 · 원본 7afcad123a75 12~12 비어있지 않은 줄 1 · 현재 b6fa1d5317ba 130~130 비어있지 않은 줄 1
R370: 일치 · 원본 b381c36819d1 12~12 비어있지 않은 줄 1 · 현재 39e07af163e1 75~75 비어있지 않은 줄 1
R371: 일치 · 원본 dea9c6d80106 12~33 비어있지 않은 줄 20 · 현재 1c401818972e 141~160 비어있지 않은 줄 20
R372: 일치 · 원본 8952c207766d 12~12 비어있지 않은 줄 1 · 현재 0d904cd6fc67 94~94 비어있지 않은 줄 1
R373: 일치 · 원본 3cec73721e88 12~12 비어있지 않은 줄 1 · 현재 ef3045d4fedc 78~78 비어있지 않은 줄 1
R374: 일치 · 원본 8c08e7c53918 12~12 비어있지 않은 줄 1 · 현재 365e5131c0f0 86~86 비어있지 않은 줄 1
요약: 12/12 일치
```

blob 소속 확인 (`git ls-tree -r <커밋>`): 원본 12개 모두 `808ed6c7` 의 `.ai-collab/reports/R3xx.md` · 현재 12개 모두 `337d4dcb` 의 같은 이름 파일 (각 1:1).
```text
808ed6c7 bc9c1446211a5e380573c468fd6efaf9e022e04a .ai-collab/reports/R363.md
808ed6c7 0e42bc3e87edb65de12ad686f579da52c65c6773 .ai-collab/reports/R364.md
808ed6c7 e33bf06ab74435a05f5341736e52bdf221f6b900 .ai-collab/reports/R365.md
808ed6c7 91431ec21fd7c37788f5a38a9b1911e712890bd2 .ai-collab/reports/R366.md
808ed6c7 a5c186867d697f25215bd6ddea8b9b87ba8dc408 .ai-collab/reports/R367.md
808ed6c7 2ac171ba4218d5050628ea06e064c006751ecd83 .ai-collab/reports/R368.md
808ed6c7 7afcad123a75bd3f93adefd465c779f3a1f4ffbc .ai-collab/reports/R369.md
808ed6c7 b381c36819d1d40f867d624c909fe939e70a2178 .ai-collab/reports/R370.md
808ed6c7 dea9c6d80106d470c6292a3c4840213c54139aa3 .ai-collab/reports/R371.md
808ed6c7 8952c207766df6477e34ae3edc44c09f0861c6e1 .ai-collab/reports/R372.md
808ed6c7 3cec73721e881c1d447c09a9f3e218c70c838793 .ai-collab/reports/R373.md
808ed6c7 8c08e7c53918a7135e18da6a817834127205f728 .ai-collab/reports/R374.md
337d4dcb aa83196e482d76f53f4b8e10ca236f3bde649da4 .ai-collab/reports/R363.md
337d4dcb f18eb3719b6bfdf0517f430a2a7184cd1484ee78 .ai-collab/reports/R364.md
337d4dcb 0334ff524389eb4691f09786d162f6ec23b361e8 .ai-collab/reports/R365.md
337d4dcb 4958eba677dcbc19f8cd2c420b7b21b80caaf9ac .ai-collab/reports/R366.md
337d4dcb d1e62a091c00e02a187b966f54c61bac2cd2d7b4 .ai-collab/reports/R367.md
337d4dcb 2e8be8cb9971ef537024d2c1ee2c607084e8d612 .ai-collab/reports/R368.md
337d4dcb b6fa1d5317ba1dd579fc62fbd035e38c375476c4 .ai-collab/reports/R369.md
337d4dcb 39e07af163e1862bbb77e262d82a4829590e9ce6 .ai-collab/reports/R370.md
337d4dcb 1c401818972edd334f4a89d50e86619d6fa307d3 .ai-collab/reports/R371.md
337d4dcb 0d904cd6fc67b26786cc303204000ec43b601dfa .ai-collab/reports/R372.md
337d4dcb ef3045d4fedc87c3a008cbb96926d456b8b94b62 .ai-collab/reports/R373.md
337d4dcb 365e5131c0f064141f44f847b2157171e06fc5cb .ai-collab/reports/R374.md
```
