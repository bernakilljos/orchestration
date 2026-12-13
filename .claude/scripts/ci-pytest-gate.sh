#!/usr/bin/env bash
# ci-pytest-gate.sh — CI 에서 pytest 종료 코드를 구분해 실패를 그대로 전파 (R346 · 2026-11-20).
# 종전 test-matrix.yml: `pytest ... 2>/dev/null || echo "No tests found"` → 시험 실패·수집 0건·사용 오류가 모두 success
#   (실측: 'Run pytest' 1초 = 없는 경로 plugins/*/tests 로 rc 4 인데 success).
# pytest 공식 종료 코드: 0 통과 · 1 실패 · 2 중단 · 3 내부 오류 · 4 사용 오류 · 5 수집 0건 (docs.pytest.org Exit codes).
# usage: ci-pytest-gate.sh <pytest 인자...>   · PYTEST_CMD 로 실행 명령 대체 (결함 주입 시험용)
set -u
# 2026-11-20 (R346 후속): 실패 시험 이름을 CI 주석(::error::)으로도 낸다 — Actions 로그는 인증이 있어야 읽히지만
#   주석은 공개 check-runs API 로 보여, 로컬에서 재현 안 되는 러너 전용 실패를 진단할 수 있다 (최대 20건 · 출력은 그대로 화면에도).
OUT="${TMPDIR:-${TEMP:-/tmp}}/ci-pytest-gate.$$.log"
set -o pipefail
# dc884016: 추적 시험의 실제 결과를 junit 에서 직접 읽으려고 결과 파일을 함께 남김 (CI_PYTEST_JUNIT=0 이면 끔)
JUNIT="$OUT.junit.xml"
_jarg=()
[ "${CI_PYTEST_JUNIT:-1}" = "0" ] || _jarg=("--junitxml=$JUNIT")
${PYTEST_CMD:-python -m pytest} "$@" "${_jarg[@]}" 2>&1 | tee "$OUT"
rc=$?
set +o pipefail
# R346 후속 5: -a = 로그에 NUL 등이 섞여도 텍스트로 읽음 (없으면 grep 이 줄 대신 "Binary file … matches" 만 냄 · Windows 러너 실측)
# R346 후속 6: GitHub 는 step 당 error 주석을 10개까지만 보여 준다 (실측: 실패 주석이 정확히 10건에서 잘림) →
#   ① 실패 전체·오류 줄·러너 환경을 여러 줄 주석 1건(::notice · 줄바꿈 %0A)으로 ② 줄별 error 는 7건까지 (+ 종료 코드 줄 + 러너 줄 = 한도 안)
if [ "$rc" -ne 0 ]; then
  {
    echo "[환경] bash=$(command -v bash) · $(bash --version 2>/dev/null | head -1)"
    echo "[환경] python=$(command -v python) · $(python --version 2>&1) · pwd=$(pwd) · TEMP=${TEMP:-} · HOME=${HOME:-}"
    echo "[환경] git user.name=$(git config user.name 2>/dev/null || echo 없음) · core.longpaths=$(git config core.longpaths 2>/dev/null || echo 없음)"
    grep -aE '^(FAILED|ERROR) ' "$OUT" 2>/dev/null | head -60
    grep -aE '^(E  |_{3,} .+ _{3,}$|[^ ]+\.py:[0-9]+: )' "$OUT" 2>/dev/null | cut -c1-300 | head -200
    # 2026-12-06: Linux 3.11 참고 단계가 4f952f60 이후 매번 rc 3(pytest 내부 오류)인데 원인 줄이 주석에 없었다 —
    #   INTERNALERROR> 추적 줄과, 실패 줄이 없을 때(rc 2·3·4) 출력 끝 40줄을 함께 남긴다
    grep -aE '^INTERNALERROR>' "$OUT" 2>/dev/null | cut -c1-300 | tail -60
    if ! grep -aqE '^(FAILED|ERROR) ' "$OUT" 2>/dev/null; then
      echo "[출력 끝 40줄]"; sed -e 's/\x1b\[[0-9;]*m//g' "$OUT" 2>/dev/null | tail -40 | cut -c1-300
    fi
  } | sed -E -e 's#([A-Za-z]:[\\/]+Users[\\/]+|/home/|/Users/)[^\\/ ]+#\1<user>#g' -e 's#pytest-of-[^\\/ ]+#pytest-of-<user>#g' > "$OUT.detail"
  # 후속 7: 주석 메시지는 약 4KB 에서 잘림 (f2bc6458 run 실측) → 3,500자 조각 최대 8건 (notice 도 step 당 10건 한도)
  sed -e 's/%/%25/g' -e 's/\r//g' "$OUT.detail" | awk -v max=3500 '
    { line = $0 "%0A"; if (length(buf) + length(line) > max && buf != "") { print buf; buf = "" } buf = buf line }
    END { if (buf != "") print buf }' | head -7 | awk '{ printf "::notice title=pytest-detail %d::%s\n", NR, $0 }'
  rm -f "$OUT.detail" 2>/dev/null
fi
# 2026-12-06 (R371 C3): 건너뛴 시험(-rs 의 SKIPPED 줄)을 통과·실패 무관하게 공개 주석 1건으로 — 러너에서 링크 시험 등이
#   실제로 실행됐는지(SKIPPED 아님) 인증 없이 확인 · notice 는 step 당 10건 한도(상세 8 + 이것 1) · 3,500자에서 자름
# dc884016: ANSI 색·CR 제거 후 인식 · 총수/출력수/절단 여부를 머리줄에 · 사용자 홈 경로 사용자명 가림 (공개 주석 민감정보 제거)
sed -e 's/\x1b\[[0-9;]*m//g' -e 's/\r$//' "$OUT" 2>/dev/null | grep -aE '^SKIPPED ' > "$OUT.skipall"
_nskip=$(wc -l < "$OUT.skipall" | tr -d ' ')
head -40 "$OUT.skipall" | cut -c1-240 | sed -E -e 's#([A-Za-z]:[\\/]+Users[\\/]+|/home/|/Users/)[^\\/ ]+#\1<user>#g' \
  -e 's#pytest-of-[^\\/ ]+#pytest-of-<user>#g' > "$OUT.skip"
_nout=$(wc -l < "$OUT.skip" | tr -d ' ')
_cut="절단 없음"; [ "${_nskip:-0}" -gt "${_nout:-0}" ] && _cut="절단 있음(앞 ${_nout}줄만)"
{ echo "[건너뜀] 총 ${_nskip:-0}줄 · 출력 ${_nout:-0}줄 · ${_cut} (-rs 기준)"; cat "$OUT.skip"; } | sed -e 's/%/%25/g' \
  | awk '{ buf = buf $0 "%0A" } END { if (length(buf) > 3500) buf = substr(buf, 1, 3480) "%0A[3500자 절단]"; printf "::notice title=pytest-skipped::%s\n", buf }'
rm -f "$OUT.skip" "$OUT.skipall" 2>/dev/null
# dc884016: 추적 시험(ci-tracked-tests.txt)의 실제 결과를 junit 에서 직접 판정해 공개 주석 1건 (줄 부재로 PASS 판정 X)
_trk="${CI_TRACKED_TESTS:-$(dirname "$0")/ci-tracked-tests.txt}"
if [ -f "$_trk" ]; then
  python -X utf8 "$(dirname "$0")/ci_tracked_tests.py" "$JUNIT" "$_trk" 2>&1 | sed -e 's/%/%25/g' -e 's/\r//g' \
    | awk '{ buf = buf $0 "%0A" } END { printf "::notice title=pytest-tracked::%s\n", substr(buf, 1, 3500) }'
fi
# e9b5a5b8 P0: 단계 집계 공개 주석 1건 — pytest 종료 코드 + junit 수집·통과·실패·오류·건너뜀 (continue-on-error 단계의 실패를 작업 success 와
#   구분 · rc≠0·실패·오류·수집 0 = «PASS 로 세지 않음») · notice 한도: 상세 7 + 건너뜀 1 + 추적 1 + 집계 1 = 10
python -X utf8 "$(dirname "$0")/ci_tracked_tests.py" --summary "$JUNIT" "$rc" 2>&1 | head -1 | sed -e 's/%/%25/g' -e 's/\r//g' \
  | awk '{ printf "::notice title=pytest-summary::%s\n", substr($0, 1, 500) }'
# e238dbbd·16f4499c: 시험 이름·결과 목록(오류 원문 없음)을 CI_NODEIDS_OUT 에 남겨 환경 사이 수집 차이를 이름 단위로 대조
[ -n "${CI_NODEIDS_OUT:-}" ] && python -X utf8 "$(dirname "$0")/ci_tracked_tests.py" --nodeids "$JUNIT" "$CI_NODEIDS_OUT"
rm -f "$JUNIT" 2>/dev/null
grep -aE '^(FAILED|ERROR) ' "$OUT" 2>/dev/null | head -7 | while IFS= read -r line; do
  echo "::error title=pytest::${line}"
done
cov=""
grep -aqE '^(FAILED|ERROR) ' "$OUT" 2>/dev/null || cov="$(grep -a -m1 'FAIL Required test coverage' "$OUT" 2>/dev/null || true)"
rm -f "$OUT" 2>/dev/null
case "$rc" in
  0) echo "[ci-pytest-gate] 통과 (rc 0)" ;;
  1) # 12-10 실측(ff4d26c2 Linux): 실패 0 인데 rc 1 — pyproject fail_under(80) 미달이 «시험 실패» 로만 보였다 → 이유를 나눠 표시 (판정은 그대로 실패)
     if [ -n "$cov" ]; then
       echo "::error::[ci-pytest-gate] 시험 실패 0건 · 커버리지 기준 미달 (rc 1) — $cov"
     else
       echo "::error::[ci-pytest-gate] 시험 실패 (rc 1)"
     fi ;;
  2) echo "::error::[ci-pytest-gate] 실행 중단 (rc 2)" ;;
  3) echo "::error::[ci-pytest-gate] pytest 내부 오류 (rc 3)" ;;
  4) echo "::error::[ci-pytest-gate] 사용 오류 — 경로·옵션 확인 (rc 4)" ;;
  5) echo "::error::[ci-pytest-gate] 수집된 시험 0건 — 통과로 보지 않음 (rc 5)" ;;
  *) echo "::error::[ci-pytest-gate] 알 수 없는 종료 코드 $rc" ;;
esac
exit "$rc"
