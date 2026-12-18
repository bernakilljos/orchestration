# R824 · 49e857ea — 추가 가속 기술 12개 적용성 검증 (압축·복사·GPU) · 1단계 읽기 전용

- 지시 원문: `git show 49e857ea -- .ai-collab/reviews/R375.md` 추가 18줄 · 9764da29 지시에 통합 (짝 문서: `R824_9764da29_file_io_inventory_20261218.md`)
- 작성 2026-12-18 · 소스·시험·설정 수정 0 · git 쓰기 0 · 패키지 설치 0 · 드라이버/하드웨어 변경 0
- 표기: [확인] 직접 관측 · [추정] · [미확인]/미측정. 아래 1회성 시간 값은 **회귀 게이트가 도는 부하 중 3회 표본(워밍 상태)** — cold/warm 교차 3회 전이므로 성능 결론으로 쓰지 않는다.
- 원시 출력·스크립트: `%TEMP%\claude\s\516258475300\scratchpad\r824_io\` (zlib_once.py/.txt · gitkit_copy_once.py/.txt · bench_accel.py(미실행) · record_ev.py)

## 0. 요구사항 체크리스트

| 원문 요구 | 상태 | 근거 |
|---|---|---|
| 12개 기술별 현재 코드 지점 파일:줄 | 완료 | §2 표 ① 열 |
| `_pack_evidence` zlib level9·증거 복원·`_gitkit` template copy·worktree·색인·캐시·DB·RAG·Hook·StatusLine 호출부 최신 확인 | 완료 | §1 |
| 설치 여부 (설치 금지) | 완료 | §1.2 |
| 이 PC 실제 지원 (GPU·파일시스템·CPU SIMD) | 완료 | §1.3 |
| 적용 후보/미채택 사유 | 완료 ([추정]) | §2 표 ④ 열 |
| 측정 계획 | 완료 (스크립트 작성·미실행) | §2 표 ⑤ 열 · §3 |
| 공식 URL 10개 읽고 external-evidence 기록 | 완료 (9 read · 1 웹 실패 → 설치판 로컬 문서) | §4 |
| cold/warm 3회 교차 · wall/p95/CPU/RAM/VRAM/I·O/압축률/토큰/동등성 | 미측정 | 게이트 뒤 단독 (`bench_accel.py`) |

## 1. 현재 상태 [확인]

### 1.1 코드 지점
| 영역 | 파일:줄 | 현재 동작 |
|---|---|---|
| 증거 압축 | `.claude/scripts/lib/independent_verifier.py:1055-1100` `_pack_evidence` (1068 `zlib.compress(raw, 9)` + base64) | 실행별 run_events 에 원본 1회 압축 · 나머지는 개수+sha256 16자(1066) |
| 노드 집합 압축/복원 | 같은 파일 3492 (zlib 9) · 3531-3537 복원 (`zlib.decompress(base64.b64decode)`) · `lib/contract_tests.py:292` 복원 | 손상 = 빈 목록 |
| 원자 저장 | 1102 `_write_stamp` (tmp → `os.replace`) · 1115 `_gate_history_append` (append-only jsonl) | |
| 내용 해시 캐시(CAS 성격) | `independent_verifier.py:491` (본문 sha256+종류+Python 버전+정책 키) · `ai-collab-report.py:68-147` `ai-collab-gitcache.json` (blob id 키 · `git cat-file --batch` 묶음) | blob/sha 불변 키 |
| 증분 파싱 | `statusline_context.py:1165-1205` `_scan_jsonl` (size/off · seek) · `ai-collab-report.py:3633-3680` `_read_timeline` (끝 바이트 상한) · 3047 로그 끝 16 KB | |
| 시험 fixture 복사 | `.claude/scripts/tests/_gitkit.py:59-83` 일꾼당 `git init` 1회 → `shutil.copytree(tpl, dst)` (기본 copy_function = copy2) · 67개 시험 파일 사용 | 주석 실측: init 1051 ms → 복사 119 ms (게이트 부하 p50) |
| 게이트 격리 | `gate-isolated.py:57-74` 저장소별 worktree 재사용 · 162/417/517 `shutil.copyfile` (결과 파일) · `target-test-isolated.py:87,90` copytree/copy2 | worktree 1개 ≈350 MB / 7.8~8.2천 파일 (du) |
| SQLite 트랜잭션 묶음 | `lib/state_db.py:59` `BEGIN IMMEDIATE` · `lib/improvement_db.py:125` | |
| RAG/색인 | `rag-recall.py` (chromadb · 기본 꺼짐) · `lookup-rule.py:322` BM25 (rules.json 450 KB 매 프롬프트 로드) · `improvement.db` FTS5 | |
| StatusLine | `statusline_context.py` 1회 렌더 = open ≈193~213 · 논리 읽기 ≈8 MB · 큰 JSON 3개가 89% (짝 문서 §4) | |
| zero-copy 흔적 | `merge-to-target.py:913,1288` `memoryview(data)` | 그 외 readinto/mmap 사용 0 (grep) |
| 직렬화 | 전부 json/jsonl · `orjson` 설치돼 있으나 코드 사용 0 (`grep -rln "import orjson"` 결과 없음) | |

### 1.2 설치 여부 (`pip show` · 설치하지 않음)
| 패키지 | 상태 |
|---|---|
| lz4 | 없음 |
| python-snappy | 없음 |
| msgpack | 없음 |
| zstandard | 0.25.0 설치됨 |
| (표준) `compression.zstd` | Python 3.14.2 표준 모듈 사용 가능 · zstd 1.5.7 |
| zlib 런타임 | `1.3.1.zlib-ng` (zlib-ng = SIMD 최적화 구현) |
| orjson | 3.11.8 설치됨 (미사용) |
| numpy 2.4.1 · chromadb 1.5.6 · sentence-transformers 5.3.0 | 설치됨 |

### 1.3 이 PC 지원 (읽기 전용 탐지)
| 항목 | 결과 | 명령 |
|---|---|---|
| GPU | Intel(R) Iris(R) Xe Graphics (AdapterRAM 1 GB 표기 · 공유 메모리) · **NVIDIA 없음** | `nvidia-smi` → 명령 없음 · `Win32_VideoController` |
| CPU | 12th Gen Intel Core i7-1260P · 코어 12 · 논리 16 | `Win32_Processor` |
| SIMD | SSE4.2 True · AVX True · AVX2 True · AVX-512F False | `IsProcessorFeaturePresent(38/39/40/41)` |
| RAM | 15.7 GB | `Win32_ComputerSystem` |
| 볼륨 C: | NTFS · 4 KB 클러스터 · ReFS 아님 | `Get-Volume` (`fsutil fsinfo volumeinfo C:` = Error 5 Access is denied — 관리자 필요 · 상승 안 함) |
| 디스크 | SAMSUNG MZVL4256HBJD NVMe SSD | `Get-PhysicalDisk` |
| shutil Windows 경로 | `_winapi.CopyFile2` 있음 · `io.DEFAULT_BUFFER_SIZE` = 131072 | python |

### 1.4 1회성 소규모 계측 (부하 중 · 워밍 · 3회) [확인 · 결론 아님]
`zlib_once.py` — 현재 `.claude/state/regression-gate.json` 안 zlib 원문 8개를 복원해 합친 1,441,828 B:
```text
level 1: out=379251 ratio=0.2630 comp_ms=[7.46, 8.02, 8.14] decomp_ms=[4.71, 4.73, 4.84]
level 6: out=261673 ratio=0.1815 comp_ms=[29.39, 30.31, 35.29] decomp_ms=[4.18, 4.21, 5.43]
level 9: out=261310 ratio=0.1812 comp_ms=[72.53, 65.35, 65.85] decomp_ms=[5.92, 4.02, 3.97]
```

관찰: level 9 → 6 은 크기 +0.14% 에 압축 시간 ≈ -55% · 단 절대값이 게이트 1회당 수십 ms 라 전체 게이트(수천 초) 대비 무의미한 규모 [추정].

`gitkit_copy_once.py` — 빈 저장소 템플릿(18 파일·26,323 B), scratchpad 안 생성 후 삭제:
```text
git init+config2 ms [507.2, 611.8, 518.7]
copytree(copy2) ms [85.7, 62.4, 59.2]
copytree(copyfile) ms [58.5, 54.1, 51.7]
```

관찰: 기존 `_gitkit` 의 «init 대신 복사» 가 이 조건에서도 ≈6~9배 빠름 [확인 1회]. copy2(CopyFile2·메타데이터 보존) 대비 copyfile 이 약간 빠르나 표본 3개·부하 중이라 판정 불가.

## 2. 12개 기술 적용성 표

| # | 기술 | ① 현재 지점 | ② 설치 | ③ 이 PC 지원 | ④ 적용 후보 / 미채택 사유 | ⑤ 측정 계획 |
|---|---|---|---|---|---|---|
| 1 | Adaptive Compression | `_pack_evidence:1068`·`3492` 고정 level 9 | (zlib 표준) | 지원 | 후보: 크기·접근 빈도 따라 «비압축/1/6/9» 선택 — 단 현재 압축 비용이 게이트 대비 극소 [추정] → 우선순위 낮음 · 고정 임계 강제 금지 | 증거 크기 분포별 level 별 시간·비율·전체 게이트 wall 비교 3회 |
| 2 | LZ4/zstd/Snappy/zlib | 위와 동일 · 복원 3531·contract_tests 292 | lz4·snappy 없음 · zstd 표준 모듈+pip 있음 | 지원 (CPU) | 후보: zstd(표준 모듈이라 의존성 추가 없음) — 기존 reader 호환 위해 형식 태그 필요 · 현행 zlib-ng 가 이미 빠름 · lz4/snappy 는 의존성 추가 실익 미입증 → 미채택 | `bench_accel.py` zlib1/6/9·zstd1/3/9 · 압축률·해제·RSS · 기존 복원 경로 동등성 |
| 3 | mmap | 사용 0 | 표준 | 지원 (빈 파일 매핑 불가 · 다른 매핑 있으면 resize OSError — 공식 문서) | 후보 약함: 큰 파일 부분 접근은 이미 seek 꼬리 읽기(`_read_timeline`·`_tail_n_lines`·`_scan_jsonl`) · append 중인 파일 매핑은 교체·truncate 위험 → 미채택 [추정] | `bench_accel.py` mmap 꼬리 64 KB vs seek 읽기 |
| 4 | Zero-copy | `merge-to-target.py:913,1288` memoryview | 표준 | Windows: copyfile 은 커널 복사 아님(1 MiB 버퍼 루프) · copy2 = CopyFile2 | 후보 없음: 병목이 바이트 복사가 아니라 JSON 파싱·git 프로세스 기동 [확인 짝 문서 §3·§4] | tracemalloc 할당량 비교(필요 시) |
| 5 | Buffered I/O | 기본 버퍼 (DEFAULT_BUFFER_SIZE 128 KB) · fsync 는 원자 게시 지점 | 표준 | 지원 | 후보 없음 [추정]: 작은 쓰기 반복 지점 미발견 · 로그 append 는 줄 단위 | 로그 append 지점 쓰기 횟수 계측 (audit hook) |
| 6 | Batch I/O | 이미 `git cat-file --batch`(ai-collab-report `_git_batch`) · `git log` 1회 묶음(`_last_commit_times`) · SQLite `BEGIN IMMEDIATE` | — | — | **최우선 후보**: `timing_sensitive_tests` 의 git 25회(4.8 s/5.4 s) · `_review_queue` git 4회(0.73 s/0.9 s) [확인 cProfile] → 기존 묶음 패턴 재사용 | 수정 전/후 git 호출 수·wall · 학습 결과 동일성 |
| 7 | Incremental Parsing | `_scan_jsonl`(offset) · `_read_timeline` · `_RefIndex` 회차 캐시 · gitcache | — | — | 후보: R375 리뷰 답한 판 blob → `review_items` 결과 캐시 (재파싱 22~62 ms · 작음) · 상태줄 `jsonl-scan-cache.json` 2.6 MB 전체 로드가 증분의 역효과 [확인] | 상태줄 렌더 읽기 바이트·출력 동일성 |
| 8 | Content-addressable storage | Git blob · gitcache(blob 키) · `independent_verifier:491` sha256 키 · `_pack_evidence` sha | — | — | 현행 유지(신규 저장 엔진 금지) · 증거 중복 저장 여부는 미조사 [미확인] | run_events 중복 원문 수 집계 |
| 9 | CoW / fast-copy | `_gitkit.py:82` copytree(copy2) · gate worktree · target-test-isolated copytree | 표준 | C: = NTFS → **ReFS block cloning 불가** [확인] · Win11 24H2 이상이면 지원 복사 작업에서 네이티브 블록 복제(ReFS 한정 · 공식 문서) | 미채택: 볼륨 변경 금지 · hardlink 는 가변 파일 공유 위험(지시 금지) · `git clone --local` 은 objects 하드링크 — fixture 는 이미 템플릿 복사 | worktree add vs `clone --local --no-checkout` 시간 3회 (게이트 뒤 · 임시 폴더) |
| 10 | SIMD | zlib-ng(SIMD) · hashlib(OpenSSL) · json(C 가속) 이미 네이티브 | 표준 | AVX2 있음 · AVX-512 없음 | 미채택: 파이썬 루프 핫스팟은 정규식·json 이며 이미 C 구현 [추정] · orjson(SIMD JSON) 은 설치돼 있으나 상태줄 큰 JSON 3개 로드에 효과 있는지 미측정 | json vs orjson 로드 시간(같은 3파일) 3회 — 의존성 추가 없음(이미 설치)이지만 배포 대상 머신 설치 여부 별도 |
| 11 | GPU | 임베딩(chromadb·sentence-transformers · 기본 꺼짐) | — | **NVIDIA GPU 없음** (Intel Iris Xe 공유 메모리) → nvCOMP·CUDA 불가 [확인] | 미채택: 지원 하드웨어 없음 · pytest/Git/Hook/작은 JSON 에 GPU 강제 금지 | 해당 없음 (장비 조건부) |
| 12 | Binary serialization | 전부 JSON/JSONL | msgpack 없음 · orjson 있음 | 지원 | 미채택 [추정]: 증거·원장은 사람이 읽고 git diff 로 검토하는 정본 → 바이너리화는 검토성 손실 · pickle 금지 · 내부 캐시(jsonl-scan-cache)는 후보지만 먼저 구조(보관 id 수) 축소가 우선 | 캐시 파일만 json vs orjson vs msgpack(설치 필요 → 별도 승인) |

## 3. 측정 계획 (게이트 뒤 단독 · 미실행)

`bench_accel.py <출력 폴더> <증거 파일…>` — 작성·`py_compile` 통과만:
- 코덱: zlib 1/6/9 · `compression.zstd` 1/3/9 (설치 없음) · 왕복 동등성 assert
- 복사: copyfile vs copy2 3회 · mmap 꼬리 64 KB vs seek 읽기 3회
- 입력 후보: `.claude/state/regression-gate.json` · `.ai-collab/evidence/R375/996f622c_spawn_ast_map_20261217.json`(3.4 MB) · `a3137f0e_env_scan.json`(1.9 MB) — 읽기만
- cold/warm: 캐시 강제 제거 금지 → 회차 순서 회전 근사 · p50/max · peak RSS 기록 · VRAM 해당 없음
- 추가(게이트 뒤): `git worktree add --detach` vs `git clone --local --no-checkout` 3회 (임시 폴더 · 끝나면 정리)

## 4. 공식 근거 (확인일 2026-12-18) · external-evidence 기록

`record_ev.py` 로 `independent_verifier.py external-evidence` 호출 → 아래 «read/failed» 는 반환 `ok:true` [확인]. 로컬 `file://` 문서는 CLI 가 https 만 허용해 기록 거부 → 이 문서 인용만.

| 출처 | 결과 | 인용 | 적용 |
|---|---|---|---|
| github.com/lz4/lz4 | read | "compression speed > 500 MB/s per core … decoder … speed in multiple GB/s per core" | 미설치 · 외부 수치 사용 X |
| github.com/facebook/zstd | read | "targeting real-time compression scenarios at zlib-level and better compression ratios" · "Using this dictionary, the compression ratio achievable on small data improves dramatically" | 표준 모듈로 측정 후보 |
| github.com/google/snappy | read | "It does not aim for maximum compression, or compatibility with any other compression library; instead, it aims for very high speeds and reasonable compression." | 미채택 |
| docs.nvidia.com/cuda/nvcomp | read | "The nvCOMP library provides fast lossless data compression and decompression using a GPU." (Deflate·Gzip·LZ4·Snappy·Zstandard …) | 이 PC NVIDIA 없음 → 불가 |
| docs.python.org mmap | read | "if the file is empty Windows raises an exception (you cannot create an empty mapping on Windows)" · "Resizing the map will raise an OSError if there are other maps against the same named file." | 위험 근거 |
| docs.python.org shutil (efficient copy) | read | "On Windows shutil.copyfile() uses a bigger default buffer size (1 MiB instead of 64 KiB) … shutil.copy2() uses the native CopyFile2 call on Windows, which is the most efficient method, supports copy-on-write, and preserves metadata." | `_gitkit` copytree(copy2) 현행 근거 |
| docs.python.org io | read | "DEFAULT_BUFFER_SIZE … open() uses the file's blksize (as obtained by os.stat()) if possible." | 실측값 131072 |
| learn.microsoft.com ReFS block cloning (updated 2026-02-16) | read | "performs copies as a low-cost metadata operation" · "The source and destination files must be on the same ReFS volume." · "Starting with Windows 11 24H2 … block cloning occurs natively in supported Windows copy operations." | C: NTFS → 해당 없음 |
| git-scm.com/docs/git-clone | failed (ECONNRESET) | 대체: 설치판 `git-doc/git-clone.html` 2.52.0 — "--local … The files under .git/objects/ directory are hardlinked to save space when possible." · "--shared … this is a possibly dangerous operation" | fixture 하드링크 공유는 지시상 금지 쪽 |
| msgpack.org | read | "MessagePack is an efficient binary serialization format." | 미설치 · 미채택 |

해외/국내 적용 사례: 원문 검색·확인하지 않음 [미확인] — 외부 개선율은 사용하지 않는다.

## 5. 결론

- 12개 중 **이 PC·현재 코드에서 실익 근거가 있는 것은 #6 Batch I/O(git 프로세스 묶음) 1개** — 관측된 시간의 대부분(5.4 s 중 4.8 s · 0.9 s 중 0.73 s)이 git subprocess 기동 [확인]. 그다음 #7 (상태줄 캐시 구조) [확인 읽기 바이트 · 시간 미측정].
- #1·#2 압축은 실측 규모가 게이트 1회당 수십 ms [확인 1회] → 낮은 우선순위. 바꾼다면 의존성 없는 zstd 표준 모듈 + 형식 태그 + 옛 zlib reader 유지가 조건.
- #9 CoW/ReFS·#11 GPU 는 하드웨어·볼륨 미지원으로 미채택 [확인]. #3·#4·#5·#10·#12 는 병목 지점과 맞지 않아 미채택 [추정].
- 금지 준수: 패키지·드라이버 설치 0 · 볼륨/보안 설정 변경 0 · 관리자 상승 0 · 신규 엔진/상주 서비스/중복 DB 0 · 코드 수정 0 · git 쓰기 0.
