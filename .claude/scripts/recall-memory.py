"""Memory 자동 검색-로드 — 사용자 메시지 -> 관련 feedback memory 추출.

UserPromptSubmit hook 에 통합:
1. 사용자 메시지 키워드 추출
2. ~/.claude/projects/<proj>/memory/feedback_*.md 검색
3. 매칭 memory description 추출 -> systemMessage 주입

목적: Memory 가 있어도 Claude 가 잊는 문제 해결 (5 핵심 부품 중 #4 Memory 보완).
"""
import sys
import re
import json
from pathlib import Path
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
try:
    import orch_names as _orch_names
except ImportError:  # 단독 사본(orch_names.py 없이 복사) — 정본 lib/orch_names 와 같은 값 (R375 1c068c37)
    class _orch_names:
        @staticmethod
        def state_db_filename():
            return "orca.db"
        @staticmethod
        def state_db_path(root):
            from pathlib import Path as _P
            return _P(root) / ".claude" / "state" / _orch_names.state_db_filename()

# project memory dir 자동 감지
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
PROJECT_NAME = PROJECT_ROOT.name  # "orchestration_v1"
# Claude Code 의 project memory 경로 — C:--pjt-orchestration-v1 형식
# Claude Code project memory 경로 자동 검색 — `_` ↔ `-` 변환
def _candidate_memory_dirs():
    # `orchestration_v1` -> `orchestration-v1` 변환 (Claude Code 의 path -> dir 정규화)
    proj_normalized = PROJECT_NAME.replace("_", "-")
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    import claude_env
    for base in (d / "projects" for d in claude_env.config_dirs()):
        for sub in (base.iterdir() if base.exists() else []):
            if sub.is_dir() and proj_normalized in sub.name:
                mem = sub / "memory"
                if mem.exists():
                    yield mem

MEMORY_DIR_CANDIDATES = list(_candidate_memory_dirs()) or [
    Path.home() / ".claude" / "memory",
]


def find_memory_dir() -> Path:
    for d in MEMORY_DIR_CANDIDATES:
        if d.exists():
            return d
    return None


def parse_frontmatter(content: str) -> dict:
    """YAML frontmatter 추출."""
    m = re.match(r"^---\n(.*?)\n---\n", content, re.DOTALL)
    if not m:
        return {}
    fm = {}
    for line in m.group(1).split("\n"):
        if ":" in line:
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm


def extract_keywords(message: str) -> set:
    """사용자 메시지 -> 핵심 키워드 추출."""
    # 한글 2글자+, 영어 3글자+ 단어 추출
    words = set()
    words.update(re.findall(r"[가-힣]{2,}", message))
    words.update(w.lower() for w in re.findall(r"[a-zA-Z]{3,}", message))
    return words


def score_memory(mem_content: str, keywords: set) -> int:
    """memory 내용 vs 키워드 매칭 점수."""
    fm = parse_frontmatter(mem_content)
    desc = fm.get("description", "") + " " + fm.get("name", "")
    desc_lower = desc.lower()
    score = 0
    for kw in keywords:
        if kw.lower() in desc_lower:
            score += 3  # description 매칭은 더 가중
        elif kw.lower() in mem_content.lower():
            score += 1
    return score


def _validity_tools(mem_dir: Path, texts: dict = None):
    """(판정 함수, 이름→frontmatter 조회) — 공통 정본을 못 읽으면 종전처럼 superseded_by 만 보고 표시 (조용한 무시 X).
    texts 를 주면 읽은 본문을 {경로: 본문} 으로 채운다 (R375 훅 I/O R2: _recall_long_term 이 같은 파일을 다시 읽지 않게)."""
    names = {}
    for p in mem_dir.glob("*.md"):
        try:
            body = p.read_text(encoding="utf-8")
            f = parse_frontmatter(body)
        except Exception:
            continue
        if texts is not None:
            texts[p] = body
        names.setdefault(p.stem, f)
        if f.get("name"):
            names.setdefault(f["name"], f)
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        from common import memory_validity
        return memory_validity, names.get
    except Exception:  # noqa: BLE001
        def _legacy(fm, lookup=None):
            sup = fm.get("superseded_by")
            return {"label": ("[대체됨 %s → %s] " % (fm.get("valid_until", "?"), sup)) if sup else "", "lower_rank": bool(sup)}
        return _legacy, names.get


def _recall_long_term(keywords: set, top_n: int) -> list:
    """장기 = ~/.claude/projects/<proj>/memory/feedback_*.md"""
    first = find_memory_dir()
    if first is None:
        return []
    # 계정 폴더가 나뉘어 있으면 둘 다 읽음 — 같은 이름은 지금 계정 것 우선 (첫 폴더 = 지금 계정)
    files, tools, texts = {}, {}, {}
    for d in [first] + [d for d in MEMORY_DIR_CANDIDATES if first in MEMORY_DIR_CANDIDATES and d != first and d.exists()]:
        tools[d] = _validity_tools(d, texts)
        for mf in d.glob("feedback_*.md"):
            files.setdefault(mf.name, mf)
    matches = []
    for mf in files.values():
        validity, lookup = tools[mf.parent]
        content = texts.get(mf)
        if content is None:          # 판정용 읽기에서 실패한 파일 = 종전처럼 여기서 다시 시도
            try:
                content = mf.read_text(encoding="utf-8")
            except Exception:
                continue
        score = score_memory(content, keywords)
        if score > 0:
            fm = parse_frontmatter(content)
            desc = fm.get("description", "")[:200]
            # 2026-12-02 시간 유효성 · 65차: 날짜 경계(미래 = 대체 예정)·대체 체인·만료를 공통 정본(common.memory_validity)으로 판정
            v = validity(fm, lookup=lookup)
            if v["label"]:
                desc = v["label"] + desc
            if v["lower_rank"]:   # 대체됨·만료 = 이력 표시 + 순위 낮춤 (현재 사실로 주입 X)
                score = max(1, score // 3)
            matches.append({
                "tier": "long",
                "file": mf.name,
                "name": fm.get("name", mf.stem),
                "description": desc,
                "score": score,
            })
    matches.sort(key=lambda x: -x["score"])
    return matches[:top_n]


def _recall_short_term(keywords: set) -> list:
    """단기 = .claude/context-cache/session-snapshot.md"""
    snap = PROJECT_ROOT / ".claude" / "context-cache" / "session-snapshot.md"
    if not snap.exists():
        return []
    try:
        content = snap.read_text(encoding="utf-8")
    except Exception:
        return []
    score = sum(1 for kw in keywords if kw.lower() in content.lower())
    if score == 0:
        return []
    # 키워드 매칭 라인 추출 (top 2)
    lines = [l for l in content.split("\n") if any(kw.lower() in l.lower() for kw in keywords)]
    return [{
        "tier": "short",
        "file": "session-snapshot.md",
        "name": "현재 세션 스냅샷",
        "description": " - ".join(lines[:2])[:200],
        "score": score,
    }]


def _recall_mid_term(keywords: set, top_n: int = 2) -> list:
    """중기 = orca.db decisions table (최근 7일)"""
    import sqlite3
    from datetime import datetime, timedelta
    db = _orch_names.state_db_path(PROJECT_ROOT)
    if not db.exists():
        return []
    try:
        conn = sqlite3.connect(str(db))
        cutoff = (datetime.utcnow() - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
        like_clause = " OR ".join(["user_msg LIKE ?" for _ in keywords])
        if not like_clause:
            return []
        params = [f"%{kw}%" for kw in list(keywords)[:5]] + [cutoff]
        cur = conn.execute(
            f"SELECT user_msg, ai_classified, ts FROM decisions WHERE ({like_clause}) AND ts >= ? ORDER BY ts DESC LIMIT ?",
            params + [top_n],
        )
        results = []
        for row in cur.fetchall():
            msg, ai, ts = row
            results.append({
                "tier": "mid",
                "file": "orca.db decisions",
                "name": f"과거 결정 ({ts})",
                "description": f"[{ai}] {msg[:150]}",
                "score": 1,
            })
        conn.close()
        return results
    except Exception:
        return []


def recall(message: str, top_n: int = 3) -> list:
    """사용자 메시지 -> 3-tier memory recall.

    - 단기: session-snapshot (현재 세션)
    - 중기: orca.db decisions (최근 7일)
    - 장기: feedback memory (전체 학습 결과)
    """
    keywords = extract_keywords(message)
    if not keywords:
        return []
    all_matches = []
    all_matches.extend(_recall_short_term(keywords))
    all_matches.extend(_recall_mid_term(keywords))
    all_matches.extend(_recall_long_term(keywords, top_n))
    # tier 별로 최소 1개씩 보장, 합해서 top_n+2 까지
    return all_matches[: top_n + 2]


if __name__ == "__main__":
    if len(sys.argv) < 2:
        if not sys.stdin.isatty():
            msg = sys.stdin.read().strip()
        else:
            print("usage: recall-memory.py '<사용자 메시지>'")
            sys.exit(2)
    else:
        msg = " ".join(sys.argv[1:])
    results = recall(msg)
    print(json.dumps(results, ensure_ascii=False, indent=2))
