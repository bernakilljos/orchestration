#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
sync-plugins.py — plugins/ -> .claude/ 단방향 동기화 (bash → Python 재작성, 2026-10-13)

왜 Python: bash sync-plugins.sh 는 cmp -s per-file 로 300+ 파일 process spawn → 71~138초.
Python 은 hashlib.md5 in-process batch 로 수초 완료.

사용법 (bash 와 동일):
  python .claude/scripts/sync-plugins.py              실제 동기화
  python .claude/scripts/sync-plugins.py --dry        미리보기
  python .claude/scripts/sync-plugins.py --check      드리프트-orphan 점검
  python .claude/scripts/sync-plugins.py --verbose    상세
  python .claude/scripts/sync-plugins.py --prune      orphan 삭제

종료 코드: 0 정상 · 2 끝까지 돌았고 확인할 것 있음(덮어쓰지 않은 파일·원본 없는 파일) · 1 복사 못 한 파일 있음.
  파이썬은 스크립트가 없거나 인수가 틀려도 2 로 끝난다 → 부르는 쪽은 출력에 «=== Summary ===» 가 있을 때만 2 를 경고로 본다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass  # noqa: BLE001

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from paths import canon  # noqa: E402 — 경로 비교 정본
SUBDIRS = ("commands", "skills", "agents")
MANIFEST = REPO_ROOT / ".claude" / "state" / "sync-manifest.json"     # 마지막 동기화가 쓴 사본의 해시 {경로: md5}

# 충돌 룰 — 여러 플러그인에 동명 파일 있을 때만 사용
RENAME_MAP = {
    "mcp_collab/commands/install.md": "mcp_collab-install.md",
    "mcp_collab/commands/status.md": "mcp_collab-status.md",
    "mcp_data/commands/install.md": "mcp_data-install.md",
    "mcp_data/commands/status.md": "mcp_data-status.md",
    "mcp_dev/commands/install.md": "mcp_dev-install.md",
    "mcp_dev/commands/status.md": "mcp_dev-status.md",
    "mcp_docs/commands/install.md": "mcp_docs-install.md",
    "mcp_docs/commands/status.md": "mcp_docs-status.md",
    "mcp_media/commands/install.md": "mcp_media-install.md",
    "mcp_media/commands/status.md": "mcp_media-status.md",
    "mcp_web/commands/install.md": "mcp_web-install.md",
    "mcp_web/commands/status.md": "mcp_web-status.md",
    "mcp_social/commands/install.md": "mcp_social-install.md",
    "mcp_social/commands/status.md": "mcp_social-status.md",
    "mcp_social/commands/auth.md": "mcp_social-auth.md",
    "mcp_queue/commands/install.md": "mcp_queue-install.md",
    "sec_guidance/commands/install.md": "sec_guidance-install.md",
    "exec_remote/commands/setup.md": "exec_remote-setup.md",
    "exec_remote/commands/ssh.md": "exec_remote-ssh.md",
    "exec_remote/commands/deploy.md": "exec_remote-deploy.md",
    "exec_remote/commands/mobile.md": "exec_remote-mobile.md",
    "exec_remote/commands/tmux.md": "exec_remote-tmux.md",
    "exec_remote/commands/status.md": "exec_remote-status.md",
}

LEGACY_SKILL_PATTERNS = ("skill-0", "skill-1", "skill-2", "skill-3", "skill-4")


def _files(base: Path, sub: str) -> list[Path]:
    """동기화 대상 파일 — 평면 *.md 와, 스킬은 «이름/SKILL.md» 폴더 안의 파일까지.
    12-30 R803: Claude Code 는 폴더형 스킬만 인식하는데 여기서 평면 파일만 옮겨, 폴더형으로 만들어도 .claude/ 로 가지 않았다."""
    out = sorted(p for p in base.glob("*.md") if p.is_file())
    if sub == "skills":
        for head in sorted(base.glob("*/SKILL.md")):
            out += sorted(p for p in head.parent.rglob("*") if p.is_file() and not p.is_symlink()
                          and "__pycache__" not in p.parts and not p.name.endswith((".tmp", ".pyc")))
    return out


def md5(path: Path) -> str:
    h = hashlib.md5()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except Exception:
        return ""
    return h.hexdigest()


def resolve_plugin_order() -> list[str]:
    script = REPO_ROOT / ".claude/scripts/resolve-plugin-order.py"
    if script.exists():
        try:
            r = subprocess.run([sys.executable, str(script)],
                               capture_output=True, text=True, timeout=20,
                               cwd=str(REPO_ROOT))
            if r.returncode == 0:
                order = [l.strip() for l in r.stdout.replace("\r", "").split("\n") if l.strip()]
                if order:
                    return order
        except Exception:
            pass
    # fallback: plugins/ 디렉토리 알파벳 순서
    plugins_dir = REPO_ROOT / "plugins"
    return sorted(p.name for p in plugins_dir.iterdir()
                  if p.is_dir() and p.name != "_template")


def load_orphan_allow() -> set[str]:
    allow_file = REPO_ROOT / ".claude/orphan-allow.txt"
    allow: set[str] = set()
    if not allow_file.exists():
        return allow
    try:
        for line in allow_file.read_text(encoding="utf-8").split("\n"):
            s = line.split("#", 1)[0].strip()
            if s:
                allow.add(s)
    except Exception:
        pass
    return allow


def is_legacy_skill(name: str) -> bool:
    if not name.startswith("skill-"):
        return False
    rest = name[6:]
    if not rest or not rest[0].isdigit():
        return False
    return any(name.startswith(p) for p in LEGACY_SKILL_PATTERNS)


def _committed_paths() -> set[str] | None:
    """R351: .claude/{commands,skills,agents} 에서 커밋된 내용과 똑같은 것이 확인된 파일 (git · SVN).
    변경 목록에 없는 것을 «수정 없음» 으로 보면 무시한 파일·중첩 저장소·assume-unchanged·이름 대소문자 차이의 수정본을 덮어쓴다
    → 확인된 것만 돌려준다. None = 형상관리가 없거나 확인 못 함."""
    files = [f for d in SUBDIRS for f in _files(REPO_ROOT / ".claude" / d, d) if md5(f)]      # 읽히지 않는 하나가 있으면 git 이 전체를 실패로 끝낸다 → 그것만 뺀다
    rels = [f.relative_to(REPO_ROOT).as_posix() for f in files]
    dirs = [d for d in (".claude/" + s for s in SUBDIRS) if (REPO_ROOT / d).is_dir()]
    if not files:
        return set()

    def run(*a, given=None):
        try:
            r = subprocess.run(a, cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, input=given)
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None

    ok: set[str] = set()
    seen = False
    tree = run("git", "ls-tree", "-r", "-z", "HEAD", "--", *dirs)
    if tree is not None:
        blob = {_same_name(x.split("\t", 1)[1]): x.split("\t", 1)[0].split()[2] for x in tree.split("\0") if "\t" in x}
        now = run("git", "hash-object", "--stdin-paths", given="".join(r + "\n" for r in rels))      # 저장소의 줄바꿈 설정을 따른 해시
        if now is not None and len(now.split()) == len(rels):
            seen = True
            def raw(p: Path) -> str:             # 변환 없이 그대로의 해시 — CRLF 로 커밋된 파일은 줄바꿈 설정을 따른 해시와 다르다
                try:
                    b = p.read_bytes()
                except OSError:              # 읽지 못한 파일은 «커밋된 그대로» 라고 할 수 없다
                    return ""
                return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()
            ok |= {r for f, r, h in zip(files, rels, now.split()) if (want := blob.get(_same_name(r))) and want in (h, raw(f))}
    st = run("svn", "status", "--xml", "-v", "--non-interactive", *dirs)
    if st is not None and "<entry" in st:
        import xml.etree.ElementTree as ET
        try:
            rows = ET.fromstring(st).iter("entry")
            norm = {_same_name(e.get("path", "")) for e in rows
                    if (w := e.find("wc-status")) is not None and w.get("item") == "normal"}
            seen = True
            ok |= {r for r in rels if _same_name(r) in norm}
        except ET.ParseError:
            pass
    return ok if seen else None


def _load_manifest() -> dict:
    """없거나 깨졌으면 빈 기록 — 기록이 없는 사본은 «수정 여부 모름» 쪽으로만 간다 (덮어쓰는 쪽이 아님)."""
    try:
        got = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _merged_from_kit() -> dict:
    """키트에서 전파받은 때의 해시 {경로: 줄바꿈을 LF 로 맞춘 md5} (merge-to-target 이 남김) — 동기화 기록이 아직 없는 대상의 첫 갱신에 쓴다."""
    try:
        got = json.loads((REPO_ROOT / ".claude" / "state" / "kit-merge-manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _same_name(rel: str) -> str:
    """경로 비교용 (Windows 는 대소문자·구분 기호를 가리지 않는다)."""
    return canon(rel, base=REPO_ROOT)


def _save_manifest(seen: dict) -> None:
    tmp = MANIFEST.with_name(f"{MANIFEST.name}.{os.getpid()}.tmp")
    try:
        MANIFEST.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(seen, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
        os.replace(tmp, MANIFEST)
    except OSError as e:
        print(f"  [주의] 동기화 기록을 저장하지 못함 ({type(e).__name__}) — 다음 동기화가 사본을 수정본으로 볼 수 있음")
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _put(src: Path, dst: Path) -> None:
    """임시 파일에 다 쓴 뒤 바꿔치기 — 도중에 끊겨 반쪽 파일이 «직접 수정» 으로 남지 않게."""
    tmp = dst.with_name(f"{dst.name}.{os.getpid()}.tmp")
    try:
        shutil.copy2(src, tmp)
        os.chmod(tmp, 0o644)                 # 원본의 읽기 전용 속성까지 옮기면 다음 갱신과 임시 파일 정리가 막힌다
        for left in (2, 1, 0):               # Windows: 다른 프로세스가 읽는 중이면 교체가 거부된다 → 잠깐 뒤 다시
            try:
                os.replace(tmp, dst)
                return
            except PermissionError:
                if not left:                 # 마지막 시도까지 막히면 조용히 넘기지 않는다 (옛 사본이 «동기화됨» 으로 기록된다)
                    raise
                if dst.is_file() and not os.access(dst, os.W_OK):
                    os.chmod(dst, 0o644)
                    continue
                time.sleep(0.2)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description="plugins/ → .claude/ 동기화 (Python 2026-10-13)")
    ap.add_argument("--dry", "--dry-run", action="store_true", help="미리보기")
    ap.add_argument("--check", action="store_true", help="드리프트-orphan 점검만")
    ap.add_argument("--prune", action="store_true", help="orphan 자동 삭제")
    ap.add_argument("--verbose", "-v", action="store_true")
    ap.add_argument("--force", action="store_true", help="커밋 안 된 .claude/ 수정본도 덮어씀 (R351)")
    ap.add_argument("--force-file", action="append", default=[], metavar="경로", help="이 파일만 덮어씀 (.claude/commands/a.md · 여러 번 가능)")
    args = ap.parse_args()

    mode = "check" if args.check else ("dry" if args.dry else "sync")
    print(f"=== sync-plugins.py (mode={mode}) ===")

    copied = skipped = renamed = drift = orphan = 0
    reverse_map: dict[str, Path] = {}  # ".claude/<sub>/<name>" -> plugins src

    order = resolve_plugin_order()
    committed = _committed_paths() if mode == "sync" and not args.force else set()
    blind = committed is None      # 확인 못 함: 새 파일만 복사하고, 이미 있는데 내용이 다른 파일은 그대로 둔다 (git 없는 새 설치는 계속 됨)
    protected: list[str] = []
    failed: list[str] = []
    last = _load_manifest()          # 사본이 마지막 동기화 때와 같으면 직접 고친 것이 아니다 (커밋 전이어도 갱신)
    seen = dict(last)
    was = {_same_name(k): v for k, v in last.items()}
    from_kit = {_same_name(k): v for k, v in _merged_from_kit().items()}
    forced = {_same_name(x): x for x in args.force_file}
    used: set[str] = set()

    def edited(p: Path, rel: str) -> bool:
        k = _same_name(rel)
        if k in forced:
            used.add(k)
            return False
        if args.force or (committed and rel in committed):
            return False
        have = md5(p)
        if have and have in (was.get(k), seen.get(rel)):      # 앞 동기화나 이번 실행이 쓴 그대로
            return False
        try:
            return not (k in from_kit and hashlib.md5(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == from_kit[k])
        except OSError:                      # 읽지 못하면 고친 것인지 알 수 없다 → 덮지 않고 나머지는 계속
            return True

    for plugin in order:
        plugin_dir = REPO_ROOT / "plugins" / plugin
        if not plugin_dir.is_dir():
            continue
        for sub in SUBDIRS:
            sub_dir = plugin_dir / sub
            if not sub_dir.is_dir():
                continue
            for src in _files(sub_dir, sub):
                name = src.relative_to(sub_dir).as_posix()
                if name.lower() in {"readme.md"}:
                    continue
                key = f"{plugin}/{sub}/{name}"
                target_name = RENAME_MAP.get(key, name)
                dst = REPO_ROOT / ".claude" / sub / target_name
                dst_key = f"{sub}/{target_name}"
                reverse_map[dst_key] = src
                if target_name != name:
                    renamed += 1

                if dst.exists():
                    # md5 비교 (in-process · process spawn 없음 → 빠름)
                    have = md5(dst)
                    if have and md5(src) == have:
                        seen[f".claude/{dst_key}"] = have
                        skipped += 1
                        continue
                    # 역방향 drift 감지 (dst 가 src 보다 신규)
                    if mode == "check" or args.verbose:
                        try:
                            if dst.stat().st_mtime > src.stat().st_mtime:
                                rel_dst = dst.relative_to(REPO_ROOT)
                                rel_src = src.relative_to(REPO_ROOT)
                                print(f"[WARN]  DRIFT: {rel_dst} 가 {rel_src} 보다 새로움 (.claude/ 직접 수정 의심)")
                                drift += 1
                        except Exception:
                            pass

                rel_src = src.relative_to(REPO_ROOT)
                rel_dst = dst.relative_to(REPO_ROOT)
                if mode == "dry":
                    print(f"[DRY] {rel_src} -> {rel_dst}")
                    copied += 1
                elif mode == "sync":
                    if dst.exists() and edited(dst, rel_dst.as_posix()):
                        # R351: 종전엔 .claude/ 를 직접 고친 뒤 커밋 전에 sync 하면 조용히 덮어써 수정본이 사라졌다
                        #   (drift 경고는 --check·--verbose 때만) → 커밋 안 된 수정이 있는 대상은 건너뛰고 drift 로 알림 · --force 로 덮어씀
                        protected.append(rel_dst.as_posix())
                        drift += 1
                        continue
                    try:                     # 한 파일이 막혀도 나머지는 계속하고 끝에 실패로 알린다
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        _put(src, dst)
                    except OSError as e:
                        failed.append(f"{rel_dst.as_posix()} ({type(e).__name__})")
                        continue
                    seen[rel_dst.as_posix()] = md5(dst)
                    if copied % 50 == 49:      # 도중에 끊겨도 앞서 쓴 사본을 «직접 수정» 으로 보지 않게 나눠 저장
                        _save_manifest(seen)
                    if args.verbose:
                        print(f"[SYNC] {rel_src} -> {rel_dst}")
                    copied += 1
                else:  # check
                    print(f"[DIFF] {rel_src} ↔ {rel_dst}")
                    copied += 1

    if mode == "sync" and seen != last:
        _save_manifest(seen)

    # Orphan 점검
    print("\n=== Orphan 점검 ===")
    orphan_allow = load_orphan_allow()
    orphan_list: list[Path] = []
    for sub in SUBDIRS:
        sub_dir = REPO_ROOT / ".claude" / sub
        if not sub_dir.is_dir():
            continue
        for f in _files(sub_dir, sub):
            dst_key = f"{sub}/{f.relative_to(sub_dir).as_posix()}"
            if dst_key in reverse_map:
                continue
            if f.parent != sub_dir and _same_name(f".claude/{dst_key}") not in was:      # 따로 설치한 폴더형 스킬(task-observer 등)은 이 스크립트가 만든 것이 아니다
                continue
            if is_legacy_skill(f.name):
                continue
            if f.name in orphan_allow:
                continue
            orphan_list.append(f)

    orphan = len(orphan_list)
    if orphan > 0:
        print(f"[WARN]  Orphan {orphan} 개 발견 (plugins/ 에 원본 없음):")
        for f in orphan_list:
            print(f"   - {f.relative_to(REPO_ROOT)}")
        if args.prune and mode != "sync":
            print("   (미리보기·점검에서는 지우지 않음)")
        elif args.prune:
            print("   [--prune] 삭제 진행...")
            kept = 0
            for f in orphan_list:
                if edited(f, f.relative_to(REPO_ROOT).as_posix()):      # 커밋 안 된 파일은 되살릴 곳이 없다
                    print(f"      = {f.relative_to(REPO_ROOT)} 커밋 안 된 내용이라 남김 (--force 로 삭제)")
                    kept += 1
                    continue
                try:
                    f.unlink()
                    print(f"      ✂ {f.relative_to(REPO_ROOT)} 삭제됨")
                except Exception as e:
                    print(f"      [WARN] {f.relative_to(REPO_ROOT)} 삭제 실패: {e}")
                    kept += 1
            orphan = kept
        else:
            print("   해결: plugins/<name>/commands/<name>.md 로 이동 또는 --prune 으로 일괄 삭제")
    else:
        print("✓ Orphan 없음")

    if protected:
        print(f"\n[WARN]  {'수정 여부를 확인하지 못한' if blind else '커밋 안 된'} .claude/ 수정본 {len(protected)}개 — 덮어쓰지 않음 (원본 plugins/ 로 옮기거나, 버려도 되면 --force-file <경로> · 전부면 --force):")
        for x in protected:
            print(f"   - {x}")

    if failed:
        print(f"\n[실패] 복사하지 못한 파일 {len(failed)}개:")
        for x in failed:
            print(f"   - {x}")

    for k in sorted(set(forced) - used):
        print(f"\n[주의] --force-file {forced[k]}: 막힌 파일 가운데 없음 (경로 확인)")

    print("\n=== Summary ===")
    print(f"  copied/changed: {copied}")
    print(f"  skipped (identical): {skipped}")
    print(f"  renamed (conflict): {renamed}")
    print(f"  drift (.claude manual edit suspected): {drift}")
    print(f"  orphan: {orphan}")

    tail = {"dry": "(dry run — 실제 파일 변경 없음)",
            "check": "(check mode — 드리프트-orphan 점검만)",
            "sync": "[실패] 일부 파일을 복사하지 못함" if failed else "✓ sync complete"}
    print(f"  {tail[mode]}")

    return 1 if failed else 2 if (drift > 0 or orphan > 0) else 0


if __name__ == "__main__":
    sys.exit(main())
