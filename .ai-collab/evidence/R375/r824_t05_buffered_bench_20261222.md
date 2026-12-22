# R824 t05 Buffered I/O 적용성 실측

- 검토 R375 key 1068c8bedb2c1393 (관련 4e13d0fb2971ca30 · 7925b714177fabf5 — 같은 12개 기술 지시문) · 스크립트 `r824_t05_buffered_bench_20261222.py`
- 작성 2026-12-22 · 운영 코드 수정 0 · git 쓰기 0 · 원장/state.json 쓰기 0 · 설치 0 · pytest 묶음 실행 0
- **부하 주의 [확인]**: 회귀 게이트 병행 중 측정 (각 실행 시작·끝 psutil CPU 84~100% · 메모리 72~75%) → 절대값은 부풀려짐 · 방식 간 상대 비교로만 사용. cold = 1회차(파일 캐시 강제 비움 금지라 근사) · warm = 5회 교차 중앙값.
- 표기: [확인] 이번 실행 관측 · [추정] 근거 있는 가설 · [미확인] 확인 못 함

## 실제 호출부 [확인]
- `.claude/scripts/statusline_context.py:1176` `json.dump(_SCAN, f, separators=(",", ":"))` — 상태줄 렌더가 캐시를 바꿀 때마다 약 4.8MiB 기록 (tmp → `os.replace`)
- `json.dump(obj, f)` 꼴 37곳 (시험 제외 grep) · 원장 `request-ledger.py:341 _save` 는 이미 `json.dumps` 뒤 1회 기록
- `os.fsync` 20곳 (원자 게시 지점 — `independent_verifier.py:1203` · `state_db.py:417` 등) · jsonl append 는 프로세스당 1줄

## 측정 원문 [확인]
```text
부하 시작: cpu 96.0% mem 73.4% · io.DEFAULT_BUFFER_SIZE 131072

.claude/state/jsonl-scan-cache.json · 4.79MiB · json.dump 의 f.write 호출 수 619,390 · 방식별 출력 바이트 동일 OK
  json.dump(obj, f) 스트림	1회차 975.0ms	중앙 1097.8ms	최소~최대 975.0~1164.0ms
  f.write(json.dumps(obj)) 1회	1회차 253.5ms	중앙 256.2ms	최소~최대 204.9~288.9ms
    〃 buffering=1MiB	1회차 249.6ms	중앙 256.1ms	최소~최대 236.1~321.2ms
    〃 buffering=8KiB	1회차 243.6ms	중앙 245.2ms	최소~최대 223.6~286.5ms
    〃 + flush + fsync	1회차 269.6ms	중앙 297.7ms	최소~최대 269.6~390.8ms

.claude/state/request-ledger.json · 0.93MiB · json.dump 의 f.write 호출 수 62,835 · 방식별 출력 바이트 동일 OK
  json.dump(obj, f) 스트림	1회차 108.7ms	중앙 108.7ms	최소~최대 93.8~134.8ms
  f.write(json.dumps(obj)) 1회	1회차 50.8ms	중앙 46.6ms	최소~최대 38.1~50.8ms
    〃 buffering=1MiB	1회차 45.3ms	중앙 45.3ms	최소~최대 39.1~46.5ms
    〃 buffering=8KiB	1회차 48.8ms	중앙 43.1ms	최소~최대 40.5~48.8ms
    〃 + flush + fsync	1회차 71.2ms	중앙 65.5ms	최소~최대 52.4~71.2ms

.ai-collab/state.json · 0.50MiB · json.dump 의 f.write 호출 수 31,850 · 방식별 출력 바이트 동일 OK
  json.dump(obj, f) 스트림	1회차 58.1ms	중앙 58.1ms	최소~최대 51.0~108.8ms
  f.write(json.dumps(obj)) 1회	1회차 23.0ms	중앙 23.0ms	최소~최대 16.9~38.6ms
    〃 buffering=1MiB	1회차 19.9ms	중앙 19.9ms	최소~최대 19.4~25.1ms
    〃 buffering=8KiB	1회차 17.4ms	중앙 18.2ms	최소~최대 17.4~19.4ms
    〃 + flush + fsync	1회차 32.7ms	중앙 35.2ms	최소~최대 26.0~43.7ms

jsonl append (임시 파일)
  줄마다 open('a')+close ×200	중앙 177.1ms	(줄당 885µs)
  한 번 열어 200줄	중앙 1.4ms	(줄당 7µs)

관측: 끊긴 쓰기 흔적 jsonl-scan-cache.json.<pid>.tmp 23개 · 합 44.5MiB (읽기만 · 삭제 안 함)
부하 끝: cpu 95.1% mem 73.5%
```

## 판정
- **채택 후보 1건 (운영 코드는 이번에 수정하지 않음 · 메인 판단용)**: `statusline_context.py:1176` 을 `f.write(json.dumps(_SCAN, separators=(",", ":")))` 로.
  - [확인] 같은 객체·같은 출력 바이트에서 1,098ms → 256ms (4.3배 · 부하 중) · 원인은 `json.dump` 가 조각 619,390번을 `f.write` 로 넘기는 것 (버퍼 크기 문제가 아님 — 8KiB·128KiB·1MiB 차이 없음).
  - [확인] 쓰다 끊긴 임시 파일 `jsonl-scan-cache.json.<pid>.tmp` 가 측정 시점 23개·44.5MiB (크기가 제각각 = 쓰는 도중 종료) → 기록 시간이 렌더 제한 시간에 걸린다는 정황. [추정] 기록이 4배 짧아지면 끊김도 줄어든다 (끊김 원인 자체는 미재현).
  - 주의: `json.dumps` 는 결과 문자열 약 5MiB 를 한 번 더 메모리에 둔다 (16GB 에서 무시 가능). 내구성 계약(tmp+replace) 변화 없음.
- **미채택**: 버퍼 크기 조정(차이 없음) · fsync 제거(+12~40ms 는 원자 게시 내구성 비용 — 유지) · jsonl append 묶음(줄당 885µs 지만 호출부가 프로세스당 1줄이라 묶을 대상 없음).
- [미확인] 나머지 `json.dump` 36곳의 객체 크기 — 큰 파일은 scan-cache 뿐인 것으로 보이나 전수 크기 측정 안 함.
