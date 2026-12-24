"""R797 Q07 P1 (12-24) — 비용 0 결정적 fixture 로 개선 DB 의 롤백 입출력 계약 검증 (기존 엔진 · 새 코드 없음).

리뷰 «기존 결정적 fixture로 입출력·롤백 계약을 검증 가능하면 수행 · 빈 루프/중복 평가 엔진 개발 금지».
12-24 실측: 기존 시험 2파일(test_r375_improvement_db · test_q12_improvement_db_bootstrap)에 rolled_back 검사 0줄.
여기서 고정하는 계약 (lib/improvement_db.py):
  ① set_result(rolled_back) 은 근거 칸 없이도 기록된다 (verified 만 근거 필수) — 상태 전이일 뿐 실제 원복 증거 아님 (한계 고정)
  ② search: rolled_back 은 «피할 것» 에만 · «추천» 에 안 나옴
  ③ add_improvement: 같은 제목·같은 조건 재등록 거부 · 조건이 다르면 허용
  ④ verified → rolled_back 되면 추천에서 빠진다 (되돌린 개선 재추천 X)
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"


def _m():
    spec = importlib.util.spec_from_file_location("improvement_db_r797", LIB / "improvement_db.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _conn(tmp_path, monkeypatch):
    m = _m()
    p = tmp_path / "state" / "improvement" / "improvement.db"
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(p))
    monkeypatch.delenv("ORCH_IMPROVEMENT_RAG", raising=False)
    return m, m.connect(p)


def test_rolled_back_is_state_only_and_goes_to_avoid(tmp_path, monkeypatch):
    m, c = _conn(tmp_path, monkeypatch)
    a, _ = m.add_improvement(c, "프롬프트 지시 축약", "지시 짧게 → 토큰 절감", "규칙 3줄 압축", "windows python3.14")
    assert m.set_result(c, a, "rolled_back") == ""                       # ① 근거 없이 기록됨 = 상태 전이만
    row = c.execute("SELECT status, after_ref, evidence_sha FROM improvements WHERE id=?", (a,)).fetchone()
    assert row[0] == "rolled_back" and not row[1] and not row[2]
    r = m.search(c, "프롬프트 지시 축약")
    assert a not in [x["id"] for x in r["recommend"]]                     # ②
    assert a in [x["id"] for x in r["avoid"]]
    c.close()


def test_rolled_back_blocks_same_condition_reproposal(tmp_path, monkeypatch):
    m, c = _conn(tmp_path, monkeypatch)
    a, _ = m.add_improvement(c, "프롬프트 지시 축약", "h", "규칙 3줄 압축", "windows python3.14")
    assert m.set_result(c, a, "rolled_back", reason="품질 하락") == ""
    iid, err = m.add_improvement(c, "프롬프트 지시 축약", "다시", "x", "Windows  Python3.14")
    assert iid is None and "rolled_back" in err and "재등록 거부" in err   # ③ 같은 조건
    iid2, err2 = m.add_improvement(c, "프롬프트 지시 축약", "다른 조건", "x", "linux 저부하")
    assert iid2 and not err2
    c.close()


def test_verified_then_rolled_back_leaves_recommend(tmp_path, monkeypatch):
    m, c = _conn(tmp_path, monkeypatch)
    a, _ = m.add_improvement(c, "프롬프트 예시 추가", "few-shot", "예시 2개", "windows")
    assert m.set_result(c, a, "verified", after_ref="outcome:1", evidence_sha="") == ""
    assert [x["id"] for x in m.search(c, "프롬프트 예시 추가")["recommend"]] == [a]
    assert m.set_result(c, a, "rolled_back", reason="회귀 · 되돌림") == ""
    r = m.search(c, "프롬프트 예시 추가")
    assert r["recommend"] == [] and [x["id"] for x in r["avoid"]] == [a]  # ④
    c.close()
