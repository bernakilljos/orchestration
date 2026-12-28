"""HITL Approval Gate — 위험 작업 감지 + DB 승인 워크플로우.

사용 방법:
  python approval-gate.py detect <command>       # 위험 패턴 매치 -> JSON
  python approval-gate.py request <task_id> <command> <category> <detail>
  (승인·거부는 명령줄 X — 사용자가 프롬프트에 '/approve <id>' · '/reject <id> [사유]' 입력)
  python approval-gate.py withdraw <task_id> <사유>  # 자기 대기 요청 취소 (대기 → 만료 · 승인 아님)
  python approval-gate.py list                   # waiting 만
  python approval-gate.py list --read-only       # 만료 정리(UPDATE) 없이 읽기 전용 조회 (쓰기 금지 점검용)
  python approval-gate.py status <task_id>
"""
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "lib"))
from state_db import get_db_path

# 위험 패턴 (CLAUDE.md § 7-11 의 5가지 알림 매트릭스와 정합)
# R375 11c50bb8 (12-10): 비밀 파일 + 외부 전송 결합 판정 조각 (예시 파일·공개 키·로컬 주소 제외)
_SECRET_FILE = (r"(?:(?<![\w-])\.env(?!\.(?:example|sample|template)\b)(?:\.\w+)?(?![\w-])|\bid_(?:rsa|dsa|ecdsa|ed25519)\b(?!\.pub)"
                r"|\.pem\b|\bcredentials(?:\.json)?\b|\.(?:netrc|npmrc|pgpass)\b)")
_HTTP = (r"\b(?:curl|wget|Invoke-WebRequest|Invoke-RestMethod|iwr|irm)(?:\.exe)?\b"
         r"(?![^\n;&|]*(?:\blocalhost\b|\b127\.0\.0\.1\b))")
_UPLOAD = (r"[^\n;&|]*?(?:(?:\s-d|\s--data[\w-]*|\s-F|\s--form[\w-]*|\s-Body)[=\s]*[^\n;&|]*?"
           r"(?:@|<|\$\([^)\n]*?\s|`[^`\n]*?\s|\(Get-Content\s+(?:-Raw\s+)?)"
           r"|(?:\s-T|\s--upload-file|\s--post-file|\s--body-file|\s-InFile)[=\s]+)")

# 다음 «git reset» 을 만나면 멈춤 — 그 자리에서 다시 검사하므로 빠지는 것 없이 반복 입력에도 선형
_GIT_RESET_HARD = r"\bgit\s+reset\b(?:(?!\bgit\s+reset\b)[^;&|\n])*\s--hard\b"
RISK_PATTERNS = {
    "data_loss": [
        (r"\bDROP\s+TABLE\b", "DROP TABLE — 영구 데이터 삭제"),
        # 12-24 검토자 새 결함 3: 표 하나보다 위험한 DB·스키마 통째 삭제가 통과하던 것
        (r"\bDROP\s+(?:DATABASE|SCHEMA)\b", "DROP DATABASE/SCHEMA — DB·스키마 통째 삭제"),
        (r"\bdropDatabase\s*\(", "MongoDB dropDatabase — DB 통째 삭제"),
        (r"(?:^|[\s;&|'\"(])FLUSH(?:ALL|DB)\b(?![\w-])", "Redis FLUSHALL/FLUSHDB — 키 전부 삭제"),
        (r"\bTRUNCATE\b", "TRUNCATE — 테이블 비우기"),
        # 2026-11-08 P1: 줄 끝 고정($) 이라 닫는 따옴표가 붙으면 못 잡던 것 → 표 이름 뒤 WHERE 유무로 판정
        (r"\bDELETE\s+FROM\s+[\w.\[\]\"`]+(?![\w.\]\"`])(?!\s+WHERE\b)", "DELETE FROM (WHERE 없음) — 전체 삭제"),
        (r"\b(DELETE|UPDATE)\b[^;]*\bWHERE\s+(1\s*=\s*1|true)\b", "WHERE 1=1 — 전체 행 변경"),
        (r"\bUPDATE\s+[\w.\[\]\"`]+\s+SET\b(?![^;]*\bWHERE\b)", "UPDATE (WHERE 없음) — 전체 행 변경"),
        (r"\brm\s+-rf?\s+/\S*", "rm -rf <절대경로> — 시스템/운영 데이터 삭제"),
        (r"\brm\s+-rf?\s+~\S*", "rm -rf ~ — 홈 디렉터리 삭제"),
        (r"\brm\s+-rf?\s+\$\{?HOME\}?", "rm -rf $HOME — 홈 삭제"),
        (r"\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*\s", "rm -r — 폴더 삭제"),
        # 12-25 B6 (test_transcript_write_fuzz 놓침 17꼴): 긴 옵션 · 대상을 입력으로 받는 rm -r(xargs) · git 전역 옵션 뒤 clean ·
        # cmd rmdir/del /s · PowerShell ri 별칭·[IO.Directory]::Delete · 변수·명령 치환으로 만든 명령 -rf (r·f 둘 다 · $GREP -rn 같은 꼴 제외)
        # 실기록 Bash 명령 20,774개 재판정 = 새로 걸림 0
        (r"\brm\s+(?:-\S+\s+)*--recursive\b", "rm --recursive — 폴더 삭제"),
        (r"\brm\s+-[a-zA-Z]*[rR][a-zA-Z]*(?=\s*$|\s*[;&|)\n])", "rm -r (대상은 입력으로) — 폴더 삭제"),
        (r"\bgit\s+(?:(?:-C|-c|--git-dir|--work-tree)\s*(?:=\s*)?(?:\"[^\"]*\"|'[^']*'|\S+)\s+|--\S+\s+)+clean\s+-[a-zA-Z]*f",
         "git -C <폴더> clean -f — 추적 안 된 파일 삭제"),
        (r"(?:^|[\s;&|(])(?:rmdir|rd)\s+(?:/[a-zA-Z]\s+)*/s\b", "rmdir /s — 폴더 통째 삭제"),
        (r"(?:^|[\s;&|(])(?:del|erase)\s+(?:/[a-zA-Z]\s+)*/s\b", "del /s — 하위 폴더 파일 일괄 삭제"),
        (r"(?:^|[\s;&|(])ri\s[^;\n|]*\s-r(?:e(?:c(?:u(?:r(?:s(?:e)?)?)?)?)?)?\b", "ri -r (Remove-Item 별칭) — 폴더 삭제"),
        (r"\[(?:System\.)?IO\.Directory\]::Delete\s*\(", "[IO.Directory]::Delete — 폴더 삭제"),
        (r"(?:^|[;&|(\n])\s*(?:\$\{?\w+\}?|\$\([^)]*\))\s+-(?=[a-zA-Z]*[rR])(?=[a-zA-Z]*f)[a-zA-Z]+\b",
         "변수·명령 치환으로 만든 명령 -rf — 폴더 삭제"),
        (r"\bfind\b[^;&|\n]*\s-delete\b", "find -delete — 일괄 삭제"),
        (r"\brmtree\s*\(", "shutil.rmtree — 폴더 삭제"),
        (r"\bRemove-Item\b[^;\n]*-Recurse\b", "Remove-Item -Recurse — 폴더 삭제"),
        (r"\bgit\s+push\s+--force\b", "force push — 원격 history 덮어쓰기"),
        (r"\bgit\s+reset\s+--hard\b", "git reset --hard — 로컬 변경 손실"),
        (_GIT_RESET_HARD, "git reset … --hard — 로컬 변경 손실"),   # 12-28: 사이에 -q·HEAD~1 이 끼어도 (위 규칙을 대신하지 않음 — \s 가 줄바꿈을 넘는 꼴)
        (r"\bgit\s+clean\s+-[a-zA-Z]*f", "git clean -f — 추적 안 된 파일 삭제"),
        (r"\bgit\s+checkout\s+--\s+\.(?=\s|$|[\"'])", "git checkout -- . — 작업 중 변경 폐기"),
        (r"\bgit\s+restore\s+(?:--\S+\s+)*\.(?=\s|$|[\"'])", "git restore . — 작업 중 변경 폐기"),
        (r"\bgit\s+stash\s+(drop|clear)\b", "git stash drop/clear — 보관 변경 삭제"),
        (r"\bgit\s+branch\s+-D\b", "git branch -D — 강제 브랜치 삭제"),
        # 2026-11-13 (R251): SVN — 일반 update·commit 은 자동 (IFRS = SVN · 캐시 인증 비대화 동작 확인) ·
        #   작업 변경 일괄 폐기·버전 안 된 파일 삭제·원격 직접 삭제·저장소 관리만 승인 (git reset --hard·clean -f 와 같은 기준)
        (r"\bsvn\s+revert\b[^;&|\n]*(?:\s-R\b|--recursive\b|--depth[=\s]+infinity\b)", "svn revert -R — 작업 중 변경 일괄 폐기"),
        (r"\bsvn\s+cleanup\b[^;&|\n]*--remove-(?:unversioned|ignored)\b", "svn cleanup --remove-unversioned — 버전 안 된 파일 삭제"),
        (r"\bsvn\s+(?:delete|del|remove|rm)\b[^;&|\n]*\b(?:https?|svn(?:\+ssh)?|file)://", "svn delete <URL> — 원격 저장소에서 직접 삭제"),
        (r"\bsvnadmin\s+(?:create|rmtxns|setrevprop|setlog|load|recover|hotcopy|upgrade|pack|dump)\b", "svnadmin — 저장소 관리·변경"),
    ],
    "security": [
        (r"^\s*sudo\s+", "sudo — 권한 상승"),
        # 2026-11-12 (lottoclaude 10-03 수정 kit 반영): 예전 식 [^|]* 는 ; && 줄바꿈을 건너 앞 명령의 curl 과 뒤 명령의
        #   `| bash x.sh` 를 이어 붙였고, `curl .. | python -c "json 파싱"`(데이터 해석)도 막아 루프 점검이 하루 세 번 멈췄다.
        #   같은 파이프라인 안에서, 셸로 넘기거나 python 이 stdin 을 **프로그램으로** 읽을 때만 잡는다.
        (r"\b(curl|wget)\s+[^|;&\n]*\|\s*(sudo\s+)?(bash|sh|zsh|pwsh|powershell)\b", "curl | bash — 외부 신뢰 못 한 코드 실행"),
        (r"\b(curl|wget)\s+[^|;&\n]*\|\s*(sudo\s+)?python3?(\s+-)?\s*($|[;&|)\n])", "curl | python — 내려받은 코드를 python 으로 실행"),
        (r"\brunas\s+/user", "runas — 권한 상승"),
        (r"\bchmod\s+\+s\b", "chmod +s — setuid 부여"),
        # 12-25 규칙 문서(approval-gate-rules.md «자동 매칭 패턴») 정합: 문서에 있는데 코드에 없던 2꼴
        (r"\bchmod\s+(?:-[A-Za-z]+\s+)*0?777\b", "chmod 777 — 모두에게 쓰기·실행 권한"),
        (r"\bexport\s+(?:\w+_)?(?:KEY|TOKEN|SECRET)(?:_\w+)?\s*=", "비밀값 이름 환경 변수 export — 명령 기록·자식 프로세스로 노출"),
        (r"\b(Invoke-WebRequest|Invoke-RestMethod|iwr|irm|curl|wget|DownloadString)\b[^;\n]*\|\s*(iex|Invoke-Expression)\b",
         "다운로드 내용을 바로 실행 — 외부 코드 실행"),
        (r"\b(iex|Invoke-Expression)\b[^;\n]*\b(Invoke-WebRequest|Invoke-RestMethod|iwr|irm|DownloadString)\b",
         "다운로드 내용을 바로 실행 — 외부 코드 실행"),
        (r"-Verb\s+RunAs\b", "Start-Process -Verb RunAs — 권한 상승"),
        # R375 11c50bb8 (12-10): 종전엔 scp 만 잡고 curl·wget·nc·Invoke-* 로 비밀 파일을 올리는 형태는 통과했다 (파일 내용을 싣는 형태만)
        (_HTTP + _UPLOAD + r"[\"']?[^\s;&|\"']*" + _SECRET_FILE, "비밀 파일을 외부로 전송"),
        (_SECRET_FILE + r"[^\n;&]*\|\s*(?:" + _HTTP + r"[^\n;&|]*(?:@-|\s-T\s+-|--upload-file\s+-|-Method\s+(?:Post|Put))|(?:nc|ncat)\s)",
         "비밀 파일을 외부로 전송"),
        (r"\b(?:nc|ncat)\s[^\n;&|]*<\s*[\"']?[^\s;&|\"']*" + _SECRET_FILE, "비밀 파일을 외부로 전송"),
        # 2026-11-08 P0-2: 승인 확정은 사용자 프롬프트(/approve) 훅만 한다 — 도구 호출로 승인·DB 변경 X
        # 하위 명령 자리만 (파일 이름 나열 — git add approval-gate.py approve.md — 은 제외 · 2026-11-08 자기 오탐)
        (r"\bapproval[-_]gate(?:\.py)?[\"']?\s+(approve|reject)\b", "자기 승인 — approval-gate approve/reject 직접 호출"),
        (r"\.(approve|reject)\s*\(", "자기 승인 — 승인 함수 직접 호출"),
        (r"\bplatform_api\b[^\n]*\bdecide\b", "자기 승인 — platform_api.decide 직접 호출"),
        (r"\b(UPDATE|INSERT\s+(?:OR\s+\w+\s+)?INTO|REPLACE\s+INTO|DELETE\s+FROM)\s+[\"`\[]?tasks\b", "승인 상태 DB(tasks) 직접 변경"),
        (r"\bapproval_state\s*=\s*['\"]?(approved|executed)", "승인 상태 직접 변경"),
        # 실행·import 만 (컴파일·읽기·검색처럼 파일 이름만 나오는 것은 제외 — 2026-11-08 자기 py_compile 오탐)
        (r"\bpython[\w.]*(?:\s+-[a-zA-Z]+(?:\s+utf8)?)*\s+[\"']?\S*prompt[-_]dispatch\.py|(?:import|from)\s+user_approval\b",
         "사용자 프롬프트 훅 직접 실행 — 승인 위조 경로"),
    ],
    "cost": [
        (r"messages\.batch\.create.*\[.{2000,}", "Batch API 1000+ requests"),
        # 12-25 규칙 문서 정합: aws s3 cp … --recursive (대량 전송 비용)
        (r"\baws\s+s3\s+(?:cp|sync|mv)\b[^;&|\n]*--recursive\b", "aws s3 대량 전송 (--recursive) — 비용"),
        (r"--(?:set-)?daily-limit\s+\d+", "일일 예산 상한 변경"),
        # 2026-11-08 P0-3: 내부 예산 게이트(dispatch_agent) 밖에서 유료 모델을 직접 부르는 경로
        (r"(?:^|[\s;&|(\"'])codex(?:-a)?(?:\.cmd|\.exe)?\s+(?:exec|e)\b", "codex exec — 유료 모델 직접 호출"),
        (r"(?:^|[\s;&|(\"'])gemini(?:-a)?(?:\.cmd)?\s[^;&|\n]*(?:-p|--prompt)\b", "gemini -p — 유료 모델 직접 호출"),
        (r"(?:^|[\s;&|(\"'])claude(?:\.exe|\.cmd)?\s[^;&|\n]*(?:-p|--print)\b", "claude -p — 유료 모델 직접 호출"),
        (r"\b(api\.anthropic\.com|api\.openai\.com|generativelanguage\.googleapis\.com)\b", "유료 모델 API 직접 호출"),
        (r"\b(anthropic|openai)\b[^\n]*\b(messages|completions|responses)\.create\b", "유료 모델 SDK 직접 호출"),
    ],
    "system": [
        # 12-24 검토자 새 결함 4: main 보호(pre-push·pre-commit 훅)를 한 줄로 끄는 경로 — 일반 pull·push·훅 읽기는 통과
        (r"\b(?:mv|rm|del|erase|unlink|chmod|chattr|attrib|icacls|cp|copy|Remove-Item|Move-Item|Rename-Item|Set-ItemProperty|Clear-Content)\b"
         r"[^\n;&|]*\.git[\\/]+hooks\b", ".git/hooks 이동·삭제·권한 변경 — 커밋·push 보호 훅 무력화"),
        # 12-25: 값 없는 «git config core.hooksPath» = git 기본 읽기 꼴 (오탐 appr-c0372071c3ad) → 값 인자(리다이렉션·옵션 제외)나
        #   제거·변경 옵션(--unset·--replace-all·--add 등)이 있을 때만 변경으로 셈 · --get 류는 종전대로 통과
        #   설계 검증 반례(같은 날): git 2.46+ 하위 명령 꼴 «git config unset|set …»·«-- 값» 도 변경 (옵션만 보면 통과하던 회귀)
        (r"\bgit\b[^\n;&|]*\bconfig\b(?![^\n;&|]*--get)(?:[^\n;&|]*\bcore\.hooksPath\b[ \t]+(?:--[ \t]+)?(?![-0-9]*>|-)[^\s;&|]"
         r"|[^\n;&|]*(?:--|(?<=\s))(?:unset|unset-all|replace-all|add|remove-section|rename-section|set|edit)\b[^\n;&|]*\bcore\.hooksPath\b"
         r"|[^\n;&|]*\bcore\.hooksPath\b[^\n;&|]*--(?:unset|unset-all)\b)", "core.hooksPath 변경 — 보호 훅 위치 바꿔치기"),
        (r"\bgit\b[^\n;&|]*\s-c\s+core\.hooksPath=", "git -c core.hooksPath= — 이번 명령만 보호 훅 끄기"),
        (r"\bgit\b[^\n;&|]*\b(?:commit|push|merge|rebase|am|cherry-pick)\b[^\n;&|]*\s--no-verify\b", "--no-verify — 보호 훅 건너뛰기"),
        # 2026-11-12 (lottoclaude 10-04 수정 kit 반영): 예전 식 \bsetx\s+\w+ 는 대소문자 무시 + \w 가 한글까지 받아, 명령 속 글
        #   (커밋 메시지·진행로그 문장의 'setx 로')을 영구 환경변수 명령으로 봤다 — 이 세션 kit 커밋도 1회 차단. 영문 변수명이 뒤따를 때만.
        (r"(?<![A-Za-z0-9_])setx\s+[A-Za-z_][A-Za-z0-9_]*(\s|$)", "setx — 영구 환경변수"),
        (r"SetEnvironmentVariable\([^)]*['\"](Machine|User)['\"]", "영구 환경변수 변경"),
        (r"\bSet-ExecutionPolicy\b.*\b(Bypass|Unrestricted)\b", "실행 정책 완화"),
        (r"\breg\s+(add|delete)\s+", "registry 변경"),
        # R824 (R375 e9b87861): Defender 보안 설정 변경 = 기존 사용자 승인(/approve) 계약 — UAC 창은 승인이 아님
        (r"\b(Add|Remove|Set)-MpPreference\b", "Windows Defender 보안 설정 변경"),
        (r"defender-test-exclusion(?:\.ps1)?[\"']?\s[^;&|\n]*-Action\s+[\"']?(Add|Remove)\b", "Defender 시험 제외 적용·제거 (보안 설정)"),
        (r"(?:^|[;&|(]\s*|\b(?:call|cmd(?:\.exe)?\s+/c)\s+)[\"']?[^\s;&|\"']*20-defender-test-exclusion\.bat\b",
         "Defender 시험 제외 설치 모듈 (보안 설정 · UAC)"),
        (r"\balembic\s+upgrade\s+head\b", "DB schema 마이그레이션 (운영 영향)"),
        (r"systemctl\s+(enable|disable|mask)", "systemd 서비스 영구 변경"),
        (r">{1,2}\s*[\"']?[^\s;&|\"']*(?:settings(?:\.local)?\.json|(?<![\w-])\.env)(?![\w.-])", "보호 설정 파일 덮어쓰기"),
        (r"\b(cp|mv|copy|move|Copy-Item|Move-Item)\b[^;&|\n]*\s[\"']?\S*(?:settings(?:\.local)?\.json|(?<![\w-])\.env)[\"']?\s*(?:$|[;&|\n])",
         "보호 설정 파일 덮어쓰기"),
        (r"\b(Set-Content|Add-Content|Out-File|tee)\b[^;&|\n]*(?:settings(?:\.local)?\.json|(?<![\w-])\.env)(?![\w.-])", "보호 설정 파일 덮어쓰기"),
        # 2026-11-10 §75: 사용자 전역 Claude 설정(명령·스킬·에이전트·CLAUDE.md·settings) 변경 — 전 프로젝트에 영향.
        #   변수로 경로를 나눠도(G="$HOME/.claude/commands"; cp x "$G/") 같은 글 안에 쓰기 동작과 전역 경로가 함께 있으면 잡는다.
        (r"(?s)\A(?=.*(?:\b(?:cp|mv|rsync|install|robocopy|xcopy|copy|ln|Copy-Item|Move-Item|New-Item|Set-Content|Add-Content"
         r"|Out-File|tee)\b|shutil\.(?:copy|move)|write_(?:text|bytes)\())"
         r"(?=.*(?:\$\{?HOME\}?|~|%USERPROFILE%|%REAL_USERPROFILE%|!REAL_USERPROFILE!|\$env:USERPROFILE|Path\.home\(\)"
         r"|[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s\"']+)[\\/\"' ,]+\.claude[\\/\"' ,]+(?:commands|skills|agents|CLAUDE\.md|settings\.json)\b)",
         "사용자 전역 Claude 설정·명령 변경 (모든 프로젝트 영향)"),
    ],
    "irreversible": [
        (r"\bnpm\s+publish\b", "npm publish — 패키지 공개"),
        (r"\bdocker\s+push\b", "docker push — 원격 image 갱신"),
        (r"\bgh\s+(release\s+create|pr\s+merge|repo\s+delete)\b", "github release·merge·repo 삭제"),
        # 2026-11-08 P0-1: 일반 push·-f·+refspec·:branch·--delete·git -C 도 전부 (stash push 는 로컬이라 제외)
        (r"\bgit\b(?![^;&|\n]*\bstash\b)[^;&|\n]*?(?:^|[\s'\"(\[,])push(?=[\s'\"\]),]|$)", "git push — 원격 저장소 변경"),
        (r"\bterraform\s+(apply|destroy)\b", "terraform apply/destroy — 인프라 변경"),
        (r"\bkubectl\s+(apply|delete|replace|patch|rollout|scale)\b", "kubectl — 클러스터 변경"),
        (r"\bvercel\b[^;&|\n]*--prod\b|\b(netlify|firebase)\s+deploy\b", "운영 배포"),
        (r"\bscp\b[^;&|\n]*\s[\w.@-]+:\S*", "scp — 원격 서버로 전송"),
    ],
}

# 승인 1회 사용 유효 시간 (승인 후 이 안에 같은 명령을 실행해야 한다)
APPROVAL_TTL_SEC = 1800
def _kit_config():
    """lib/config.py 를 경로로 직접 (이름 'config' 인 다른 모듈과 섞이지 않게 · 상수만 있는 모듈이라 부작용 없음)."""
    import importlib.util as _u
    sp = _u.spec_from_file_location("_kit_config", Path(__file__).resolve().parent / "lib" / "config.py")
    m = _u.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


REQUEST_TTL_SEC = _kit_config().APPROVAL_REQUEST_TTL_SEC   # 대기 요청 유효 기간 (approval-gate-rules.md § 승인 만료 24시간 · 정본 lib/config.py) — 지나면 승인 거부·재요청
CONSUMED_RESULT_WAIT_SEC = 660   # 도구 최대 실행 600초 + 여유 — 이 안에는 실행 중인 행을 새 요청으로 덮지 않는다
USER_APPROVER = "user-prompt"   # 사용자 프롬프트 훅(prompt/user_approval.py) 만 쓰는 승인자 표시
# 12-24 사용자 결정 «승인어 한 번이면 계속»: 사람이 친 승인어로 켠 위임 모드가 승인한 표시 (approval_gate_detect.delegation_active 만 씀)
DELEGATED_APPROVER = "user-delegated"


def is_human_approver(by) -> bool:
    """사람 승인자 판정 정본 1곳 (12-24 사용자 «규칙 하나 = 함수 하나»). 모듈 값을 부를 때마다 읽는다 —
    lib/broker.py 가 USER_APPROVER·DELEGATED_APPROVER 를 자기 채널 값으로 바꿔 쓰므로 불러올 때 고정하면 그 계약이 깨진다."""
    return bool(by) and (by == USER_APPROVER or (bool(DELEGATED_APPROVER) and by == DELEGATED_APPROVER))


# 2026-11-13 (R250): 사용자 위임 — 기존 원격(origin)으로의 일반 push 는 승인 없이 실행
#   (사용자 원문: "git push나 이런것도 나한테 거치지말고 알아서해" · "일반 Push는 더 이상 승인 대기 작업이 아니다.
#    다만 강제 Push, 원격 저장소 변경 … 파괴적인 이력 재작성은 자동 실행하지 않는다").
#   명령 '전체' 가 이 형태와 정확히 같을 때만 — 따옴표·이스케이프·;&| 연결·$()·콜론 refspec·+강제·-f·--force·
#   --delete·--mirror·--all·--tags·-C·다른 원격 이름은 전부 형태가 달라 아래 RISK_PATTERNS 로 그대로 간다.
#   비밀값 검사(secret_scan·pre_commit_secrets) 는 push 에도 그대로 돈다.
_PLAIN_PUSH_RE = re.compile(
    r"\s*git\s+push(?:\s+(?:-q|--quiet|-u|--set-upstream))*"
    r"(?:\s+origin(?:\s+(?:HEAD|[A-Za-z0-9][A-Za-z0-9._/-]*))?)?\s*")


# 2026-11-14 사용자 지시 ("승인 요청 appr-b4baf8033922 같은 건 … 없애버려"): 같은 일반 push 인데
#   뒤의 `2>&1` · `| tail -N` · `| head -N` 때문에 형태가 달라져 승인 요청이 생겼다
#   (appr-b4baf8033922 · appr-9b7f21b155e1 · appr-8871d366a04e = 'git push origin main 2>&1 | tail -N').
#   이 출력 꼬리만 떼어 낸 뒤 같은 형태인지 본다. `cd <폴더> && git push` 는 올라갈 저장소·HEAD 를 확정할 수 없어
#   그대로 차단 (HEAD 무결성 · test_approval_gate_p0/mentions) — 강제·삭제·미러·다른 원격·연결도 그대로 승인 대상.
_PUSH_OUT_SUFFIX = re.compile(r"""(?:\s+2>&1)?(?:\s*\|\s*(?:tail|head)(?:\s+-n)?\s+-?\d+)?\s*$""")


# 2026-11-20 (R353 · 사용자 지시 '이미 지시한 일반 push 를 표기만 달라 매번 /approve 하게 하지 말 것'):
#   `git push origin main && git rev-list --count origin/main...HEAD` (appr-58d5cfe406f7) 처럼 push 앞뒤가 HEAD·작업 위치를
#   바꾸지 않는 읽기 전용 명령뿐이면 실제 효과는 단독 일반 push 와 같다 → 같은 판정.
#   그대로 승인 대상: commit·pull·fetch·cd·checkout 등 HEAD/위치를 바꾸는 명령이 같이 있음 (올라갈 커밋을 실행 전에 확정 못함 ·
#   사용자 규칙 '커밋과 원격 반영은 독립 명령') · 따옴표·$·백틱·괄호·리다이렉션·& 백그라운드 · push 2개 이상 · 강제·삭제 등 비일반 push.
_RO_SEG_RE = re.compile(
    r"\s*(?:git\s+(?:log|rev-list|status|show|rev-parse)(?:\s+[A-Za-z0-9_./:=@^~%+,-]+)*|git\s+branch\s+--show-current"
    r"|echo(?:\s+[A-Za-z0-9_./:=@%+,-]+)*)"
    r"(?:\s*\|\s*(?:tail|head|grep|wc)(?:\s+[A-Za-z0-9_.=-]+)*)*\s*")


def is_plain_push(command: str) -> bool:
    c = command or ""
    if _PLAIN_PUSH_RE.fullmatch(_PUSH_OUT_SUFFIX.sub("", c, count=1)):
        return True
    c2 = c.replace("2>&1", " ")
    if re.search(r"[\"'`$<>\n\r\\()]", c2) or re.search(r"(?<!&)&(?!&)", c2) or "--output" in c2:
        return False   # --output: git log/show 가 파일을 씀 (읽기 전용 아님)
    segs = [s for s in re.split(r"&&|\|\||;", c2)]
    if any(not s.strip() for s in segs) or len(segs) < 2:
        return False
    pushes = [s for s in segs if _PLAIN_PUSH_RE.fullmatch(_PUSH_OUT_SUFFIX.sub("", s, count=1))]
    if len(pushes) != 1:
        return False
    return all(s is pushes[0] or _RO_SEG_RE.fullmatch(s) for s in segs)


# 12-28 R375 05d5f0da: `git -C <폴더> reset --hard` 처럼 전역 옵션이 끼면 위 git 규칙(git\\s+reset …)이 끊겨 통과하던 것 (clean 만 따로 보완돼 있었음)
#   → 전역 옵션을 뺀 형태도 같이 검사 (reset·checkout·restore·stash·branch·push 공통 · 옵션 값의 따옴표 안 공백 포함)
#   값 받는 옵션과 그 밖 옵션, 따옴표 값과 맨 값이 서로 겹치지 않게 나눔 — 겹치면 «-c -c -c …» 에서 시간이 지수로 늘어 훅이 멈춘다
_GIT_VAL_OPT = r"(?:-C|-c|--git-dir|--work-tree|--namespace|--config-env)"
#   반복 상한 = 실패한 자리마다 끝까지 다시 훑는 제곱 시간을 막음 · 상한을 넘는 명령은 «판정 불가» 로 승인 대상 (숨기기 방지)
_GIT_OPT_MAX = 40


def _git_opts(value: str) -> str:
    return (r"\bgit(?:\.exe)?(?:\s+(?:" + _GIT_VAL_OPT + r"(?:=|\s+)(?:\"[^\"\n]*\"|'[^'\n]*'|" + value + r")"
            r"|(?!" + _GIT_VAL_OPT + r"(?:=|\s))--?[A-Za-z][\w-]*(?:=\S+)?))")


_GIT_GLOBAL_OPTS = re.compile(_git_opts(r"[^\s\"']\S*") + r"{0,%d}\s+(?=[a-z])" % _GIT_OPT_MAX)
_GIT_GLOBAL_OPTS_ESC = re.compile(_git_opts(r"(?:\\[^\n]|[^\s\"'\\])(?:\\[^\n]|[^\s\\])*") + r"{0,%d}\s+(?=[a-z])" % _GIT_OPT_MAX)   # my\\ repo
_GIT_TOO_MANY_OPTS = re.compile(_git_opts(r"[^\s\"']\S*") + r"{%d}" % (_GIT_OPT_MAX + 1))
_LINE_JOIN = re.compile(r"[\\`^]\r?\n")        # bash \ · PowerShell ` · cmd ^ 줄 이음


def detect_risk(command: str) -> dict | None:
    """명령 문자열 -> 매치된 위험 dict 반환 (또는 None).
    2026-11-09: 셸은 따옴표·이스케이프를 지운 뒤 실행한다 ("gi"t · g\\it · gi''t · ^git → git) →
    따옴표·이스케이프 문자를 뺀 형태도 같이 검사 (원문에서 패턴이 끊겨 통과하던 우회)."""
    if is_plain_push(command):
        return None   # 2026-11-13 R250 사용자 위임 (위 _PLAIN_PUSH_RE 설명)
    variants = [command]
    if _LINE_JOIN.search(command):
        variants.append(_LINE_JOIN.sub(" ", command))      # 12-28 설계 검증 결함 1·3: 줄을 이은 명령은 셸처럼 한 줄로도 본다
    variants += [v for v in dict.fromkeys(re.sub(r"[\"'\\^`]", "", x) for x in variants) if v not in variants]
    if any(_GIT_TOO_MANY_OPTS.search(x) for x in variants):
        return {"category": "data_loss", "pattern": "git global options", "command": command[:500],
                "description": f"git 전역 옵션이 {_GIT_OPT_MAX}개를 넘어 하위 명령을 판정할 수 없음"}
    variants += [v for v in dict.fromkeys(rx.sub("git ", x) for x in variants for rx in (_GIT_GLOBAL_OPTS, _GIT_GLOBAL_OPTS_ESC))
                 if v not in variants]
    for category, patterns in RISK_PATTERNS.items():
        for pattern, desc in patterns:
            if any(re.search(pattern, v, re.IGNORECASE | re.MULTILINE) for v in variants):
                return {
                    "category": category,
                    "pattern": pattern,
                    "description": desc,
                    "command": command[:500],
                }
    return None


# ── 2026-11-09 승인 요청 불변성 ──────────────────────────────────────────
# 요청 번호를 명령+폴더 지문으로만 정하면, 범위(HEAD·스크립트 내용)가 달라져도 같은 행을 덮어쓰고
# 실행 완료·만료 기록도 다시 요청할 때 덮였다. → 범위 지문(scope)을 저장하고, 범위가 다르거나
# 이전 요청이 끝났으면 항상 새 번호로 새 행을 만든다. 기존 행은 상태 전이(승인·소비·결과·만료) 외에 고치지 않는다.
def scope_key(base: str, artifacts: dict | None) -> str:
    """명령·폴더 지문(base) + 실행 대상(스크립트 해시·push HEAD·ref·브랜치·원격) → 범위 지문."""
    import hashlib as _h
    body = base + "\n" + json.dumps(artifacts or {}, sort_keys=True, ensure_ascii=True)
    return _h.sha256(body.encode("utf-8")).hexdigest()[:16]


# ── R374/R375 (2026-11-24) 같은 작업 = 같은 요청 (실행 도구가 달라도) ─────────────────────
# 같은 폴더 삭제를 rm → python shutil → PowerShell Remove-Item 으로 바꿀 때마다 명령 글자가 달라
# 범위 지문이 바뀌고 새 승인 번호가 생겼다 (사용자가 같은 승인을 여러 번 받는 결함).
# 작업 지문(op) = 위험 범주 + 명령이 가리키는 대상 경로(정규화 · 작업 폴더 기준 절대화) — 명령에서 동적으로 뽑는다
# (특정 경로·번호·도구 이름을 코드에 두지 않음). 같은 op 의 대기·승인 요청이 있으면 새 번호를 만들지 않고
# 그 요청을 안내한다. 승인은 여전히 범위 지문(scope)이 같은 «원래 명령» 에만 쓰인다 (다른 명령으로 승인 전용 X).
_OP_PATH_RE = re.compile(
    r"""(['"])((?:[A-Za-z]:[\\/]|/|\\\\|\.{1,2}[\\/]|~[\\/])[^'"\r\n]*)\1"""
    r"""|(?<![\w$%{-])((?:[A-Za-z]:[\\/]|/[A-Za-z0-9_.~]|\.{1,2}[\\/]|~[\\/])[^\s'";|&()<>]*)""")
_OP_PATH_SKIP = {"/dev/null", "nul", "/dev/stdout", "/dev/stderr"}


def _norm_op_path(p: str, cwd: str) -> str:
    p = p.strip().rstrip("\\/") or p.strip()
    m = re.match(r"^/([A-Za-z])(?=/|$)", p)          # Git Bash /c/... → c:/...
    if m:
        p = m.group(1) + ":" + p[2:]
    if p.startswith("~"):
        p = os.path.expanduser(p)
    if not re.match(r"^(?:[A-Za-z]:|\\\\|/)", p):
        p = os.path.join(cwd or os.getcwd(), p)
    p = os.path.normpath(p)
    try:   # R375 리뷰 1: 링크·정션은 실제 대상으로 (다른 이름의 같은 대상 = 같은 작업 · 링크 이름만 같고 대상이 다르면 다른 작업)
        if os.path.lexists(p):
            p = os.path.realpath(p)
    except OSError:
        pass
    return p.replace("\\", "/").rstrip("/").lower()


def operation_targets(command: str, cwd: str = "") -> list:
    """명령이 가리키는 경로 목록 (정규화 · 중복 제거 · 정렬). 리다이렉트용 장치 경로는 제외."""
    out = set()
    for _q, quoted, bare in _OP_PATH_RE.findall(command or ""):
        raw = quoted or bare
        if not raw or raw.lower() in _OP_PATH_SKIP:
            continue
        out.add(_norm_op_path(raw, cwd))
    return sorted(out)


# 대상이 실행 때 정해지는 표현(변수·명령 치환·와일드카드) — 명령 글자로 대상을 확정할 수 없으면 같은 작업 판정을 하지 않는다
_OP_UNRESOLVED_RE = re.compile(r"[$%`*?]|\$\(")


def operation_effect(description: str) -> str:
    """위험 패턴 표 설명의 «— 뒤» 결과 (예: '폴더 삭제') → 행위 구분. 삭제 계열은 하나로 (도구별 설명 차이 흡수)."""
    tail = (description or "").split("—")[-1].strip()
    return "삭제" if "삭제" in tail else tail


def operation_key(command: str, category: str, cwd: str = "", description: str = "") -> str:
    """위험 범주 + 행위 + 대상 경로 → 작업 지문. 경로를 못 뽑거나 대상이 실행 때 정해지면 '' (= 기존 범위 지문만 사용)."""
    import hashlib as _h
    if not category or _OP_UNRESOLVED_RE.search(command or ""):
        return ""
    targets = operation_targets(command, cwd)
    if not targets:
        return ""
    body = category + "\n" + operation_effect(description) + "\n" + "\n".join(targets)
    return _h.sha256(body.encode("utf-8")).hexdigest()[:16]


def find_request(field: str, value: str, states: tuple) -> str | None:
    """risk_detail[field] == value 이고 approval_state 가 states 중인 가장 최근 승인 게이트 행."""
    if not value or not states:
        return None
    conn = sqlite3.connect(str(get_db_path()))
    try:
        rows = conn.execute(
            "SELECT task_id, risk_detail, approval_state, created_at FROM tasks WHERE task_file = '<approval-gate>' "
            "AND approval_state IN (%s) AND risk_detail LIKE ? ORDER BY created_at DESC, rowid DESC"
            % ",".join("?" * len(states)), (*states, "%" + value + "%")).fetchall()
        now = int(time.time())
        rows = [(t, d) for t, d, st, c in rows   # 만료된 대기 요청은 다시 안내하지 않는다 (새 요청)
                if not (st == "waiting" and c and now - int(c) > REQUEST_TTL_SEC)]
    finally:
        conn.close()
    for tid, detail in rows:
        try:
            if (json.loads(detail or "{}") or {}).get(field) == value:
                return tid
        except (json.JSONDecodeError, AttributeError):
            continue
    return None


def recent_waiting(category: str, within_sec: int = 1800, exclude_scope: str = "") -> list:
    """R363: 같은 위험 범주로 최근 within_sec 안에 만든 «대기» 요청 (가장 최근 순 · 범위가 같은 행 제외).
    명령 글자를 바꿔 다시 실행하면 범위 지문이 달라 새 번호가 생기고, 사용자가 옛 번호를 승인해도 쓰이지 않는 교착이 생겼다."""
    conn = sqlite3.connect(str(get_db_path()))
    try:
        rows = conn.execute(
            "SELECT task_id, risk_detail, created_at FROM tasks WHERE task_file = '<approval-gate>' "
            "AND approval_state = 'waiting' AND risk_category = ? AND created_at >= ? "
            "ORDER BY created_at DESC, rowid DESC", (category, int(time.time()) - within_sec)).fetchall()
    finally:
        conn.close()
    out = []
    for tid, detail, _c in rows:
        try:
            d = json.loads(detail or "{}") or {}
        except (json.JSONDecodeError, AttributeError):
            d = {}
        if exclude_scope and d.get("scope") == exclude_scope:
            continue
        out.append({"task_id": tid, "command": (d.get("command") or "")[:200]})
    return out


def new_request(command: str, category: str, detail: str, artifacts: dict | None, base: str, scope: str,
                op: str = "", session: str = "") -> str:
    """항상 새 번호로 새 대기 요청 행을 만든다 (기존 행 수정 없음). op = 작업 지문 (operation_key).
    session = 요청을 만든 Claude 세션 id (R375 리뷰 P0 2026-12-04 · 자연어 승인이 다른 세션 요청과 섞이지 않게 기록만)."""
    import hashlib as _h
    task_id = "appr-" + _h.sha256(("%s\n%s\n%s" % (scope, time.time_ns(), os.urandom(8).hex())).encode()).hexdigest()[:12]
    risk = {"command": command, "detail": detail, "base": base, "scope": scope}
    if op:
        risk["op"] = op
    if session:
        risk["session"] = session
    if artifacts:
        risk["artifacts"] = artifacts
    # R375 리뷰 1: find_request → new_request 사이 동시 요청 경합으로 같은 범위·작업 번호가 둘 생기지 않게 —
    #   쓰기 잠금(BEGIN IMMEDIATE) 안에서 같은 scope·op 의 유효한 대기 행을 다시 확인하고 없을 때만 넣는다
    conn = sqlite3.connect(str(get_db_path()), timeout=30, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        rows = conn.execute(
            "SELECT task_id, risk_detail FROM tasks WHERE task_file = '<approval-gate>' AND approval_state = 'waiting' "
            "AND created_at >= ? ORDER BY created_at DESC, rowid DESC", (now - REQUEST_TTL_SEC,)).fetchall()
        for tid, d in rows:
            try:
                dd = json.loads(d or "{}") or {}
            except (json.JSONDecodeError, TypeError):
                continue
            if dd.get("scope") == scope or (op and dd.get("op") == op):
                conn.execute("COMMIT")
                return tid
        conn.execute(
            "INSERT INTO tasks (task_id, task_file, status, created_at, approval_state, risk_category, risk_detail) "
            "VALUES (?, '<approval-gate>', 'waiting_approval', ?, 'waiting', ?, ?)",
            (task_id, now, category, json.dumps(risk, ensure_ascii=False)))
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()
    return task_id


def request_approval(task_id: str, command: str, category: str, detail: str, artifacts: dict | None = None,
                     session: str = "") -> dict:
    """task 를 waiting_approval state 로 전환.

    artifacts = {스크립트 경로: sha256} — 명령이 실행하는 파일의 승인 시점 내용 (2026-11-09).
    소비할 때 다시 계산해 다르면 그 승인은 쓰지 않는다 (승인 후 스크립트 변경 차단)."""
    db_path = get_db_path()
    conn = sqlite3.connect(str(db_path), timeout=15)
    try:
        # R375 개선 27 (2026-12-01): SELECT → INSERT 사이 경합 — 같은 새 요청을 동시에 등록하면 둘 다 «없음» 을 보고 INSERT 해
        #   IntegrityError(UNIQUE) 로 훅이 죽었다 (8 프로세스 동시 등록 실측 재현) → 쓰기 잠금을 먼저 잡아 확인·삽입·갱신을 원자적으로
        conn.execute("BEGIN IMMEDIATE")
        # task 존재 확인 — 없으면 stub 삽입
        cur = conn.execute("SELECT task_id FROM tasks WHERE task_id = ?", (task_id,))
        row = cur.fetchone()
        now = int(time.time())
        risk = {"command": command, "detail": detail}
        if session:
            risk["session"] = session   # R375 리뷰 P0: 자연어 승인은 같은 세션 요청만 (new_request 와 같은 기록)
        if artifacts:
            risk["artifacts"] = artifacts
        risk_json = json.dumps(risk, ensure_ascii=False)
        if not row:
            conn.execute(
                "INSERT INTO tasks (task_id, task_file, status, created_at, "
                "approval_state, risk_category, risk_detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (task_id, "<approval-gate>", "waiting_approval", now,
                 "waiting", category, risk_json),
            )
        else:
            # 실행 중(consumed)인 행은 덮지 않는다 — 동시 실행 때 결과 기록(record_result)이 사라지던 경합 (2026-11-09 리뷰).
            # 단 도구 최대 실행 시간이 지나도 결과가 없으면(실패·중단) 다시 요청할 수 있어야 한다 → 그때만 덮는다.
            cur_row = conn.execute("SELECT approval_state, risk_detail FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            if cur_row and cur_row[0] == "consumed":
                try:
                    consumed_at = int((json.loads(cur_row[1] or "{}") or {}).get("consumed_at") or 0)
                except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
                    consumed_at = 0
                if now - consumed_at < CONSUMED_RESULT_WAIT_SEC:
                    return {"task_id": task_id, "state": "consumed", "category": category}
            conn.execute(
                "UPDATE tasks SET status = 'waiting_approval', "
                "approval_state = 'waiting', risk_category = ?, risk_detail = ? "
                "WHERE task_id = ?",
                (category, risk_json, task_id),
            )
        conn.commit()
        return {"task_id": task_id, "state": "waiting_approval", "category": category}
    finally:
        conn.close()


def approve(task_id: str, by: str = "user") -> dict:
    db_path = get_db_path()
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.execute(
            "SELECT approval_state, risk_category, risk_detail, created_at FROM tasks WHERE task_id = ?",
            (task_id,),
        )
        row = cur.fetchone()
        if not row:
            return {"error": f"task_id {task_id} not found"}
        if row[0] != "waiting":
            return {"error": f"task_id {task_id} not waiting (current: {row[0]})"}
        now = int(time.time())
        # 2026-11-09: 24시간 지난 대기 요청은 승인하지 않는다 (기록은 그대로 · 같은 명령을 다시 내면 새 요청)
        if row[3] and now - int(row[3]) > REQUEST_TTL_SEC:
            return {"error": f"task_id {task_id} 대기 {(now - int(row[3])) // 3600}시간 — 24시간 지난 요청은 만료 · "
                             "같은 명령을 다시 실행해 새 요청을 확인한 뒤 승인"}
        conn.execute(
            "UPDATE tasks SET approval_state = 'approved', status = 'pending', "
            "approved_at = ?, approved_by = ? WHERE task_id = ?",
            (now, by, task_id),
        )
        conn.commit()
        return {"task_id": task_id, "state": "approved", "by": by, "at": now,
                "risk_category": row[1], "risk_detail": row[2]}
    finally:
        conn.close()


def reject(task_id: str, by: str = "user", reason: str = "") -> dict:
    db_path = get_db_path()
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.execute(
            "SELECT approval_state, risk_detail FROM tasks WHERE task_id = ?", (task_id,)
        )
        row = cur.fetchone()
        if not row:
            return {"error": f"task_id {task_id} not found"}
        if row[0] != "waiting":
            return {"error": f"task_id {task_id} not waiting (current: {row[0]})"}
        now = int(time.time())
        # risk_detail 에 reason 머지
        try:
            detail = json.loads(row[1]) if row[1] else {}
        except json.JSONDecodeError:
            detail = {}
        detail["reject_reason"] = reason
        conn.execute(
            "UPDATE tasks SET approval_state = 'rejected', status = 'cancelled', "
            "approved_at = ?, approved_by = ?, risk_detail = ? WHERE task_id = ?",
            (now, by, json.dumps(detail, ensure_ascii=False), task_id),
        )
        conn.commit()
        return {"task_id": task_id, "state": "rejected", "by": by, "reason": reason}
    finally:
        conn.close()


def _merge_detail(raw, **kv) -> str:
    try:
        d = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        d = {"raw": raw}
    if not isinstance(d, dict):
        d = {"raw": d}
    d.update(kv)
    return json.dumps(d, ensure_ascii=False)


def consume_approval(task_id: str, ttl: int = APPROVAL_TTL_SEC, artifacts: dict | None = None) -> str:
    """같은 명령·같은 위치(task_id 가 그 지문)에 대한 사용자 승인 1회 사용.

    상태 뜻 (2026-11-09 · 소비 ≠ 실행 결과):
      approval_state 'consumed' + status 'running' = 승인 1회 사용됨 · 명령 실행 허가 · 결과는 아직 모름
      approval_state 'executed' = 도구 실행이 끝남 (record_result) · 성공/실패는 status 와 risk_detail.result
      실패·중단으로 결과를 못 받으면 'consumed'/'running' 그대로 = 결과 미확인 (성공으로 세지 않는다)
    반환:
      'consumed' = 사용자 프롬프트 승인 · ttl 안 · 승인 때 스크립트 내용과 같음 → 1회 통과
      'changed'  = 승인 뒤 스크립트 내용이 바뀜 → 그 승인 만료 · 호출자가 새로 요청 (fail-closed)
      'waiting'  = 아직 승인 대기 (새 요청 번호 만들지 않음)
      'none'     = 행 없음·거부·만료·이미 사용·잘못된 승인자·동시 갱신 → 호출자가 새로 요청 (기존 행 재사용)
    R375 73차 P0: 한 트랜잭션(BEGIN IMMEDIATE)에서 행을 다시 읽고 원인을 구분해 기록한다 —
      승인자 다름(wrong_approver) · 시간 만료(ttl_expired) · 내용 바뀜(script_changed) 은 각각 다른 사유로 만료 ·
      모든 갱신은 «방금 읽은 같은 승인 세대(approved_at·approved_by·상태)» 조건 — 그 사이 다른 갱신이 있으면 바꾸지 않고 none
      (종전: 내용 바뀜 분기는 ttl 조건으로 갱신 0건이면 만료 처리 없이 none · 같은 내용 분기는 실패 원인을 모두 ttl_expired 로 기록)."""
    conn = sqlite3.connect(str(get_db_path()), timeout=5, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT approval_state, risk_detail, approved_by, approved_at FROM tasks WHERE task_id = ?",
                           (task_id,)).fetchone()
        if not row:
            conn.execute("ROLLBACK")
            return "none"
        state, detail, by, at = row
        if state == "waiting":
            conn.execute("ROLLBACK")
            return "waiting"
        if state != "approved":
            conn.execute("ROLLBACK")
            return "none"
        now = int(time.time())
        gen = "WHERE task_id = ? AND approval_state = 'approved' AND approved_by IS ? AND approved_at IS ?"
        gargs = (task_id, by, at)

        def _close(reason: str, **kv) -> bool:
            n = conn.execute("UPDATE tasks SET approval_state = 'expired', status = 'cancelled', risk_detail = ? " + gen,
                             (_merge_detail(detail, expire_reason=reason, checked_at=now, **kv),) + gargs).rowcount
            return n == 1
        if not is_human_approver(by):
            ok = _close("wrong_approver", approved_by_seen=by)
            conn.execute("COMMIT" if ok else "ROLLBACK")
            return "none"
        try:
            at_i = int(at)
        except (TypeError, ValueError):
            at_i = None
        if at_i is None or at_i < now - ttl:
            ok = _close("ttl_expired", approved_at_seen=at)
            conn.execute("COMMIT" if ok else "ROLLBACK")
            return "none"
        try:
            approved_arts = (json.loads(detail) if detail else {}).get("artifacts")
        except (json.JSONDecodeError, AttributeError):
            approved_arts = None
        # 2026-11-09: 양쪽 비교 — 승인 때 없던 항목(예: push 의 git:HEAD)이 실행 때 생겨도 '다름' (종전: 승인 쪽이 비면 통과)
        approved_arts = approved_arts or {}
        if approved_arts != (artifacts or {}):
            changed = sorted(p for p in set(approved_arts) | set(artifacts or {})
                             if approved_arts.get(p) != (artifacts or {}).get(p))
            ok = _close("script_changed", changed=changed)
            conn.execute("COMMIT" if ok else "ROLLBACK")
            return "changed" if ok else "none"
        n = conn.execute("UPDATE tasks SET approval_state = 'consumed', status = 'running', risk_detail = ? " + gen,
                         (_merge_detail(detail, consumed_at=now),) + gargs).rowcount
        conn.execute("COMMIT" if n == 1 else "ROLLBACK")
        return "consumed" if n == 1 else "none"
    except sqlite3.Error:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        return "none"                    # 내부 오류 = 허가 아님 (fail-closed)
    finally:
        conn.close()


def expire_if_stale(task_id: str, approved_at_seen, ttl: int = APPROVAL_TTL_SEC) -> bool:
    """R375 73차 P0: 만료 전용 조건부 경로 — 호출자가 읽은 «같은 승인 세대(approved_at)» 가 그대로이고 실제로 ttl 이 지났을 때만
    expired(ttl_expired) 로 닫는다. 그 사이 새로 승인됐거나(approved_at 바뀜) 이미 다른 상태면 아무것도 바꾸지 않는다 (소비 X).
    반환 = 이번 호출로 만료됐는지."""
    conn = sqlite3.connect(str(get_db_path()), timeout=5, isolation_level=None)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT risk_detail FROM tasks WHERE task_id = ? AND approval_state = 'approved' AND approved_at IS ?",
                           (task_id, approved_at_seen)).fetchone()
        now = int(time.time())
        try:
            stale = row is not None and int(approved_at_seen) < now - ttl
        except (TypeError, ValueError):
            stale = row is not None
        if not stale:
            conn.execute("ROLLBACK")
            return False
        n = conn.execute("UPDATE tasks SET approval_state = 'expired', status = 'cancelled', risk_detail = ? "
                         "WHERE task_id = ? AND approval_state = 'approved' AND approved_at IS ?",
                         (_merge_detail(row[0], expire_reason="ttl_expired", checked_at=now), task_id, approved_at_seen)).rowcount
        conn.execute("COMMIT" if n == 1 else "ROLLBACK")
        return n == 1
    except sqlite3.Error:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        return False
    finally:
        conn.close()


def record_result(task_id: str, outcome: str, info: dict | None = None) -> bool:
    """소비된 승인의 실행 결과 기록 (PostToolUse). outcome: 'finished' | 'interrupted' | 'error'.

    'finished' 는 도구가 정상 반환했다는 뜻이다 — 명령 자체의 성공 판정은 info(출력 요약)로 남긴다.
    consumed 가 아닌 행(이미 기록·만료·없음)은 건드리지 않는다."""
    conn = sqlite3.connect(str(get_db_path()))
    try:
        row = conn.execute("SELECT risk_detail FROM tasks WHERE task_id = ? AND approval_state = 'consumed'",
                           (task_id,)).fetchone()
        if not row:
            return False
        now = int(time.time())
        result = {"outcome": outcome, "finished_at": now}
        result.update(info or {})
        n = conn.execute(
            "UPDATE tasks SET approval_state = 'executed', status = ?, completed_at = ?, risk_detail = ? "
            "WHERE task_id = ? AND approval_state = 'consumed'",
            ("done" if outcome == "finished" else "failed", now, _merge_detail(row[0], result=result), task_id),
        ).rowcount
        conn.commit()
        return n == 1
    finally:
        conn.close()


def expire_stale(now: int | None = None) -> int:
    """24시간 넘은 대기 요청을 'expired' 로 (approval-gate-rules.md § 승인 만료: "그 후 expired 상태로 자동 변경").
    2026-11-14 실측: 만료는 승인 시점에만 검사하고 상태는 안 바꿔 61건 중 50건+가 waiting 으로 남았다 (최장 4294시간).
    대기 → 만료 는 실행을 허용하지 않는 쪽 변화라 안전하다 (승인·실행 경로는 그대로)."""
    now = int(now if now is not None else time.time())
    conn = sqlite3.connect(str(get_db_path()))
    try:
        rows = conn.execute("SELECT task_id, risk_detail FROM tasks WHERE approval_state = 'waiting' "
                            "AND created_at IS NOT NULL AND created_at < ?", (now - REQUEST_TTL_SEC,)).fetchall()
        for tid, detail in rows:
            conn.execute("UPDATE tasks SET approval_state = 'expired', status = 'cancelled', risk_detail = ? "
                         "WHERE task_id = ? AND approval_state = 'waiting'",
                         (_merge_detail(detail, expire_reason="request_ttl", expired_at=now), tid))
        conn.commit()
        return len(rows)
    finally:
        conn.close()


def withdraw(task_id: str, reason: str, by: str = "requester") -> dict:
    """요청한 쪽(Claude)이 자기 대기 요청을 거둬들인다 (2026-11-16 R258 · 사용자 지시 "자동 승인 X · 자기 요청 자동 취소 O").
    대기 → 만료 만 한다 = expire_stale 과 같은 «실행을 허용하지 않는 쪽» 변화 · 승인·실행 경로는 그대로.
    승인된·소비된·거부된 행은 건드리지 않는다 · 게이트가 만든 행만 · 사유 필수 · 기록(명령·사유·시각)은 보존.
    다시 필요하면 같은 명령을 내면 새 번호로 새 요청이 생긴다."""
    reason = (reason or "").strip()
    if not reason:
        return {"error": "취소 사유 필요"}
    now = int(time.time())
    conn = sqlite3.connect(str(get_db_path()))
    try:
        row = conn.execute("SELECT approval_state, task_file, risk_detail FROM tasks WHERE task_id = ?",
                           (task_id,)).fetchone()
        if not row:
            return {"error": f"task_id {task_id} not found"}
        if row[1] != "<approval-gate>":
            return {"error": f"task_id {task_id} 는 승인 게이트가 만든 요청이 아님 — 취소 안 함"}
        if row[0] != "waiting":
            return {"error": f"task_id {task_id} not waiting (current: {row[0]}) — 대기 요청만 취소"}
        n = conn.execute("UPDATE tasks SET approval_state = 'expired', status = 'cancelled', risk_detail = ? "
                         "WHERE task_id = ? AND approval_state = 'waiting'",
                         (_merge_detail(row[2], expire_reason="withdrawn_by_requester", withdrawn_by=by,
                                        withdraw_reason=reason[:300], withdrawn_at=now), task_id)).rowcount
        conn.commit()
        return {"task_id": task_id, "state": "expired" if n == 1 else "unchanged", "reason": reason[:300]}
    finally:
        conn.close()


def list_waiting(expire: bool = True) -> list:
    """대기 승인 목록. expire=False(CLI `list --read-only`) = 만료 정리(UPDATE) 없이 읽기 전용 연결로만 조회
    (12-26 결함 점검 영역4: 쓰기 금지 점검이 list 를 못 써 sqlite 를 직접 열었다 · 기본 동작은 그대로)."""
    if expire:
        try:
            expire_stale()
        except sqlite3.Error:
            pass   # 만료 정리 실패가 목록 조회를 막지 않는다
    db_path = get_db_path()
    conn = (sqlite3.connect(str(db_path)) if expire
            else sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True))
    try:
        cur = conn.execute(
            "SELECT task_id, risk_category, risk_detail, created_at FROM tasks "
            "WHERE approval_state = 'waiting' ORDER BY created_at DESC"
        )
        rows = cur.fetchall()
        out = []
        for tid, cat, detail, ts in rows:
            try:
                d = json.loads(detail) if detail else {}
            except json.JSONDecodeError:
                d = {"raw": detail}
            out.append({
                "task_id": tid,
                "category": cat,
                "command_preview": (d.get("command") or "")[:120],
                "command_truncated": len(d.get("command") or "") > 120,   # 12-17 M02-09: 잘린 명령은 대상 전체를 대조할 수 없음
                "detail": d.get("detail", ""),
                "session": d.get("session", ""),
                "age_sec": int(time.time()) - (ts or 0),
            })
        return out
    finally:
        conn.close()


def status(task_id: str) -> dict:
    db_path = get_db_path()
    conn = sqlite3.connect(str(db_path))
    try:
        cur = conn.execute(
            "SELECT approval_state, risk_category, risk_detail, approved_at, approved_by, "
            "status, created_at FROM tasks WHERE task_id = ?",
            (task_id,),
        )
        row = cur.fetchone()
        if not row:
            return {"error": f"task_id {task_id} not found"}
        return {
            "task_id": task_id,
            "approval_state": row[0],
            "risk_category": row[1],
            "risk_detail": json.loads(row[2]) if row[2] else None,
            "approved_at": row[3],
            "approved_by": row[4],
            "status": row[5],
            "created_at": row[6],
        }
    finally:
        conn.close()


def main():
    # Windows cp949 회피 — stdout UTF-8 강제
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except (AttributeError, Exception):
        pass  # noqa: BLE001
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    cmd = sys.argv[1]
    if cmd == "detect":
        command = " ".join(sys.argv[2:]) if len(sys.argv) > 2 else sys.stdin.read()
        result = detect_risk(command)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        sys.exit(0 if result is None else 10)  # exit 10 = 위험 감지
    elif cmd == "request" and len(sys.argv) >= 5:
        task_id, command, category = sys.argv[2], sys.argv[3], sys.argv[4]
        detail = sys.argv[5] if len(sys.argv) > 5 else ""
        result = request_approval(task_id, command, category, detail)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif cmd in ("approve", "reject"):
        # 2026-11-08 P0-2: 명령줄 승인은 누가 실행했는지 알 수 없다 (Agent 도 같은 권한) → 사용자 프롬프트 /approve 로만
        print(json.dumps({"error": "명령줄 승인·거부 비활성 — 사용자가 프롬프트에 직접 '/approve <id>' 또는 "
                                   "'/reject <id> [사유]' 를 입력해야 기록된다 (prompt/user_approval.py)"},
                         ensure_ascii=False, indent=2))
        sys.exit(3)
    elif cmd == "withdraw" and len(sys.argv) >= 4:
        # 자기 대기 요청 취소 (대기 → 만료) — 승인이 아니다 · 실행을 허용하지 않는 쪽 변화
        res = withdraw(sys.argv[2], " ".join(sys.argv[3:]))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        sys.exit(1 if "error" in res else 0)
    elif cmd == "list":
        print(json.dumps(list_waiting(expire="--read-only" not in sys.argv[2:]), ensure_ascii=False, indent=2))
    elif cmd == "status" and len(sys.argv) >= 3:
        print(json.dumps(status(sys.argv[2]), ensure_ascii=False, indent=2))
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
