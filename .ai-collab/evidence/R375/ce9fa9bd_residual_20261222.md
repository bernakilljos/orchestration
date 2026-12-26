# R375 ce9fa9bd 잔여 보완 (2026-12-22)

## 잔여 원문 (reviews/R375.md 4681줄 근처)
> ce9fa9bd: orjson fallback 소스 확인, CPU 기능 탐지/동등성 시험 확인 잔여.

## 소스 확인 [확인]
- `.claude/scripts/statusline_context.py` `_scan_load` : orjson import 성공 -> `orjson.loads(raw)` · ImportError -> 표준 `json.loads`. 쓰기 `_scan_save` 는 표준 `json.dump`(allow_nan 기본 True).
- 킷 코드에 CPU 기능 탐지(avx·simd·cpuid) 분기 없음 [확인: 시험 `test_no_kit_side_cpu_feature_probe_exists`]. 가속 선택은 orjson 내부 몫 [미확인: orjson 내부 SIMD 선택 소스는 직접 열람 안 함 · 킷 쪽 분기 없음만 확인].

## 결함 발견 [확인] -> 최소 수정
- 반례: 표준 json 이 받는 NaN·Infinity·-Infinity·1e400·단독 서로게이트 `\ud83d` 를 orjson 은 `JSONDecodeError`(ValueError) 로 거부 -> 바깥 `except Exception` 이 **조용히 빈 캐시({})** 로 만듦 (orjson 있는 PC 와 없는 PC 결과가 다름).
- orjson 공식(Context7 /ijl/orjson README "Deserialize"): "raises JSONDecodeError ... if the input contains NaN, Infinity, or -Infinity, which the standard library allows, but is not valid JSON" · JSONDecodeError 는 ValueError 하위.
- 수정(1파일 · +9/-1): orjson 이 ValueError 를 내면 표준 json 으로 한 번 더. 실제로 깨진 파일은 두 번 다 실패 -> 기존대로 빈 캐시.
- 수정 전: `test_ce9fa9bd_residual_20261222.py` **5 failed, 24 passed** (NaN·Infinity·-Infinity·1e400·단독 서로게이트 · orjson 경로).
- 수정 후: 같은 시험 + 기존 `test_ce9fa9bd_scan_load_orjson_20261220.py` = **37 passed**.

## 시험 (실제 orjson 3.11.8 · 실제 json · mock 은 import 실패 주입(sys.modules["orjson"]=None)뿐)
- 동등성(orjson 유/무 비교): 한글·이모지·이스케이프 한글·64비트 경계 정수·-0.0·중복 키·빈 dict (6) · NaN/Inf 4x2 · 단독 서로게이트 · 잘못된 UTF-8/BOM/비dict 6x2 -> 모두 같은 결과.
- [확인·기록] 64비트 초과 정수: orjson=float(1.8446744073709552e+19) / 표준 json=int. 캐시 필드(size·off·건수)는 64비트 이내라 실영향 없음 · 수정 대상 아님 (시험 `test_oversized_int_divergence_is_documented_not_hidden`).

## 판정 요청 근거
fallback 이 조용히 실패하던 경로 1건 발견·수정·역검증 완료. 미확인: orjson 내부 CPU 가속 소스.
