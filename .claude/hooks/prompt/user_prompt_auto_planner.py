"""user-prompt-auto-planner.sh 이식 — 대상 확정 + 5단계 plan + MoE 분류 + 메모리 recall 주입.

원본은 python 5개 (프롬프트 추출·분류·키워드회상·활동로그·결정로그) 를 매번 띄웠다.
여기서는 전부 in-process. 무거운 RAG(chromadb) 만 detached 워커로 남긴다.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
import time

from _common import (
    HOOKS_DIR,
    bash_strip,
    is_tell_only,
    load_script,
    msys_path,
    read_text,
    search,
)

TRIGGER_PATTERN = "해줘|고쳐줘|확인|점검|왜|뭐야|되니|되네|안돼|안되|작네|크네|짤려|짤린|짤림|잘림|잘리|짤리|여백|여전|넘쳐|안보|글씨|보여야|잘되|잘됨|잘하|부족|틀렸|틀린|발동|농땡이|전수조사|정신|회피|딴말|무시|또|놓쳤|fix|build|verify|check|review|test|update|add|change|왜이리|방지|보완|이미지|메모리|성능"
SUBAGENT_BIG_PATTERN = "전수조사|전체.*탐색|전체.*검색|모든.*파일|모든.*폴더|코드베이스|whole.?code|grep.*all"
SUBAGENT_REVIEW_PATTERN = "리뷰|review|코드 검토|PR 검토"
OUTPUT_TEMPLATE = (
    "{\"hookSpecificOutput\":{\"hookEventName\":\"UserPromptSubmit\",\"additionalContext\":\"[대상 확정 REQUIRED — 0순위]\\n"
    "★ 첫 응답 첫 줄 형식 (매 지시 필수): 대상: <path> (kit/설정/target/글로벌) — 바로 진행 (틀리면 사용자가 정정 · 확인 기다리지 않음 D6)\\n"
    "★ 4갈래 후보:\\n"
    "  1) ${PROJECT_ROOT} (kit 자체 감사-룰-hook)\\n"
    "  2) ${PROJECT_ROOT}/setup/templates/ (install 배포용 template)\\n"
    "  3) install 대상 실운영 프로젝트 (경로 물어봐 — 사용자가 '실운영'-'하드코딩 실측'-'재발 방지 헌장'-비즈니스 지표명 언급 시)\\n"
    "  4) ~/.claude/ (글로벌 설정)\\n"
    "★ 대상 확정 전 grep-Read-Edit-Bash 착수 = 룰 위반. 자동 후보 나열도 X 하고 kit 뒤지기 시작 = 재발.\\n"
    "상세: .claude/rules/direction-first.md - feedback_confirm_target_first.md\\n"
    "\\n"
    "[auto-planner ENFORCED]\\n"
    # 12-30 결함 50건 12·13번: 회의 내용 정리·오타 하나에도 «전역까지 전수조사 → 코드로 수정» 을 시켰다 (execution-contract § 3 범위 제한과도 어긋남)
    "요청한 만큼만 한다 — 질문·정리·설명은 답만 하고, 고치라는 요청일 때만 파일을 바꾼다.\\n"
    "1) 조사 — 요청 대상과 직접 의존만 (결함 지적이면 같은 종류 전체)\\n"
    "2) 수정 — 기존 구현 재사용·최소 변경\\n"
    "3) 확인 — 실행·시험·산출물 검사 통과\\n"
    "4) 보고 — 결과와 근거 · 묻는 일은 4가지만 (complete-output.md)\\n"
    "\\n"
    "${GUIDE}${SUBAGENT_GUIDE}${MEMORY_GUIDE}${ALARM_GUIDE}${COMPACT_GUIDE}\"}}"
)

TARGET_DIRECTION = ("[대상] 이 저장소는 키트를 전파받은 프로젝트 — 작업 대상은 이 프로젝트 하나, 제품 개발만 한다 "
                    "(키트의 대상 4갈래·키트 개선은 키트 저장소의 일).\\n\\n")


TELL_ONLY = ("[설명 요청] 하지 말라고 한 일은 하지 않는다 — 읽고 확인한 내용으로 답만 한다 (파일 수정·실행 없음).\\n")


def _tell_only_template(tpl: str) -> str:
    """12-30 결함 50건 1번: «설명해줘, 수정은 하지마» 에 코드 수정 5단계가 붙던 것 → 그 블록만 바꾼다."""
    try:
        a = tpl.index("[auto-planner ENFORCED]")
        z = tpl.index("${GUIDE}")
    except ValueError:
        return tpl
    return tpl[:a] + TELL_ONLY + "\\n" + tpl[z:]


def _template_for(root) -> str:
    """R1149 항목 4: 키트의 «대상 확정 4갈래» 블록은 키트 저장소에서만 — 전파 대상에는 한 줄 (매 프롬프트 상시 문맥 절약).
    판정 정본 target_scope.is_target · 판정 실패 = 종전 문구 (fail-open)."""
    try:
        lib = str(Path(__file__).resolve().parents[2] / "scripts" / "lib")   # 이 훅과 같은 저장소의 판정 모듈
        if lib not in sys.path:
            sys.path.insert(0, lib)
        from target_scope import is_target
        if not is_target(root):
            return OUTPUT_TEMPLATE
    except Exception:  # noqa: BLE001
        return OUTPUT_TEMPLATE
    try:
        a = OUTPUT_TEMPLATE.index("[대상 확정 REQUIRED")
        z = OUTPUT_TEMPLATE.index("[auto-planner ENFORCED]")
    except ValueError:   # 35차 #17: 표지가 바뀌면 종전 문구 (훅이 예외로 끝나지 않게)
        return OUTPUT_TEMPLATE
    return OUTPUT_TEMPLATE[:a] + TARGET_DIRECTION + OUTPUT_TEMPLATE[z:]


# 원본 버그 호환 — 키워드 회상 결과가 0건이면 `grep -c ... || echo 0` 이 "0\n0" 을 만들고
# log-decision.py 가 int("0\n0") 로 죽어 decisions 에 기록되지 않았다 (회상 1건+ 일 때만 기록).
# 또 log-decision.py 는 인자가 있으면 argv[1] (= "--ai") 을 메시지로 저장한다.
# 2026-10-13: log-decision.py 를 A1.RMS-UPG 수정본(옵션 뒤 위치인자/stdin 만 메시지로)으로 역병합하며
#   호환 흉내를 끈다 → 회상 0건이어도 기록 · 메시지 = 실제 프롬프트 (decisions 47건 전부 '--ai' 였던 것 해소).
COMPAT_SKIP_ZERO_HIT_DECISION = False
COMPAT_DECISION_MSG = ""   # 빈 값이면 실제 프롬프트를 쓴다
RAG_LOCK_STALE_SEC = 600   # RAG 워커 1회(약 17초)보다 넉넉히 — 이보다 오래된 rag-running 잠금 = 강제 종료 찌꺼기


def _read_rag_cache(root) -> str:
    cache = root / ".claude" / "state" / "rag-last.json"
    if cache.is_file():
        return bash_strip(read_text(cache))
    return "[]"


def _spawn_rag(root, prompt: str) -> None:
    """RAG(의미 검색) 갱신 — 17초 걸리는 chromadb 로드라 동기 경로 불가 -> detached 1개 (락 있으면 skip)."""
    script = root / ".claude" / "scripts" / "rag-recall.py"
    lock = root / ".claude" / "state" / "rag-running"
    if not script.is_file():
        return
    try:
        # 12-25: 워커가 강제 종료되면 finally 가 못 돌아 잠금이 남고, 존재만 보면 갱신이 영영 멈췄다(10-28 잔존 실측)
        #   → 워커 한 번(약 17초)보다 넉넉히 오래된 잠금은 남은 찌꺼기로 보고 다시 띄운다
        if -60 <= time.time() - lock.stat().st_mtime < RAG_LOCK_STALE_SEC:   # 35차 #11: 미래 시각 잠금도 회수 대상 (회수 규칙과 같게)
            return
    except OSError:
        pass  # 잠금 없음 (실제 잡기는 아래 _acquire_rag_lock 이 원자적으로)
    if os.environ.get("PROMPT_DISPATCH_NO_SPAWN") == "1":  # 테스트용
        return
    # 테스트용 생략 확인은 위 한 곳뿐
    import subprocess

    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        # 12-26 결함 점검 D4: 600초 넘게 걸린 옛 워커가 끝나며 새 워커의 잠금까지 지워 워커가 겹쳤다
        #   → 잠금에 이번 워커 표식을 적고, 워커는 표식이 같을 때만 지운다
        token = f"{os.getpid()}-{time.time_ns()}"
        if not _acquire_rag_lock(lock, token):   # 32차 W6: 동시에 두 훅이 오래된 잠금을 봐도 한쪽만 띄운다
            return
        env = dict(os.environ, AP_PROMPT=prompt, AP_LOCK_TOKEN=token, PYTHONIOENCODING="utf-8")
        kw = {}
        if os.name == "nt":
            # R376: DETACHED_PROCESS 와 함께 쓰면 CREATE_NO_WINDOW 는 무시된다 (MS 문서) → 자식(git·bash)이 콘솔을 새로 만들어
            #   창이 보였다 (11-29 실측 · 재현 1창/호출). 정본 _common.child_creationflags (R363) 재사용.
            from _common import child_creationflags
            kw["creationflags"] = child_creationflags()
        else:
            kw["start_new_session"] = True
        subprocess.Popen(
            [sys.executable, "-X", "utf8", str(HOOKS_DIR / "prompt-dispatch.py"), "--rag-worker"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            close_fds=True,
            **kw,
        )
    except Exception:
        try:
            lock.unlink()
        except OSError:
            pass  # noqa: BLE001


def rag_worker() -> None:
    """detached 워커 본체 — 결과를 rag-last.json 에 쓰고 락 해제 (성공 시에만 교체)."""
    from _common import ROOT

    state = ROOT / ".claude" / "state"
    cache, lock = state / "rag-last.json", state / "rag-running"
    tmp = state / f"rag-last.json.tmp.{os.getpid()}"  # 워커가 겹쳐도 서로의 임시 파일을 덮지 않게
    try:
        prompt = os.environ.get("AP_PROMPT", "").strip()
        mod = load_script("rag-recall")
        results = mod.search(prompt, 3)
        with open(tmp, "wb") as f:
            f.write((json.dumps(results, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        os.replace(tmp, cache)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass  # noqa: BLE001
    finally:
        _release_rag_lock(lock, os.environ.get("AP_LOCK_TOKEN", ""))
        _sweep_rag_tmp(state)


RAG_TMP_STALE_SEC = 600  # 잠금 회수 기준(rag-running 600초)과 같음 — 그보다 오래된 임시 파일의 주인 워커는 이미 끝났다


def _sweep_rag_tmp(state) -> None:
    """32차 N8: 워커가 os.replace 직전에 강제 종료되면 rag-last.json.tmp.<pid> 가 남고 지우는 곳이 없었다 → 오래된 것만 정리."""
    import time
    try:
        for p in state.glob("rag-last.json.tmp*"):
            try:
                if time.time() - p.stat().st_mtime > RAG_TMP_STALE_SEC:
                    p.unlink()
            except OSError:
                pass  # noqa: BLE001 — 다른 워커가 먼저 지움
    except OSError:
        pass  # noqa: BLE001


def _acquire_rag_lock(lock, token: str) -> bool:
    """잠금을 하나만 잡는다 — «확인 → 오래된 잠금 회수 → 새로 만들기» 구간을 공용 커널 잠금(lib/proc_lock.try_lock ·
    주인 프로세스가 죽으면 OS 가 풂)으로 직렬화한다 (34차 #1: 이름 바꾸기 회수는 3자 엇갈림에서 워커 2개 · 회수 파일 잔존).
    구간 잠금을 다른 훅이 쥐고 있으면 그쪽이 띄우는 중 = 이번은 건너뜀. 미래 시각(1분 넘게)의 잠금도 오래된 것으로 본다 (34차 #3)."""
    try:
        lib = str(Path(__file__).resolve().parents[2] / "scripts" / "lib")
        if lib not in sys.path:
            sys.path.insert(0, lib)
        from proc_lock import release, try_lock
    except Exception:  # noqa: BLE001 — 공용 잠금을 못 부르면 O_EXCL 만으로 (대부분의 경쟁은 막힘)
        try_lock = release = None
    gate = try_lock(str(lock) + ".spawn") if try_lock else None
    if try_lock and gate is None:
        return False
    try:
        try:
            age = time.time() - lock.stat().st_mtime
            if -60 <= age < RAG_LOCK_STALE_SEC:
                return False
            lock.unlink()                         # 구간 잠금 안이라 남이 그사이 새로 잡을 수 없음
        except FileNotFoundError:
            pass
        except OSError:
            return False
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError:
            return False
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(token)
        return True
    finally:
        if release:
            release(gate)


def _release_rag_lock(lock, token: str) -> None:
    """잠금 표식이 이 워커 것일 때만 지운다 (표식 없는 옛 호출은 예전처럼 지움)."""
    try:
        if token and lock.read_text(encoding="utf-8").strip() != token:
            return  # 그사이 새 워커가 잠금을 쥠 — 남의 잠금은 두기
        lock.unlink()
    except OSError:
        pass  # noqa: BLE001


_JSON_VALUE = r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"'     # 값 안의 \" 까지 읽는다 (2027-01-01: 따옴표가 든 설명이 «\» 한 글자로 잘려 나오던 것)


def _lines(rx: str, text: str, label: str, limit: int) -> list[str]:
    """grep -oE '"key": "..."' | sed | head -N."""
    return [f"- ({label}) {m}" for m in re.findall(rx, text)][:limit]


def _has_goal_token(root, prompt: str) -> bool:
    """명시 등재 토큰 판정 — 정본은 auto_goal_from_prompt._DEV_TRIGGER."""
    try:
        lib_path = str(root / ".claude" / "scripts" / "lib")
        if lib_path not in sys.path:
            sys.path.insert(0, lib_path)
        import auto_goal_from_prompt as _ag
        return bool(_ag._DEV_TRIGGER.search(prompt))
    except Exception:  # noqa: BLE001  (판정 실패 = 기존 동작 유지)
        return False


def run(ctx):
    # 2026-09-19: context-usage-pct.py 등 하위 프로세스가 이 세션 transcript 를 읽도록 stdin 의 transcript_path 를 환경에 둔다
    tp = ctx.payload.get("transcript_path") or ""
    if tp and isinstance(tp, str):
        os.environ["CLAUDE_TRANSCRIPT_PATH"] = tp

    p = ctx.payload.get("prompt") or ""
    if not isinstance(p, str):
        p = str(p)
    prompt = bash_strip(p[:1000])

    # 2026-11-05: 작업 동사가 없어도 [auto-goal] 같은 명시 토큰은 등재까지 가야 한다 (종단 시험에서 발견)
    if not search(TRIGGER_PATTERN, prompt) and not _has_goal_token(ctx.root, prompt):
        return None

    root = ctx.root

    # MoE 자동 분류
    ai, reason = "claude", "기본"
    cls_res = {}
    cls = load_script("classify-task")
    if cls is not None:
        try:
            res = cls.classify(prompt.strip())
            cls_res = res if isinstance(res, dict) else {}
            ai = res.get("ai") or ai
            reason = res.get("reason") or reason
        except Exception:
            pass  # noqa: BLE001
    ctx.mark("classify")

    # 12-19 R375 3a432280: Adaptive shadow 를 실제 분류 경로에 연결 — 종전엔 route.py --shadow-message 로만 불려 호출부 0건.
    #   기록 전용(adopted=False · 위 ai 선택 불변) · 원문 프롬프트는 기록하지 않음(분류·사유만) · 실패는 무시(기존 경로 그대로).
    #   끄기: ORCH_ADAPTIVE_SHADOW=0
    if os.environ.get("ORCH_ADAPTIVE_SHADOW", "1") != "0":
        try:
            lib = str(ctx.root / ".claude" / "scripts" / "lib")
            if lib not in sys.path:
                sys.path.insert(0, lib)
            import adaptive_shadow
            sh = adaptive_shadow.decide(prompt.strip(), actual={"ai": ai, "reason": reason,
                                                                "task_type": cls_res.get("task_type")})
            if sh:
                adaptive_shadow.record(sh, root=ctx.root)
        except Exception:  # noqa: BLE001
            pass
    ctx.mark("adaptive-shadow")

    # 키워드 3-tier 회상
    rec_text = "[]"
    rec = load_script("recall-memory")
    if rec is not None:
        try:
            rec_text = json.dumps(rec.recall(prompt.strip()), ensure_ascii=False, indent=2)
        except Exception:
            rec_text = ""
    ctx.mark("recall")

    # 관련 규칙·기억 — 2026-12-11 실측(dfa14fe6): 의미 검색(RAG)은 24문항 중 3위 안 1개 · 프롬프트마다 약 1.1GB 프로세스를 띄우고
    #   «직전 질문» 의 결과를 붙였다 (색인도 5월에 멈춤) → 기본은 지금 질문을 BM25 로 바로 찾음 (3위 안 10개 · 수십 ms · 모델 없음).
    #   의미 검색을 꼭 쓰려면 ORCH_RAG_RECALL=1
    rag_text, rule_hits = "", []
    if os.environ.get("ORCH_RAG_RECALL") == "1":
        rag_text = _read_rag_cache(root)
        _spawn_rag(root, prompt)
    else:
        try:
            lr = load_script("lookup-rule")
            rule_hits = lr.recall(prompt) if lr is not None else []
        except Exception:  # noqa: BLE001 — 안내용 · 실패해도 프롬프트는 그대로
            rule_hits = []
    ctx.mark("rule-recall")

    if ai == "codex":
        guide = f"[MoE 자동] codex 위임 권장 ({reason}). 자동 dispatch: python .claude/scripts/auto-dispatch.py"
    elif ai == "gemini":
        guide = f"[MoE 자동] Gemini Flash 권장 ({reason}). gemini-auto 워커 활용"
    elif ai == "haiku":
        guide = f"[MoE 자동] Haiku 권장 ({reason}). haiku-auto 워커 활용"
    else:
        guide = f"[MoE 자동] Claude 직접 처리 ({reason})"

    subagent = ""
    if search(SUBAGENT_BIG_PATTERN, prompt):
        subagent = "\\n\\n[Subagent 검토] '넓은 탐색' 표현 감지 -> 독립 영역·결론만 필요하면 Explore 검토 · 위치를 알면 Grep·Read 직접 (execution-contract §7 · R337)"
    elif search(SUBAGENT_REVIEW_PATTERN, prompt):
        subagent = "\\n\\n[Subagent 검토] '코드 리뷰' 표현 감지 -> 구현과 분리된 결함 찾기가 필요하면 code-reviewer 검토 (§7 · R337)"

    # 활동 로그 (원본: background python) — orca.db.activations + hook-trace.log
    la = load_script("log-activation")
    if la is not None:
        try:
            trig = "" if prompt.startswith("--") else prompt
            la.log("hook", "user-prompt-auto-planner", trig, "success", 0)
        except Exception:
            pass  # noqa: BLE001
    ctx.mark("log-activation")

    # Memory 자동 recall 문구 (원본 grep/sed 파이프라인을 정규식으로)
    mem_lines = _lines(_JSON_VALUE % "description", rec_text, "kw", 3)
    rag_lines = _lines(_JSON_VALUE % "preview", rag_text, "rag", 2)
    rag_lines += [f"- (규칙·기억) {name}: {text}" for name, text in rule_hits]
    combined = mem_lines + rag_lines
    memory_guide = ""
    if combined:
        memory_guide = (
            "\\n\\n[Memory 자동 recall] 관련 학습 (재발 방지):\\n"
            + "".join(ln + "\\n" for ln in combined)
        )

    # 결정 로그 (원본: background python)
    ld = load_script("log-decision")
    if ld is not None:
        mem_count = sum(1 for ln in rec_text.split("\n") if '"file"' in ln)
        if mem_count > 0 or not COMPAT_SKIP_ZERO_HIT_DECISION:
            try:
                # 12-19 R375 7eeb42a1: 실제 훅 호출에도 재생 기록(근거·후보·외부 부작용 없음)을 남긴다 — 종전엔 replay 없이 불러
                #   decisions.replay_json 이 늘 NULL 이었다 (replay 는 «legacy» 판정뿐). 입력 지문·환경·정책 버전은 log 가 채운다.
                #   결과·검증 SHA 는 이 시점에 없으므로 비워 둔다 (나중 단계가 아는 값 · 추측 기록 X).
                replay_rec = {
                    "rationale": reason,
                    "candidates": [{"ai": ai, "task_type": cls_res.get("task_type"),
                                    "matched_pattern": cls_res.get("matched_pattern"), "chosen": True}],
                    "external_side_effect": False,   # 이 훅은 분류·기록만 (외부 변경 없음)
                }
                # 12-19 7eeb42a1 잔여: 커밋 시점 자동 연결 키 (PostToolUse decision_commit_link 가 같은 세션의 최근 결정을 찾음)
                _sid = ctx.payload.get("session_id")
                if isinstance(_sid, str) and _sid:
                    replay_rec["session_id"] = _sid
                ld.log(COMPAT_DECISION_MSG or prompt, ai, mem_count, replay_rec)
            except Exception:
                pass  # noqa: BLE001
    ctx.mark("log-decision")

    # Phase 3 (2026-10-30): 개발 요청 자동 Goal 등재 + investigate (opt-in default)
    # 사용자 지시 "UserPromptSubmit → Planner 자동 연결 · 임의 개수 요청 보존 · 중복 방지".
    # 안전 default: 명시 개발 트리거만 (좁은 패턴) · 질문·메타 skip · hash 중복 1h window.
    # Opt-out: 환경변수 AUTO_GOAL_REGISTER=0 또는 .claude/state/no-auto-goal 파일.
    auto_goal_guide = ""
    try:
        lib_path = root / ".claude" / "scripts" / "lib"
        if str(lib_path) not in sys.path:
            sys.path.insert(0, str(lib_path))
        import auto_goal_from_prompt as _ag  # noqa: F401
        _reg_result = _ag.register(prompt.strip(), source="user-prompt-hook")
        if _reg_result.get("ok"):
            auto_goal_guide = "\\n\\n" + _reg_result["systemMessage"].replace("\n", "\\n")
        elif _reg_result.get("existing_goal_id"):
            # 중복 — 기존 goal 재언급
            auto_goal_guide = (
                f"\\n\\n[AUTO-GOAL 중복] 최근 1h 안 같은 요청 감지 · 기존 goal #"
                f"{_reg_result['existing_goal_id']} 이어서 진행 (중복 등재 X)"
            )
    except Exception as _age:
        # 안전 default: 실패해도 메인 흐름 영향 X
        try:
            with (root / ".claude" / "logs" / "auto-goal-register-errors.log").open("a", encoding="utf-8") as _lf:
                _lf.write(f"[{int(__import__('time').time())}] {type(_age).__name__}: {_age}\n")
        except Exception:
            pass
    ctx.mark("auto-goal-register")

    out = (
        (_tell_only_template(_template_for(root)) if is_tell_only(prompt) else _template_for(root)).replace("${PROJECT_ROOT}", msys_path(root))
        .replace("${GUIDE}", guide + auto_goal_guide)
        .replace("${SUBAGENT_GUIDE}", subagent)
        .replace("${MEMORY_GUIDE}", memory_guide)
        .replace("${ALARM_GUIDE}", "")
        .replace("${COMPACT_GUIDE}", "")
    )
    # 원본은 JSON 텍스트를 직접 조립해 stdout 으로 냈다 — 같은 방식으로 해석 (깨지면 평문 취급)
    try:
        return json.loads(out)["hookSpecificOutput"]["additionalContext"]
    except Exception:
        return out
