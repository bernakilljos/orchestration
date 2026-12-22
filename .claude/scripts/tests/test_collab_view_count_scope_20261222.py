"""12-22 사용자 «종결 128건 맞추자 · 불일치 의심»: ChatGPT 는 state.json 의 seen∩done(모든 요청) = 128 을, 로컬 view 는
«종결 key 116» 을 말해 숫자가 어긋나 보였다. 원장 데이터는 원격·HEAD·작업본 모두 같았고(교집합 128 · 한쪽만 종결 0) 원인은 범위:
view 116 = 이 요청(R375) seen∩done 112 + 항목(seen) 없이 done 에만 있는 옛 key 4 · 128 = 모든 요청 seen∩done.
기대: view 머리줄이 범위별 숫자를 함께 밝힌다 (이 요청 항목 종결 · 항목 없이 종결 기록만 · 전체 요청 seen∩done).
CV_SRC 로 다른 판(HEAD 사본)의 collab_view.py 를 불러 역검증."""
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
SCRIPTS = Path(__file__).resolve().parents[1]


def _load(name, p):
    s = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


mod = _load("_acr_scope_t", SCRIPTS / "ai-collab-report.py")
cv = _load("_cv_scope_t", Path(os.environ.get("CV_SRC") or SCRIPTS / "lib" / "collab_view.py"))
RID = "R9200"
A, B, C = "열린 지시 하나", "끝난 지시 하나", "다른 요청의 끝난 지시"
KA, KB = (mod.review_item_key(RID, "P1", t) for t in (A, B))
KC = mod.review_item_key("R9300", "P1", C)
TEXT = f'---\nrequest_id: "{RID}"\n---\n# 검토\n\n## 1차\n- P1 {A}\n- P1 {B}\n'


def _head():
    seen = {KA: {"rid": RID, "prio": "P1", "text": A, "owner": "claude"},
            KB: {"rid": RID, "prio": "P1", "text": B, "owner": "claude"},
            KC: {"rid": "R9300", "prio": "P1", "text": C, "owner": "claude"}}
    done = {KB: {"rid": RID}, KC: {"rid": "R9300"}, "f" * 16: {"rid": RID}}   # 마지막 = 항목 없이 종결 기록만
    v = cv.build(TEXT, {"review_items_seen": seen, "review_items_done": done}, mod, RID, "b" * 40, None, {RID, "R9300"}, {})
    return v["text"].splitlines()[1]


def test_head_line_states_count_scope():
    h = _head()
    assert "이 요청 항목 종결 1" in h, h
    assert "항목 없이 종결 기록만 1" in h, h
    assert "전체 요청 seen∩done 2" in h, h


def test_head_line_keeps_existing_prefix():
    h = _head()
    assert h.startswith("열린 key 1 · 종결 key 2"), h
