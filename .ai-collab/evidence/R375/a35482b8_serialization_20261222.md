# a35482b8 직렬화 비교 실측 (2026-12-22 · 읽기 전용 · 사본 측정)

측정: `a35482b8_serialization_bench.py` · 원자료 `a35482b8_serialization_20261222.json` · Python 3.14 · orjson 3.11.8 · 반복 7회 중앙값 · 운영 파일 쓰기 없음(TemporaryDirectory 사본).
설치 현황 [확인]: orjson 있음 · msgpack 없음 → **msgpack 수치 [미확인]**(pip install 금지) · ujson·cbor2 없음.

## 1. 자주 읽고 쓰는 파일 (크기 · 호출부)
| 파일 | 크기 | 호출부 [확인] |
|---|---|---|
| .claude/state/jsonl-scan-cache.json | 4.41MB | statusline_context.py:1137 `_SCAN_PATH` · 1146 읽기 · 1175~1178 tmp+replace 쓰기(상태줄 갱신마다) |
| .claude/state/dispatch-log.jsonl | 2.0MB | request-ledger.py:1976 `DISPATCH_LOG` (append) |
| .claude/state/regression-gate.json | 1.62MB | independent_verifier.py 게이트 결과 저장 |
| .claude/state/request-ledger.json | 0.95MB | request-ledger.py:60 `LEDGER` · 207 `_load` (원장 명령·Stop 훅마다) |
| .ai-collab/state.json | 0.51MB | ai-collab-report.py:32 `STATE` (indent=2 · 8,975줄) |
| .claude/state/token-usage.jsonl | 0.36MB | state 로그(append) |

## 2. 결과 (ms, 중앙값 · 인코드/디코드 · 크기 byte · zlib6 크기)
| 파일 | json | orjson | 비고 |
|---|---|---|---|
| scan-cache 4.4MB | 141 / 123 · 4,777,053 | 18.1 / 29.4 · 4,413,994 | zlib6 1.76MB / 1.73MB |
| ledger 0.95MB | 30.8 / 23.3 · 820,937 | 2.1 / 14.5 · 794,245 | indent2 원본 950,459 = orjson indent2 와 byte 동일 |
| state.json 0.51MB | 12.7 / 10.4 | 1.1 / 5.4 | indent2 498,978 byte |
| regression-gate 1.6MB | 10.1 / 6.6 | 1.5 / 3.1 | |
| dispatch-log jsonl 2.0MB | 14.9 / 11.7 | 1.6 / 5.4 | |
| token-usage jsonl 0.36MB | 3.8 / 2.6 | 0.4 / 1.5 | |
- [확인] 6개 파일 모두 json·orjson 왕복 동등 True. zlib: 압축 후 크기는 json/orjson 거의 같음(약 1/4~1/6) · 형식 영향 작음.
- [확인] 절대 이득: 가장 큰 scan-cache 왕복 264ms→48ms(약 216ms 절감) · ledger 왕복 54ms→17ms(약 37ms) · 나머지 10ms 안팎. 훅 1회 223ms·게이트 수천 초 대비 ledger·state 는 한 자릿수~수십 ms 규모.
- [미확인] msgpack 속도·크기(미설치). [추정] msgpack 은 orjson 보다 느리거나 비슷하고 크기는 JSON 대비 10~25% 작은 수준(수치 근거 없음).

## 3. 왕복 동등성 경계 (합성 사례 · [확인])
| 사례 | json | orjson |
|---|---|---|
| 한글·이모지 | 동등 | 동등 |
| 2^70 정수 | 동등 | **TypeError** |
| int64 최대 | 동등 | 동등 |
| NaN / Infinity | 동등(비표준 NaN 출력) | **null 로 변환 → 불일치** |
| 정수 키 {1:"a"} | 키가 "1" 로 바뀜(불일치) | **TypeError**(OPT_NON_STR_KEYS 필요) |
| 중첩 200단 | 동등 | 동등 |

## 4. 근거 (공식 · 2026-12-22 확인 · 본문 읽음)
- orjson README https://github.com/ijl/orjson : "serializes Nan, Infinity, and -Infinity ... as null" · "raises JSONEncodeError on an integer that exceeds 64 bits" · "OPT_NON_STR_KEYS" 로 비 str 키 허용 · 직렬화 "like 10x as fast as json" 주장(우리 실측 직렬화 7~14배·역직렬화 1.5~4배로 방향 일치).
- msgpack-python README https://github.com/msgpack/msgpack-python : `pip install msgpack` · packb/unpackb · `use_bin_type=True`·`raw=False` 기본 · `strict_map_key=True` 기본(map 키는 bytes·str 만) · Windows 에서 바이너리 휠이 없으면 Visual Studio 필요(순수 파이썬은 느림). [미확인] 3.14 휠 제공 여부.
- 기존 12-19 실측(reports/R375.md:6972)과 일치(상위 jsonl 6개 3.0배). 이번엔 파일 종류 확대·크기·경계 추가.

## 5. 결론 · 채택/기각
| 후보 | 판정 | 사유 1줄 |
|---|---|---|
| msgpack 전면 도입 | **기각** | 미설치·새 의존성 · 사람이 읽는 원장·git diff·grep 감사 경로 상실 · 실측 근거 없음 |
| 원장·state.json 형식을 orjson 으로 교체 | **기각** | 절감 수십 ms 에 그치고 2^70·NaN·정수키 동작 차이로 하위 호환 위험 · indent2 출력은 byte 동일하나 이득 없음 |
| jsonl-scan-cache.json 만 orjson 국소 적용(실패 시 json fallback) | **보류(후보)** | 유일하게 의미 있는 이득(왕복 약 216ms/호출) · 단 상태줄 호출 빈도·캐시 크기를 먼저 줄이는 것(증분·캐시 정리, tmp 잔여 2.7~2.9MB 2개 관측)이 우선 · 도입 시 json fallback·NaN/정수키 시험 필수 · 이번 단계 코드 변경 없음 |
| zlib 압축 저장 | **기각** | 크기 1/4~1/6 이나 사람 판독·grep 불가 · 디스크 이득이 요구 아님 |
- 스키마/버전: 현행 json 파일은 필드로 버전 표기 가능(scan-cache 키에 `|v2` 접미) · 바이너리 도입 시 매직·버전 헤더 필요 → 도입 안 하므로 변경 없음.
- 판정 요청: **1 종결해 주세요 (실측 결과 기반 미도입 · scan-cache 국소 orjson 은 후보로 남김).**
