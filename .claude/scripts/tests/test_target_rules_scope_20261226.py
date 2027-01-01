"""R1149 항목 4 — 키트 전용 규칙(frontmatter `scope: kit`)은 대상으로 전파하지 않고, 이미 깔린 키트 판 사본과
키트에서 지운 규칙 사본은 백업 후 정리한다 (대상이 고친 것·대상 고유 규칙·고정 목록은 보존).
격리: kit·대상 모두 tmp_path (비Git 배포 = KIT_MERGE_WORKTREE). 역검증: PROP_MERGE_PATH 로 옛 판을 불러 같은 시험을 돌린다."""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

_S = Path(__file__).resolve().parents[1]
_MERGE = Path(os.environ.get("PROP_MERGE_PATH") or _S / "merge-to-target.py")

COMMON = "# 공통 규칙\n- 완료는 증명한다\n"
KIT_ONLY = "---\nscope: kit\n---\n# 키트 전용\n- 원장 CLI 사용법\n"
KIT_ONLY_PATHS = '---\npaths:\n  - "**/*llm*"\nscope: kit\n---\n# 키트 LLM 인프라\n'
BROKEN = "---\nscope kit\n# 닫는 줄 없음\n"


def _load(path, name):
    if str(_S / "lib") not in sys.path:
        sys.path.insert(0, str(_S / "lib"))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def env(tmp_path, monkeypatch):
    m = _load(_MERGE, "merge_to_target_scope")
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    files = {
        ".claude/rules/common.md": COMMON,
        ".claude/rules/broken.md": BROKEN,
        ".claude/rules/gone.md": "# 곧 키트에서 지울 규칙\n",
        ".claude/rules/later-kit.md": "# 지금은 공통\n",
        ".claude/scripts/tool.py": "print('tool')\n",
    }
    for rel, txt in files.items():
        (kit / rel).parent.mkdir(parents=True, exist_ok=True)
        (kit / rel).write_text(txt, encoding="utf-8")
    tgt.mkdir()
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")
    monkeypatch.setattr(m, "TREES", [".claude/rules", ".claude/scripts"])
    monkeypatch.setattr(m, "three_way", lambda rel, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda rel, target: False)
    monkeypatch.setattr(m, "_propagation_ledger", lambda *a, **k: True)
    monkeypatch.setattr(m, "_reabsorb_candidates", lambda *a, **k: None)

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), *extra])
        return m.main()
    return m, kit, tgt, run


def _backups(tgt: Path, name: str):
    return [p for p in tgt.rglob(name) if "backups" in p.parts or "backup" in "/".join(p.parts).lower()
            and p != tgt / ".claude" / "rules" / name]


def test_scope_kit_rule_not_created_in_new_target(env):
    m, kit, tgt, run = env
    (kit / ".claude/rules/kit-only.md").write_text(KIT_ONLY, encoding="utf-8")
    (kit / ".claude/rules/kit-llm.md").write_text(KIT_ONLY_PATHS, encoding="utf-8")
    run("--apply")
    assert (tgt / ".claude/rules/common.md").read_text(encoding="utf-8") == COMMON
    assert not (tgt / ".claude/rules/kit-only.md").exists()
    assert not (tgt / ".claude/rules/kit-llm.md").exists()


def test_unparsable_frontmatter_is_propagated_as_common(env):
    m, kit, tgt, run = env
    run("--apply")
    assert (tgt / ".claude/rules/broken.md").read_text(encoding="utf-8") == BROKEN


def test_reclassified_kit_copy_removed_with_backup(env):
    m, kit, tgt, run = env
    run("--apply")
    old = (tgt / ".claude/rules/later-kit.md").read_bytes()
    (kit / ".claude/rules/later-kit.md").write_text("---\nscope: kit\n---\n# 이제 키트 전용\n", encoding="utf-8")
    run("--apply")
    assert not (tgt / ".claude/rules/later-kit.md").exists()
    assert [p.read_bytes() for p in _backups(tgt, "later-kit.md")] == [old]


def test_target_modified_kit_only_copy_kept(env):
    m, kit, tgt, run = env
    run("--apply")
    mine = "# 대상이 고친 판\n"
    (tgt / ".claude/rules/later-kit.md").write_text(mine, encoding="utf-8")
    (kit / ".claude/rules/later-kit.md").write_text("---\nscope: kit\n---\n# 이제 키트 전용\n", encoding="utf-8")
    run("--apply")
    assert (tgt / ".claude/rules/later-kit.md").read_text(encoding="utf-8") == mine


def test_rule_deleted_in_kit_removed_from_target(env):
    m, kit, tgt, run = env
    run("--apply")
    assert (tgt / ".claude/rules/gone.md").exists()
    (kit / ".claude/rules/gone.md").unlink()
    run("--apply")
    assert not (tgt / ".claude/rules/gone.md").exists()


def test_target_own_rule_untouched(env):
    m, kit, tgt, run = env
    own = tgt / ".claude/rules/my-product-rule.md"
    own.parent.mkdir(parents=True)
    own.write_bytes("# 우리 제품 규칙\n".encode("utf-8"))
    run("--apply")
    (kit / ".claude/rules/gone.md").unlink()
    run("--apply")
    assert own.read_bytes() == "# 우리 제품 규칙\n".encode("utf-8")


def test_pinned_deleted_rule_kept(env):
    m, kit, tgt, run = env
    run("--apply")
    (tgt / ".claude/state").mkdir(parents=True, exist_ok=True)
    (tgt / ".claude/state/kit-merge-pin.txt").write_text(".claude/rules/gone.md\n", encoding="utf-8")
    (kit / ".claude/rules/gone.md").unlink()
    run("--apply")
    assert (tgt / ".claude/rules/gone.md").exists()


TPL = "# 대상 기본 지침\n- 제품 개발만 한다\n"
KIT_CLAUDE = "# 키트 설명\n" + "키트 인프라 설명 줄\n" * 50


def test_claude_md_new_target_gets_template(env):
    m, kit, tgt, run = env
    (kit / "CLAUDE.md").write_text(KIT_CLAUDE, encoding="utf-8")
    (kit / "setup/templates").mkdir(parents=True)
    (kit / "setup/templates/target-CLAUDE.md").write_text(TPL, encoding="utf-8")
    run("--apply")
    assert (tgt / "CLAUDE.md").read_text(encoding="utf-8") == TPL


def test_claude_md_old_kit_copy_replaced_custom_kept(env):
    m, kit, tgt, run = env
    (kit / "CLAUDE.md").write_text(KIT_CLAUDE, encoding="utf-8")
    run("--apply")                                              # 옛 전파: 키트 CLAUDE.md 사본이 깔림
    assert (tgt / "CLAUDE.md").read_text(encoding="utf-8") == KIT_CLAUDE
    (kit / "setup/templates").mkdir(parents=True)
    (kit / "setup/templates/target-CLAUDE.md").write_text(TPL, encoding="utf-8")
    run("--apply")
    assert (tgt / "CLAUDE.md").read_text(encoding="utf-8") == TPL
    mine = TPL + "## 우리 프로젝트\n- npm test\n"
    (tgt / "CLAUDE.md").write_text(mine, encoding="utf-8")
    run("--apply")
    assert (tgt / "CLAUDE.md").read_text(encoding="utf-8") == mine


def _always_loaded_for_target(kit: Path) -> dict:
    """대상이 매 세션 읽는 키트 몫 = 대상 CLAUDE.md 템플릿 + paths 없고 scope: kit 아닌 규칙 (Claude Code 는 paths 만 읽음)."""
    m = _load(_MERGE, "merge_to_target_budget")
    out = {"setup/templates/target-CLAUDE.md": len((kit / m.TARGET_CLAUDE_TEMPLATE).read_text(encoding="utf-8"))}
    for p in sorted((kit / ".claude" / "rules").glob("*.md")):
        b = p.read_bytes()
        rel = ".claude/rules/" + p.name
        t = b.decode("utf-8").replace("\r\n", "\n").lstrip("\ufeff")
        head = t.split("\n---", 1)[0] if t.startswith("---\n") else ""
        if m._is_kit_scope(rel, b) or "\npaths:" in "\n" + head[4:]:
            continue
        out[rel] = len(t)
    return out


def test_real_kit_target_always_loaded_budget():
    """R1149 항목 4: 대상이 항상 읽는 키트 몫 ≤ 14,000자 (요구 15,000 · 세션 규칙 주입 여유 1,000)."""
    got = _always_loaded_for_target(_S.parents[1])
    assert sum(got.values()) <= 14000, sorted(got.items(), key=lambda kv: -kv[1])


def test_real_kit_safety_core_kept_for_target():
    """안전장치 규칙은 대상에도 남는다: 승인 5 카테고리·/approve · 보이는 창 금지."""
    rules = _S.parents[1] / ".claude" / "rules"
    ag = (rules / "approval-gate-rules.md").read_text(encoding="utf-8")
    for w in ("data_loss", "security", "cost", "system", "irreversible", "/approve"):
        assert w in ag, w
    assert "scope: kit" not in ag.split("\n#", 1)[0]
    assert "ALLOW_VISIBLE_WINDOW" in (rules / "no-visible-windows.md").read_text(encoding="utf-8")


def test_standing_requirement_patterns_still_in_split_rules():
    """규칙 분할 뒤에도 상시 요구 검사 문구(verify_pattern)가 가리키는 규칙 파일에 남아 있다 (12-26 분할 직후 3건 누락 재발 방지).
    상시 요구 목록은 PC 별 상태 파일이라 없으면 건너뜀."""
    import json
    kit = _S.parents[1]
    p = kit / ".claude" / "state" / "standing-requirements.json"
    if not p.is_file():
        pytest.skip("상시 요구 목록 없음 (PC 별 상태)")
    d = json.loads(p.read_text(encoding="utf-8"))
    miss = []
    for k, v in d.items():
        t, pat = (v or {}).get("verify_target"), (v or {}).get("verify_pattern")
        if not t or not pat or not str(t).startswith(".claude/rules/") or v.get("status") != "ACTIVE":
            continue
        f = kit / t
        if not f.is_file() or pat not in f.read_text(encoding="utf-8"):   # 검사기와 같게 대소문자 구분
            miss.append((k, pat, t))
    assert not miss, miss


def test_removed_copies_listed_for_drift(env):
    """33차 #6: 전파가 지운 사본은 대상 .claude/state/kit-merge-removed.json 에 남는다 (DRIFT 가 승인된 삭제로 흡수)."""
    import json
    m, kit, tgt, run = env
    run("--apply")
    (kit / ".claude/rules/gone.md").unlink()
    run("--apply")
    got = json.loads((tgt / ".claude/state/kit-merge-removed.json").read_text(encoding="utf-8"))
    assert ".claude/rules/gone.md" in got


def test_indented_scope_key_is_not_kit_only(env):
    """33차 #14: 들여쓴 하위 키(meta: · scope: kit)는 최상위 scope 가 아니다 → 공통으로 전파."""
    m = env[0]
    assert m._is_kit_scope(".claude/rules/x.md", b"---\nmeta:\n  scope: kit\n---\n# x\n") is False
    assert m._is_kit_scope(".claude/rules/x.md", b"---\nscope: kit\n---\n# x\n") is True


def test_installed_template_copy_updated_when_template_revised(env, monkeypatch):
    """33차 #5: 설치로 받은 템플릿 판 CLAUDE.md(전파 기록 없음)는 템플릿 개정 때 교체된다 (대상이 고친 판은 계속 보존)."""
    import hashlib
    m, kit, tgt, run = env
    old_tpl = TPL
    (kit / "setup/templates").mkdir(parents=True)
    (kit / "setup/templates/target-CLAUDE.md").write_text(TPL + "## 개정\n", encoding="utf-8")
    (tgt / "CLAUDE.md").write_bytes(old_tpl.encode("utf-8"))                # 설치가 깐 옛 템플릿 판 (기록 없음 · 바이트 그대로)
    hist = {hashlib.md5(old_tpl.encode("utf-8")).hexdigest()}
    monkeypatch.setattr(m, "git_history_hashes", lambda rel: hist if rel == m.TARGET_CLAUDE_TEMPLATE else set())
    run("--apply")
    assert (tgt / "CLAUDE.md").read_text(encoding="utf-8") == TPL + "## 개정\n"


def test_only_kit_scope_rule_reports_kit_only_rc0(env, capsys):
    """33차 #15: --only 로 scope: kit 규칙을 지정하면 «키트 전용» · rc 0 (종전 «제외(캐시·백업 등)» · rc 1)."""
    m, kit, tgt, run = env
    (kit / ".claude/rules/kit-only.md").write_text(KIT_ONLY, encoding="utf-8")
    rc = run("--apply", "--only", ".claude/rules/kit-only.md")
    out = capsys.readouterr().out
    assert rc == 0 and "키트 전용" in out and not (tgt / ".claude/rules/kit-only.md").exists(), out[-600:]


SPLIT = {"execution-contract", "approval-gate-rules", "failure-mode", "operating-principles", "complete-output",
         "no-false-report", "verify-after-edit-mandatory", "d8-no-stubborn", "no-visible-windows"}   # 이번에 분할한 공통 규칙


def test_rule_section_refs_in_propagated_code_exist_in_common_rules():
    """33차 #7: 전파되는 훅·스크립트·플러그인이 가리키는 «<규칙> § <절>» 이 대상에 가는 공통 규칙에 실제로 있다
    (분할 뒤 절 번호가 어긋나 엉뚱한 절을 가리키던 것). scope: kit 규칙은 대상에 없으므로 제외."""
    import re
    import subprocess
    kit = _S.parents[1]
    m = _load(_MERGE, "merge_to_target_refs")
    out = subprocess.run(["git", "grep", "-ohE", r"[a-z0-9-]+(\.md)?[ ]*§[ ]*[0-9A-Za-z가-힣/]+", "--",
                          ".claude/hooks", ".claude/scripts", "plugins", "setup"], cwd=str(kit), capture_output=True,
                         text=True, encoding="utf-8").stdout
    miss = []
    for ref in sorted(set(out.split())) if False else sorted(set(out.splitlines())):
        name, sec = [x.strip() for x in ref.split("§", 1)]
        name = name.removesuffix(".md")
        p = kit / ".claude" / "rules" / (name + ".md")
        if not p.is_file() or "tests" in ref or name not in SPLIT:
            continue
        b = p.read_bytes()
        if m._is_kit_scope(".claude/rules/%s.md" % name, b):
            continue
        heads = [ln.lstrip("#").strip() for ln in b.decode("utf-8").splitlines() if ln.startswith("#")]
        ok = any(h.startswith(sec.split("·")[0].rstrip(".") + ".") or h.startswith(sec) or sec in h for h in heads) \
            or (sec.split("·")[0].isdigit() and re.search(r"(?m)^%s\. " % sec.split("·")[0], b.decode("utf-8")))
        if not ok:
            miss.append(ref)
    assert not miss, miss


def test_target_modified_kit_only_copy_handed_to_target(env):
    """33차 #13: 대상이 고친 키트 전용 사본은 보존 + 전파 기록에서 빠져 대상 소유 (대상 훅이 «키트 파일» 로 막지 않음)."""
    import json
    m, kit, tgt, run = env
    run("--apply")
    (tgt / ".claude/rules/later-kit.md").write_text("# 대상이 고친 판\n", encoding="utf-8")
    (kit / ".claude/rules/later-kit.md").write_text("---\nscope: kit\n---\n# 이제 키트 전용\n", encoding="utf-8")
    run("--apply")
    man = json.loads((tgt / ".claude/state/kit-merge-manifest.json").read_text(encoding="utf-8"))
    assert ".claude/rules/later-kit.md" not in man


_DEDUPE = Path(os.environ.get("DEDUPE_RULE_PATH") or _S / "dedupe-rule.py")


def _dedupe_apply(tmp_path, files):
    rules = tmp_path / ".claude" / "rules"
    rules.mkdir(parents=True)
    for name, txt in files.items():
        (rules / name).write_text(txt, encoding="utf-8", newline="\n")
    r = subprocess.run([sys.executable, "-X", "utf8", str(_DEDUPE), "--apply"], capture_output=True, timeout=60,
                       env=dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path)))
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return rules


def test_dedupe_rule_backup_keeps_original_when_two_patterns_hit(tmp_path):
    """한 파일이 두 패턴에 걸리면 두 번째 백업이 이미 고친 내용으로 첫 백업을 덮어, 첫 절이 어디에도 안 남았다."""
    src = "# r\n\n## 검증 의무\n" + "ORIG-A " * 20 + "\n\n## 공통화 우선\n" + "ORIG-B " * 20 + "\n"
    rules = _dedupe_apply(tmp_path, {"two.md": src})
    assert "ORIG-" not in (rules / "two.md").read_text(encoding="utf-8")
    assert (rules / "two.md.bak").read_text(encoding="utf-8") == src


def test_dedupe_rule_leaves_kit_detail_document(tmp_path):
    """상세본(*-kit.md)의 절은 핵심본에 없다 — 핵심본 참조로 바꾸면 내용이 사라진다."""
    src = "# d\n\n## 거짓 보고 안티 패턴\n" + "DETAIL " * 20 + "\n"
    rules = _dedupe_apply(tmp_path, {"no-false-report-kit.md": src, "other.md": src})
    assert "DETAIL" not in (rules / "other.md").read_text(encoding="utf-8")
    assert (rules / "no-false-report-kit.md").read_text(encoding="utf-8") == src


def test_dedupe_rule_does_not_cut_inside_code_block(tmp_path):
    """코드 블록 안의 «# 주석» 을 다음 제목으로 보고 절을 중간에서 잘라 여는 울타리만 지웠다 — 끝이 확실하지 않으면 그대로 둔다."""
    src = "# r\n\n## 검증 의무\n" + "BODY " * 20 + "\n````bash\n```\n# comment\n## 공통화 우선\n" + "echo " * 20 + "\n````\n\n## 다음 절\nKEEP\n"
    assert (_dedupe_apply(tmp_path, {"code.md": src}) / "code.md").read_text(encoding="utf-8") == src


@pytest.mark.parametrize("line,cut", [("``` echo ``` 형태로 쓴다", True), ("    ```", True), ("```", False)])
def test_dedupe_rule_keeps_following_section(tmp_path, line, cut):
    """울타리가 아닌 줄(인라인 코드·4칸 들여쓰기)을 여는 울타리로 보거나 블록이 안 닫혀도 다음 절은 지우지 않는다."""
    src = "# r\n\n## 검증 의무\n" + "BODY " * 20 + "\n" + line + "\n\n## 다음 절\nKEEP\n"
    out = (_dedupe_apply(tmp_path, {"f.md": src}) / "f.md").read_text(encoding="utf-8")
    assert out.endswith("## 다음 절\nKEEP\n") and ("BODY" not in out) is cut


@pytest.mark.parametrize("block,mark", [("- ```bash\n  ls\n  ```", "```"), ("1. ~~~\n   ls\n   ~~~", "~~~"), ("<!--\n```\n-->", "```")])
def test_dedupe_rule_misread_fence_never_removes_next_section(tmp_path, block, mark):
    """목록 줄에서 여는 블록은 닫는 줄이 여는 줄로 읽혀 다음 제목이 가려졌고, 다음 절까지 지웠다."""
    src = "# r\n\n## 검증 의무\n" + "BODY " * 20 + "\n" + block + "\n\n## 다음 절\nKEEP\n\n" + mark + "bash\nx\n" + mark + "\n\n## 끝\nEND\n"
    out = (_dedupe_apply(tmp_path, {"f.md": src}) / "f.md").read_text(encoding="utf-8")
    assert "## 다음 절\nKEEP\n" in out and out.endswith("## 끝\nEND\n")
