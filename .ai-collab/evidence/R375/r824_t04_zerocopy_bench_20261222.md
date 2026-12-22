# R824 t04 Zero-copy 적용성 실측

- 검토 R375 key 1068c8bedb2c1393 (관련 4e13d0fb2971ca30 · 7925b714177fabf5 — 같은 12개 기술 지시문) · 스크립트 `r824_t04_zerocopy_bench_20261222.py`
- 작성 2026-12-22 · 운영 코드 수정 0 · git 쓰기 0 · 원장/state.json 쓰기 0 · 설치 0 · pytest 묶음 실행 0
- **부하 주의 [확인]**: 회귀 게이트 병행 중 측정 (각 실행 시작·끝 psutil CPU 84~100% · 메모리 72~75%) → 절대값은 부풀려짐 · 방식 간 상대 비교로만 사용. cold = 1회차(파일 캐시 강제 비움 금지라 근사) · warm = 5회 교차 중앙값.
- 표기: [확인] 이번 실행 관측 · [추정] 근거 있는 가설 · [미확인] 확인 못 함

## 실제 호출부 [확인]
- `.claude/scripts/merge-to-target.py:924` `_write_all` `memoryview(data)` + `os.write` 반복 · `:1299` 같은 꼴 (이미 적용)
- `hashlib.sha*(….read_bytes())` 꼴 9곳 (시험 제외 grep) · `hashlib.file_digest` 사용 0곳
- `readinto`·`mmap` 사용 0곳 (grep)
- 선행: `7925b714_bench_zerocopy_20261220.py.txt` (합성 32MB) — 이번은 실제 파일 3개

## 측정 원문 [확인]
```text
부하 시작: cpu 98.2% mem 73.7%

.ai-collab/reviews/R375.md · 1.44MiB · os.write 반복 횟수 mv=1 slice=1 · 해시 동등 OK
  sha256(read_bytes) [현행 꼴]	1회차 5.59ms	중앙 4.40ms	추가 할당 최대 1.44MiB
  hashlib.file_digest	1회차 3.54ms	중앙 3.54ms	추가 할당 최대 0.38MiB
  read()	1회차 2.01ms	중앙 2.10ms	추가 할당 최대 1.57MiB
  readinto(memoryview)	1회차 2.27ms	중앙 2.32ms	추가 할당 최대 1.44MiB
  os.write + memoryview [현행 _write_all]	1회차 3.97ms	중앙 4.46ms	추가 할당 최대 1.44MiB
  os.write + bytes 슬라이스	1회차 4.97ms	중앙 4.81ms	추가 할당 최대 1.44MiB

.claude/state/request-ledger.json · 0.93MiB · os.write 반복 횟수 mv=1 slice=1 · 해시 동등 OK
  sha256(read_bytes) [현행 꼴]	1회차 2.99ms	중앙 2.97ms	추가 할당 최대 0.93MiB
  hashlib.file_digest	1회차 2.72ms	중앙 2.72ms	추가 할당 최대 0.38MiB
  read()	1회차 1.44ms	중앙 1.44ms	추가 할당 최대 1.06MiB
  readinto(memoryview)	1회차 1.53ms	중앙 1.66ms	추가 할당 최대 0.93MiB
  os.write + memoryview [현행 _write_all]	1회차 3.31ms	중앙 3.39ms	추가 할당 최대 0.93MiB
  os.write + bytes 슬라이스	1회차 3.80ms	중앙 3.80ms	추가 할당 최대 0.93MiB

.ai-collab/evidence/R375/996f622c_spawn_ast_map_20261217.json · 3.26MiB · os.write 반복 횟수 mv=1 slice=1 · 해시 동등 OK
  sha256(read_bytes) [현행 꼴]	1회차 10.07ms	중앙 10.25ms	추가 할당 최대 3.26MiB
  hashlib.file_digest	1회차 7.79ms	중앙 8.07ms	추가 할당 최대 0.38MiB
  read()	1회차 4.97ms	중앙 5.02ms	추가 할당 최대 3.38MiB
  readinto(memoryview)	1회차 5.58ms	중앙 5.58ms	추가 할당 최대 3.26MiB
  os.write + memoryview [현행 _write_all]	1회차 8.76ms	중앙 9.13ms	추가 할당 최대 3.26MiB
  os.write + bytes 슬라이스	1회차 9.83ms	중앙 9.44ms	추가 할당 최대 3.26MiB

부하 끝: cpu 94.6% mem 74.2%
```

## 판정
- **미채택 (현행 유지 · 기존 memoryview 2곳은 그대로)**.
- [확인] `os.write` 는 0.9~3.3MiB 를 1회에 다 써서 반복 횟수 1 → memoryview 와 bytes 슬라이스 차이 0.3~0.4ms(오차 수준). 이미 들어가 있는 코드는 짧은 쓰기 대비 안전장치로 유지.
- [확인] `readinto` 는 `read()` 보다 빠르지 않음(오히려 0.1~0.6ms 느림) · 추가 할당 차이 0.13MiB.
- [확인] `hashlib.file_digest` 는 파일당 0.3~2.2ms 빠르고 추가 할당이 파일 크기 → 0.38MiB 로 일정. 그러나 대상 파일이 모두 3.3MiB 이하라 절감이 호출당 수 ms · 16GB PC 에서 메모리 압박 요인 아님 → 9곳 교체 실익 없음.
- [추정] 수백 MB 파일을 해시하는 호출부가 생기면 `file_digest` 가 맞는 선택 (지금은 해당 호출부 없음).
