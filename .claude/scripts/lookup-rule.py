#!/usr/bin/env python3
"""lookup-rule.py — AI 가 룰/메모리/스크립트를 빠르게 검색
근거: CLAUDE.md 룰-메모리-스크립트 누적 -> grep 비효율. RAG/벡터 DB 활용.

사용:
  python lookup-rule.py "검증 후 보고"        # 의미 기반 검색
  python lookup-rule.py "거짓 보고" --top 5    # top-K
  python lookup-rule.py --rebuild              # 인덱스 재구성
  python lookup-rule.py --status               # 인덱스 상태
  python lookup-rule.py "독립 작업 계속" --clauses   # 본문 안 조항까지 검색 (기본 꺼짐)

전략 (자동 선택):
  1차 (의존성 0): frontmatter + 본문 TF 점수화 (Python 내장)
  2차 (chromadb 설치 시): 벡터 DB 의미 검색 (자동 전환)

인덱싱 대상:
  - .claude/rules/*.md
  - ~/.claude/projects/<proj>/memory/*.md
  - .claude/scripts/*.{py,sh} (frontmatter / 첫 docstring)
  - CLAUDE.md § 7 금지 항목
"""
import sys
try:  # 한글 콘솔(cp949) 에서 비 cp949 문자 출력 시 UnicodeEncodeError 로 죽던 것 — 출력을 UTF-8 로 고정 (2026-11-18 R277)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass
import os
import io
import json
import re
import math
from pathlib import Path
from collections import Counter

# UTF-8 stdout (Windows) — 직접 실행할 때만 (훅이 불러 쓸 때 호출한 쪽의 출력 통로를 바꾸지 않게)
if __name__ == "__main__" and hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

PROJECT_ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd())).resolve()
INDEX_DIR = PROJECT_ROOT / ".claude" / "state" / "rule-index"
INDEX_JSON = INDEX_DIR / "rules.json"
CHROMA_DIR = INDEX_DIR / "chroma"
# 8f39808f (2026-12-17): 조항 색인 — rules.json 의 항목 형식은 그대로 두고(훅 recall 이 매 프롬프트 읽는 파일 · 잘린 문서에 truncated 표시만 추가)
#   본문 전체를 조항 묶음으로 나눈 것은 옆 파일에 둔다. 옆 파일이 없거나(옛 색인) 항목 본문 해시가 다르면 그 문서는 종전처럼 앞부분만으로 검색.
#   조항 검색은 기본 꺼짐 (종전 순위 그대로) · 켜기 = --clauses 또는 LOOKUP_CLAUSES=1.
#   꺼 둔 이유 (같은 날 실측): 본 적 있는 문항에서 원문 조항 문서가 5위 안에 든 것은 0/4 → 2/4 였지만, 이전 12문항에서 5위 안 12 → 11 로
#   한 문항이 밀렸다. 독립 문항으로 확인되기 전에는 기본 순위를 바꾸지 않는다 (증거 8f39808f_clause_index_20261217.md).
CLAUSES_NAME = "rules-clauses.json"
CLAUSES_VERSION = 1
CLAUSE_TYPES = ("rule", "memory")   # 조항으로 나누는 것은 글 문서만 — 훅·스크립트는 코드 (잘림 표시는 붙음)
HEAD_CHARS = 600          # 색인 본문(앞부분) 길이 = 조항 묶음 최대 길이 (두 점수의 길이 보정 조건을 같게)

# === 인덱싱 대상 디렉토리 ===
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
import claude_env  # noqa: E402

TARGETS = [
    ("rule", PROJECT_ROOT / ".claude" / "rules", "*.md"),
    ("rule", PROJECT_ROOT / ".claude" / "rules-ref", "*.md"),   # R310 규칙 전문 (자동 로딩 밖)
    # 11c50bb8·a69ed4f8: 이 프로젝트의 기억만 (종전 "**/memory" 는 같은 PC 의 다른 프로젝트 기억까지 색인해 섞였다 · 문서의 <proj> 계약과 일치)
    *(("memory", d / "projects", re.sub(r"[^a-zA-Z0-9]", "-", str(PROJECT_ROOT)) + "/memory/*.md") for d in claude_env.config_dirs()),
    ("script", PROJECT_ROOT / ".claude" / "scripts", "*.py"),
    ("script", PROJECT_ROOT / ".claude" / "scripts", "*.sh"),
    ("hook", PROJECT_ROOT / ".claude" / "hooks", "*.sh"),
]

CLAUDE_MD = PROJECT_ROOT / "CLAUDE.md"


def extract_frontmatter(text: str) -> dict:
    """파일 첫 frontmatter (--- 사이) 추출."""
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    if not m:
        return {}
    fm = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            fm[k.strip()] = v.strip()
    return fm


_VALIDITY_NAMES: dict = {}


def _memory_validity(fm: dict, base: Path) -> dict:
    """메모리 시간 유효성 (공통 정본) — 같은 메모리 폴더(프로젝트별)의 이름→frontmatter 조회로 대체 체인 추적."""
    key = str(base)
    if key not in _VALIDITY_NAMES:
        names = {}
        for p in base.glob("*.md"):
            try:
                f = extract_frontmatter(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            names.setdefault(p.stem, f)
            if f.get("name"):
                names.setdefault(f["name"], f)
        _VALIDITY_NAMES[key] = names
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        from common import memory_validity
        return memory_validity(fm, lookup=_VALIDITY_NAMES[key].get)
    except Exception:  # noqa: BLE001 — 정본을 못 읽으면 종전 표시 (조용한 무시 X)
        sup = (fm.get("superseded_by") or "").strip()
        return {"state": "superseded" if sup else "current", "chain": [sup], "lower_rank": bool(sup),
                "label": ("[대체됨 %s → %s] " % ((fm.get("valid_until") or "?").strip(), sup)) if sup else ""}


def extract_doc(text: str, lang: str) -> str:
    """script 의 첫 docstring/주석 블록 추출."""
    if lang == "py":
        m = re.search(r'"""(.+?)"""', text, re.DOTALL)
        if m:
            return m.group(1).strip()[:500]
    elif lang == "sh":
        # 첫 # comment 블록
        lines = []
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("#!"):
                continue
            if s.startswith("#"):
                lines.append(s.lstrip("#").strip())
            elif lines:
                break
            elif s:
                break
        return "\n".join(lines)[:500]
    return ""


_HEADING_RE = re.compile(r"^#{1,6}\s+\S")
_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\S")


def split_clauses(text: str, limit: int = HEAD_CHARS) -> list:
    """문서 본문 → 조항 묶음 목록 (빠지는 글자 없음). 제목(#)에서 절을 나누고, 절 안에서는 문단·목록 항목·표 행 단위로 끊어
    limit 글자까지 이어 붙인다. 각 묶음 앞에 그 절의 제목을 붙인다. 한 단위가 limit 보다 길면 그 단위만 길이로 자른다.
    코드 블록(```) 안의 # 은 제목으로 보지 않는다."""
    out, heading, buf, size, fence, unit = [], "", [], 0, False, []

    def flush():
        nonlocal buf, size
        body = "\n".join(buf).strip()
        if body:
            out.append(("%s\n%s" % (heading, body)) if heading else body)
        buf, size = [], 0

    def end_unit():
        nonlocal unit, size
        text_unit, lines, unit = "\n".join(unit), unit, []
        for piece in ([text_unit] if len(text_unit) <= limit else lines):      # 긴 단위(코드 블록 등)는 줄 경계에서 먼저 나눔
            for k in range(0, len(piece), limit):
                part = piece[k:k + limit]
                if buf and size + len(part) > limit:
                    flush()
                buf.append(part)
                size += len(part) + 1

    for line in text.splitlines():
        st = line.strip()
        if st.startswith("```"):
            fence = not fence
            unit.append(line.rstrip())
        elif fence:
            unit.append(line.rstrip())
        elif _HEADING_RE.match(st):
            end_unit()
            flush()
            heading = st.lstrip("#").strip()
        elif not st:
            end_unit()
        else:
            if _ITEM_RE.match(line) or st.startswith("|"):      # 목록 항목·표 행 = 새 단위
                end_unit()
            unit.append(line.rstrip())
    end_unit()
    flush()
    return out


def _body_sha(body: str) -> str:
    import hashlib
    return hashlib.sha1((body or "").encode("utf-8")).hexdigest()


def _clause_key(item: dict) -> str:
    return "%s|%s|%s" % (item.get("type"), item.get("id"), item.get("path"))


def extract_claude_md_rules() -> list:
    """CLAUDE.md § 7 금지 항목 추출."""
    if not CLAUDE_MD.exists():
        return []
    text = CLAUDE_MD.read_text(encoding="utf-8")
    # § 7. 금지 사항 ~ ---
    m = re.search(r"## 7\. 금지 사항\s*\n(.+?)\n---", text, re.DOTALL)
    if not m:
        return []
    body = m.group(1)
    items = []
    for num, content in re.findall(r"^(\d+)\.\s+(.+?)(?=\n\d+\.\s|\Z)", body, re.DOTALL | re.MULTILINE):
        # 첫 줄 (제목)
        first_line = content.strip().split("\n")[0]
        full = content.strip()
        items.append({
            "type": "claude_md",
            "id": f"§7-{num}",
            "title": first_line[:80],
            "body": full[:HEAD_CHARS],
            "path": "CLAUDE.md",
            **({"truncated": True} if len(full) > HEAD_CHARS else {}),
        })
    return items


def build_index(clauses: dict = None) -> list:
    """전체 인덱싱 -> list of {type, id, title, body, path, keywords}
    clauses 를 주면 앞부분만 색인된(잘린) 규칙·기억 문서의 본문 전체를 조항 묶음으로 나눠 거기에 채운다 (항목 형식은 그대로)."""
    index = []

    for entry_type, base, pattern in TARGETS:
        if not base.exists():
            continue
        for p in base.glob(pattern):
            if not p.is_file():
                continue
            try:
                text = p.read_text(encoding="utf-8")
            except Exception:
                continue

            fm = extract_frontmatter(text)
            stale, full = False, None
            title = fm.get("name") or p.stem
            desc = fm.get("description", "")

            if entry_type == "script":
                lang = "py" if p.suffix == ".py" else "sh"
                doc = extract_doc(text, lang)
                body = (desc + " " + doc).strip() or text[:500]
            else:
                # rule / memory — 본문 첫 500자 (frontmatter 후)
                content_after_fm = re.sub(r"^---.+?---\s*", "", text, count=1, flags=re.DOTALL)
                body = (desc + " " + content_after_fm[:HEAD_CHARS]).strip()
                if len(content_after_fm) > HEAD_CHARS:          # 앞부분만 색인됨 → 표시하고, 전체는 조항 묶음으로 (8f39808f)
                    full = content_after_fm
                # 2026-12-02 시간 유효성 (Graphiti 원칙): 대체된 사실은 지우지 않고 이력으로 남기되 현재 사실로 오인되지 않게 표시
                #   65차: 날짜 경계·대체 체인·만료 = 공통 정본 common.memory_validity (recall-memory 와 같은 판정)
                if entry_type == "memory":
                    v = _memory_validity(fm, p.parent)
                    if v["state"] == "superseded":
                        title = v["label"] + title
                        body = "[과거 사실 · 현재는 %s 참조] %s" % (v["chain"][-1], body)
                    elif v["label"]:
                        title = v["label"] + title
                    stale = bool(v.get("lower_rank"))

            index.append({
                "type": entry_type,
                "id": p.stem,
                "title": title,
                "body": body,
                "path": str(p.relative_to(PROJECT_ROOT) if PROJECT_ROOT in p.parents else p),
                **({"stale": True} if stale else {}),
                **({"truncated": True} if full is not None else {}),
            })
            if clauses is not None and full is not None and entry_type in CLAUSE_TYPES:
                clauses[_clause_key(index[-1])] = {"body_sha": _body_sha(body), "chunks": split_clauses(full)}

    # CLAUDE.md § 7 룰
    index.extend(extract_claude_md_rules())

    return index


# === 검색 (1차: TF 기반) ===
def tokenize(text: str) -> list:
    """간단 토큰화 (한글-영문 단어)."""
    text = text.lower()
    # 한글-영문-숫자 단어
    tokens = re.findall(r"[가-힣]+|[a-z][a-z0-9]+", text)
    return tokens


def _grams(text: str) -> list:
    """검색 단위 — 한글은 2글자씩(어미가 바뀌어도 어간이 걸림: «고쳤다더니» ↔ «고쳤다»), 영문·숫자는 낱말."""
    out = []
    for w in tokenize(text):
        out += [w[i:i + 2] for i in range(len(w) - 1)] or [w] if "가" <= w[0] <= "힣" else [w]
    return out


def rank(query: str, index: list, k1: float = 1.2, b: float = 0.75) -> list:
    """BM25 점수 [(점수, 항목)] — 흔한 조각은 낮게, 드문 조각은 높게 · 제목·파일 이름은 3배.
    2026-12-11 실측(같은 색인): 낱말 빈도 합산은 한국어 질문 24개 중 3위 안 5개 → 12개 · 질의당 70ms → 수 ms (모델 사용 안 함)."""
    import math
    qs = set(_grams(query))
    if not qs or not index:
        return []
    heads = [("%s %s" % (it.get("title", ""), it.get("id", ""))).lower() for it in index]
    bodies = [(it.get("body") or "").lower() for it in index]
    lens = [len(h) * 3 + len(x) for h, x in zip(heads, bodies)]
    avg = sum(lens) / len(lens) or 1.0
    tf = {g: [h.count(g) * 3 + x.count(g) for h, x in zip(heads, bodies)] for g in qs}
    n = len(index)
    idf = {g: math.log(1 + (n - d + 0.5) / (d + 0.5)) for g, col in tf.items() for d in [sum(1 for v in col if v)]}
    out = []
    for i, it in enumerate(index):
        norm = k1 * (1 - b + b * lens[i] / avg)
        out.append((sum(idf[g] * tf[g][i] * (k1 + 1) / (tf[g][i] + norm) for g in qs if tf[g][i]), it))
    return out


RECALL_MIN_SCORE, RECALL_MIN_HITS = 12.0, 3     # 12-11 실측: 잡담 16개(«계속해줘»·«push는» 등)는 모두 아래 · 정답 있는 질문은 대부분 위


def recall(query: str, limit: int = 2) -> list:
    """프롬프트 훅용: 지금 질문과 실제로 관련 있는 규칙·기억만 [(제목, 첫 부분)] — 색인이 없으면 빈 목록(훅에서 만들지 않음) · 기준 미달이면 아무것도 안 붙임."""
    try:
        index = [i for i in json.loads(INDEX_JSON.read_text(encoding="utf-8")) if i.get("type") in ("rule", "memory") and not i.get("stale")]
    except (OSError, ValueError):
        return []
    gs, out, seen = set(_grams(query[:400])), [], set()
    for sc, it in sorted(rank(query[:400], index), key=lambda x: -x[0])[:limit * 3]:
        text = ("%s %s %s" % (it.get("title", ""), it.get("id", ""), it.get("body") or "")).lower()
        if sc < RECALL_MIN_SCORE or sum(g in text for g in gs) < RECALL_MIN_HITS or it.get("id") in seen:
            continue
        seen.add(it.get("id"))
        out.append((str(it.get("id")), " ".join((it.get("body") or it.get("title") or "").split())[:160]))
    return out[:limit]


def _log_search(query: str, hit_count: int, top: int):
    """Phase 1-4 (2026-10-19): 검색 적중률 측정용 구조화 로그.
    포맷: ISO_TS | [search|hit|miss] | query... | hit=N | top=K
    learning-report.py 가 최근 500 줄 분석하여 적중률 계산."""
    try:
        from datetime import datetime as _dt
        log_dir = PROJECT_ROOT / ".claude" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        log = log_dir / "lookup-rule.log"
        now = _dt.now().strftime("%Y-%m-%dT%H:%M:%S")
        tag = "[hit]" if hit_count > 0 else "[miss]"
        query = " ".join(query.split())     # 기록 1건 = 2줄 (줄바꿈이 든 검색어가 줄 단위 집계를 어긋나게 하지 않게)
        q_short = (query[:60] + "...") if len(query) > 60 else query
        with open(log, "a", encoding="utf-8") as f:
            f.write(f"{now} | [search] | query='{q_short}' | top={top}\n")
            f.write(f"{now} | {tag} | query='{q_short}' | hits={hit_count} | top={top}\n")
    except Exception:
        pass  # 로그 실패는 검색 결과에 영향 X


_EMB_MODEL = os.environ.get("LOOKUP_EMB_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
LAST_MODE = {"mode": "tf"}


def _memory_tight() -> bool:
    """재정렬 모델(약 0.5GB)을 올려도 되나 — commit 85%↑ 면 종전 키워드 검색만 (16GB 메모리 관리)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
        import repair_sandbox as _sb
        cm = _sb.commit_memory() or {}
        return bool(cm.get("measured")) and (cm.get("percent") or 0) >= float(os.environ.get("LOOKUP_RERANK_MAX_PCT", "85"))
    except Exception:  # noqa: BLE001
        return False


def _encoder():
    """이미 내려받은 다국어 임베딩 모델만 사용 (local_files_only · 다운로드 X) — 없으면 None."""
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(_EMB_MODEL, local_files_only=True)


def _hybrid_rerank(query: str, results: list, k: int = 30, encoder=None) -> list:
    """2026-12-02 사용자 지시 «필요한 기술 반영» — 하이브리드 검색: 키워드(TF) 상위 k 후보를 의미(임베딩) 순위와 RRF 로 융합.
    후보 임베딩은 내용 해시 캐시(INDEX_DIR/emb-cache.json) · 실패·메모리 부족·LOOKUP_RERANK=0 = 종전 TF 순위 그대로 (LAST_MODE 기록)."""
    import hashlib
    # 기본 = 종전 키워드 검색 (실측: 이 PC 에서 모델 첫 로드 70초·이후 15초 → 10~15초 시간 제한으로 부르는 감사 스크립트가 깨짐) ·
    #   켜기 = --hybrid 또는 LOOKUP_RERANK=1 (수동 질의·정밀 검색용)
    if os.environ.get("LOOKUP_RERANK") != "1" or len(results) < 2:
        LAST_MODE["mode"] = "tf"
        return results
    if encoder is None and _memory_tight():
        LAST_MODE["mode"] = "tf (메모리 85%↑ · 재정렬 생략)"
        return results
    try:
        enc = encoder or _encoder()
    except Exception as e:  # noqa: BLE001 — 모델 없음·로드 실패 = 종전 동작
        LAST_MODE["mode"] = "tf (임베딩 모델 없음: %s)" % type(e).__name__
        return results
    cand = results[:k]
    cache_p = INDEX_DIR / "emb-cache.json"
    try:
        cache = json.loads(cache_p.read_text(encoding="utf-8")) if cache_p.exists() else {}
    except (OSError, ValueError):
        cache = {}
    texts = [(it.get("title", "") + " " + it.get("body", ""))[:500] for _, it in cand]
    # 65차 캐시 무효화: 키 = 모델 이름 + 내용 해시 (모델이 바뀌면 옛 벡터 재사용 X · 내용이 바뀌면 새 키) ·
    #   크기 상한(LOOKUP_EMB_CACHE_MAX · 기본 4000) — 이번에 쓴 키를 뒤로 옮기고 오래 안 쓴 것부터 제거
    model_id = getattr(enc, "model_id", None) or _EMB_MODEL
    keys = [hashlib.sha1((model_id + "|" + t).encode("utf-8")).hexdigest() for t in texts]
    miss = [i for i, kk in enumerate(keys) if kk not in cache]
    if miss:
        vecs = enc.encode([texts[i] for i in miss], normalize_embeddings=True)
        for i, v in zip(miss, vecs):
            cache[keys[i]] = [round(float(x), 5) for x in v]
    try:
        cap = max(len(keys), int(os.environ.get("LOOKUP_EMB_CACHE_MAX", "4000")))
    except ValueError:
        cap = max(len(keys), 4000)
    used = {kk: cache[kk] for kk in keys}
    rest = [(kk, vv) for kk, vv in cache.items() if kk not in used]
    pruned = dict(rest[max(0, len(rest) - (cap - len(used))):] if cap > len(used) else [])
    pruned.update(used)
    if miss or len(pruned) != len(cache):
        try:
            INDEX_DIR.mkdir(parents=True, exist_ok=True)
            cache_p.write_text(json.dumps(pruned), encoding="utf-8")
        except OSError:
            pass
    cache = pruned
    q = enc.encode([query], normalize_embeddings=True)[0]
    sims = [sum(float(a) * float(b) for a, b in zip(q, cache[kk])) for kk in keys]
    emb_rank = {i: r for r, i in enumerate(sorted(range(len(cand)), key=lambda i: -sims[i]))}
    fused = sorted(range(len(cand)), key=lambda i: -(1.0 / (60 + i) + 1.0 / (60 + emb_rank[i])))
    LAST_MODE["mode"] = "hybrid (TF + 임베딩 RRF · 후보 %d)" % len(cand)
    return [(round(1.0 / (60 + i) + 1.0 / (60 + emb_rank[i]), 5), cand[i][1]) for i in fused] + results[k:]


def _load_clauses() -> dict:
    """조항 묶음 옆 파일 — 꺼짐(기본 · LOOKUP_CLAUSES=1 일 때만 켬)·없음·깨짐·다른 판 = 빈 값 (종전 검색 그대로)."""
    if os.environ.get("LOOKUP_CLAUSES") != "1":
        return {}
    return _read_clauses()


def _read_clauses() -> dict:
    try:
        data = json.loads((INDEX_DIR / CLAUSES_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    docs = data.get("docs") if isinstance(data, dict) and data.get("version") == CLAUSES_VERSION else None
    return docs if isinstance(docs, dict) else {}


def _clause_scores(query: str, index: list, docs: dict, k1: float = 1.2, b: float = 0.75) -> dict:
    """조항 묶음 점수 → 문서 위치별 (가장 높은 조항 점수, 그 조항 글). rank 와 같은 BM25 식·같은 평균 길이를 쓰되
    ① 조각이 드문 정도(idf)는 본문 전체 기준 문서 수로 센다 (앞부분에 없던 낱말이 «아주 드문 낱말» 로 과대평가되지 않게)
    ② 평균보다 짧은 묶음은 평균 길이로 본다 (짧게 끊긴 조항이 길이 보정만으로 위로 가지 않게).
    항목 본문 해시가 옆 파일과 다르면(따로 갱신된 색인) 그 문서는 뺀다."""
    qs = set(_grams(query))
    chunks = {}
    for i, it in enumerate(index):
        ent = docs.get(_clause_key(it))
        if isinstance(ent, dict) and ent.get("body_sha") == _body_sha(it.get("body") or ""):
            cs = [c for c in ent.get("chunks") or [] if isinstance(c, str) and c]
            if cs:
                chunks[i] = cs
    if not qs or not chunks:
        return {}
    heads = [("%s %s" % (it.get("title", ""), it.get("id", ""))).lower() for it in index]
    bodies = [(it.get("body") or "").lower() for it in index]
    avg = sum(len(h) * 3 + len(x) for h, x in zip(heads, bodies)) / len(index) or 1.0
    low = {i: [c.lower() for c in cs] for i, cs in chunks.items()}
    n, idf = len(index), {}
    for g in qs:
        d = sum(1 for i in range(n) if g in heads[i] or g in bodies[i] or any(g in c for c in low.get(i, ())))
        idf[g] = math.log(1 + (n - d + 0.5) / (d + 0.5))
    best = {}
    for i, cs in low.items():
        htf = {g: heads[i].count(g) * 3 for g in qs}
        for raw, c in zip(chunks[i], cs):
            norm = k1 * (1 - b + b * max(len(heads[i]) * 3 + len(c), avg) / avg)
            sc = 0.0
            for g in qs:
                tf = htf[g] + c.count(g)
                if tf:
                    sc += idf[g] * tf * (k1 + 1) / (tf + norm)
            if sc > best.get(i, (0.0, ""))[0]:
                best[i] = (sc, raw)
    return best


def search(query: str, top: int = 8) -> list:
    """Top-K 결과 — 키워드(TF) 후보 → 하이브리드 재정렬(가능하면)."""
    if not INDEX_JSON.exists():
        rebuild()
    index = json.loads(INDEX_JSON.read_text(encoding="utf-8"))
    # 65차 holdout 실측: ① 대체됨·만료가 1위 («default Opus» → 옛 Opus 5 기록) → recall 과 같은 기준으로 점수 1/3
    #   ② top5 80칸 중 42칸이 다른 프로젝트 메모리 폴더의 같은 내용 사본 → (종류·id·본문 해시) 같은 항목은 하나만 (내용 다르면 유지)
    import hashlib
    # 8f39808f: (켰을 때만) 앞부분만 색인된 문서는 조항 묶음 점수도 보고 높은 쪽을 문서 점수로 (결과는 문서 단위 · 맞은 조항은 항목 사본의 clause 에)
    ranked = rank(query, index)
    docs = _load_clauses()
    if docs and ranked:
        for i, (csc, text) in _clause_scores(query, index, docs).items():
            if csc > ranked[i][0]:
                ranked[i] = (csc, dict(ranked[i][1], clause=text))
    results = [((sc / 3.0) if item.get("stale") else sc, item) for sc, item in ranked]
    results = [r for r in results if r[0] > 0]
    results.sort(key=lambda x: -x[0])
    seen, uniq = set(), []
    for sc, it in results:
        k = (it.get("type"), it.get("id"), hashlib.sha1((it.get("body") or "").encode("utf-8")).hexdigest())
        if k not in seen:
            seen.add(k)
            uniq.append((sc, it))
    results = uniq
    results = _hybrid_rerank(query, results)
    top_results = results[:top]
    _log_search(query, len(top_results), top)
    return top_results


# === 인덱스 재구성 ===
def rebuild():
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    clauses = {}
    idx = build_index(clauses)
    INDEX_JSON.write_text(json.dumps(idx, ensure_ascii=False, indent=1), encoding="utf-8")
    # 조항 묶음은 옆 파일에 (임시 파일 → 교체). 못 쓰면 옛 옆 파일이 남아도 본문 해시가 달라진 문서는 검색 때 빠진다.
    side = INDEX_DIR / CLAUSES_NAME
    try:
        tmp = side.with_name(side.name + ".tmp")
        tmp.write_text(json.dumps({"version": CLAUSES_VERSION, "docs": clauses}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, side)
    except OSError as e:
        print("[WARN] 조항 색인 저장 실패 (%s) — 앞부분 색인만으로 검색" % type(e).__name__, file=sys.stderr)
    return len(idx)


def status():
    if not INDEX_JSON.exists():
        print("[NO INDEX] --rebuild 먼저 실행")
        return
    idx = json.loads(INDEX_JSON.read_text(encoding="utf-8"))
    by_type = Counter(item["type"] for item in idx)
    print(f"[INDEX] {len(idx)} entries")
    docs = _read_clauses()
    cut = [i for i in idx if i.get("truncated")]
    have = [i for i in cut if isinstance(docs.get(_clause_key(i)), dict) and docs[_clause_key(i)].get("body_sha") == _body_sha(i.get("body") or "")]
    if cut or docs:
        print(f"  앞부분만 색인(잘림) {len(cut)} · 그중 조항 색인 있음 {len(have)} · 조항 검색 {'켜짐' if os.environ.get('LOOKUP_CLAUSES') == '1' else '꺼짐 (--clauses 로 켬)'}")
    elif any(i.get("type") in ("rule", "memory") for i in idx):
        print("  잘림 표시 없음 (옛 형식 색인 — 앞부분만으로 검색 · --rebuild 하면 조항 색인 생성)")
    for t, c in by_type.most_common():
        print(f"  {t:10} {c}")
    print(f"  file: {INDEX_JSON}")


def main():
    args = sys.argv[1:]
    if "--hybrid" in args:                       # 2026-12-02: 하이브리드(TF + 임베딩 RRF) 켜기
        args = [a for a in args if a != "--hybrid"]
        os.environ["LOOKUP_RERANK"] = "1"
    if "--clauses" in args:                      # 2026-12-17 8f39808f: 조항 검색 켜기 (기본 꺼짐)
        args = [a for a in args if a != "--clauses"]
        os.environ["LOOKUP_CLAUSES"] = "1"

    if not args or args[0] == "--help":
        print(__doc__)
        return

    if args[0] == "--rebuild":
        n = rebuild()
        print(f"[OK] {n} entries indexed -> {INDEX_JSON}")
        return

    if args[0] == "--status":
        status()
        return

    # 검색
    query = args[0]
    top = 8
    if "--top" in args:
        i = args.index("--top")
        top = int(args[i + 1])

    results = search(query, top)
    if not results:
        print(f"[no match] '{query}' — 다른 키워드 시도")
        return

    print(f"[QUERY] {query} -> {len(results)} 결과:\n")   # 형식 고정 (adaptive-audit·integrated-audit 가 이 줄을 해석)
    print(f"[MODE] {LAST_MODE['mode']}", file=sys.stderr)
    for i, (sc, item) in enumerate(results, 1):
        type_label = f"[{item['type']}]"
        print(f"{i}. {type_label:10} {item['title']}  (score {sc:.1f})")
        if item.get("path"):
            print(f"   {item['path']}")
        # body 첫 줄
        body_first = item.get("body", "").strip().split("\n")[0][:100]
        if body_first:
            print(f"   {body_first}")
        if item.get("clause"):                       # 앞부분이 아니라 본문 안 조항이 맞은 경우
            print("   [조항] %s" % " ".join(item["clause"].split())[:160])
        elif item.get("truncated"):                  # 앞부분만 색인된 문서 — 위 줄은 문서의 일부
            print("   [잘림] 위는 문서 앞부분만 — 전체는 파일 참조")
        print()


if __name__ == "__main__":
    main()
