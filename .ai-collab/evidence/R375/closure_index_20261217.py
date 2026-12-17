# -*- coding: utf-8 -*-
"""R375 잔여 key 판정 색인 — 원장(state.json)과 통과 게이트 결과를 읽기만 한다.
사용: python -X utf8 closure_index_20261217.py <regression-gate.<tree>.json> > closure_index_20261217.md"""
import base64, json, pathlib, sys, zlib

ROOT = pathlib.Path(__file__).resolve().parents[3]
st = json.loads((ROOT / ".ai-collab/state.json").read_text(encoding="utf-8"))
gate = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
ran = dict(x.split("\t", 1) for x in zlib.decompress(base64.b64decode(gate["node_sets"]["executed_z"])).decode("utf-8").split("\n") if "\t" in x)
seen, done = st["review_items_seen"], st["review_items_done"]
keys = [k for k, v in seen.items() if v.get("rid") == "R375" and k not in done]

# 1521b7a7 기준 → 이미 있는 시험 (이름만 적고 결과는 게이트 실행 기록에서 읽는다)
L, S, B, R, H, C = ("test_r375_1521_session_lifecycle_20261214.py", "test_r375_stop_reentry_20261215.py", "test_r338_background_wait.py",
                    "test_r335_report_mode.py", "test_hook_resource_r375.py", "test_r375_ledger_corrupt_recovery_20261213.py")
MAP = {
    "동시세션AB종료초기화": [(L, "test_session_clear_does_not_affect_other_session"), (L, "test_gate_filters_by_session_id"),
                    (L, "test_gate_other_session_only_open_passes"), (B, "test_candidate_started_by_another_session_is_not_offered")],
    "6시간활성작업": [(L, "test_stale_ledger_6h_old_unmodified_passes"), (B, "test_old_ledger_still_blocks_owner_session_but_not_others")],
    "반복해제": [(L, "test_gate_loop_exceeds_allows_stop_after_max"), (S, "test_repeat_without_progress_stops"),
             (B, "test_no_progress_is_bounded_and_progress_or_new_turn_resets")],
    "알림누락": [(B, "test_failed_cancelled_lost_notice_and_resumed_session"), (B, "test_official_background_tasks_field_preferred")],
    "필수Hook예외": [(H, "test_required_stop_gate_without_verdict_blocks_once_then_passes_with_warning")],
    "손상원장": [(L, "test_corrupt_ledger_recovered_and_preserved"), (C, "test_minor_damage_does_not_drop_items_or_reuse_id"),
             (C, "test_lone_surrogate_add_saved_not_silent_success")],
    "사용자중단승인대기": [(S, "test_user_stop_request_is_respected"), (B, "test_unrelated_session_and_user_stop_are_respected"),
                   (S, "test_p0_blocked_with_evidence_or_approval_is_not_nagged"), (R, "test_latest_user_instruction_changes_contract")],
}


def outcome(f, t):
    hit = [v for n, v in ran.items() if f"/{f}::{t}" in n and n.split("::", 1)[1].startswith(t)]
    return f"{len(hit)}건 " + "·".join(sorted(set(hit))) if hit else "실행 기록 없음"


print("# R375 잔여 판정 색인 (2026-12-17 · 긴급 지시 a5d028e4)\n")
print(f"- 생성: `closure_index_20261217.py` · 원장 = `.ai-collab/state.json` · 게이트 = tree `{gate['tree'][:12]}` ({gate['status']} · 실행 {gate['node_sets']['executed']}/계획 {gate['node_sets']['planned']})")
tot = [k for k, v in seen.items() if v.get("rid") == "R375"]
print(f"- R375 검토 항목 {len(tot)}건 = 완료 {len(tot) - len(keys)} · 잔여 {len(keys)} · 소비 가능한 승인 블록 0건 (review-approvals: 전부 «이미 사용됨·이미 완료»)")
print("- 시험 통과는 기준 합격이 아니다. 판정은 ChatGPT 독립 검토 몫이다.\n")
print("## 1. 승인 블록을 쓸 때 주의 — 기준 이름이 갈라진 key\n")
print("원장의 요구 이름(`review_items_required`)과 근거가 기록된 이름이 다르다. 승인 블록은 **요구 이름과 기록된 이름을 모두** 담아야 소비된다"
      "(`_approval_signals`: miss = (기록 ∪ 요구) − 승인).\n")
print("| key | 승인 블록에 넣을 이름 전부 | 이 중 근거 기록이 없는 요구 이름 |\n|---|---|---|")
n = 0
for k in sorted(keys):
    req = (st["review_items_required"].get(k) or {}).get("names") or []
    cr = st["review_items_criteria"].get(k) or {}
    miss = [x for x in req if x not in cr]
    if miss:
        n += 1
        print(f"| {k} | {' · '.join(sorted(set(req) | set(cr)))} | {' · '.join(miss)} |")
print(f"\n합계 {n}건.\n")
print("## 2. 잔여 key 별 상태\n")
print("| key | 충족 | 판정 요청됨 | 대기 | 외부 차단 | 남은 기준 |\n|---|---|---|---|---|---|")
for k in sorted(keys):
    cr = st["review_items_criteria"].get(k) or {}
    sub = [x for x, v in cr.items() if v.get("state") == "pending" and "판정 요청" in str(v.get("evidence"))[:60]]
    pen = [x for x, v in cr.items() if v.get("state") == "pending" and x not in sub]
    ver = [x for x, v in cr.items() if v.get("state") == "verified"]
    ext = [x for x, v in cr.items() if v.get("state") == "external_blocked"]
    print(f"| {k[:8]} | {len(ver)} | {len(sub)} | {len(pen)} | {len(ext)} | {' · '.join(sub + pen + ext)} |")
print("\n## 3. 1521b7a7 기준 7개 → 시험 → 게이트 실행 결과\n")
print("2331 판정의 «최신 실행 결과 연결» 잔여를 채운다. 결과 열은 위 게이트의 실행 nodeid 목록에서 읽었다.\n")
print("| 기준 | 시험 | 결과 |\n|---|---|---|")
for c, ts in MAP.items():
    for f, t in ts:
        print(f"| {c} | `{f}::{t}` | {outcome(f, t)} |")
print("\n미충족으로 남긴 것: 실제 Windows 화면에서 «보고→잔여 실행→검증→완료» 흐름과 상태줄 대조(화면 캡처 차단 · b30b3fbf 와 같은 조건), "
      "시간·CPU·RAM·토큰 전후 실측(게이트가 없는 구간 필요).")
