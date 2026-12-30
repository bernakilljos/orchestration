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
import ast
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
_EMPTY_FILE = ": > 파일 — 내용 비우기"
_B64_RUN = "base64 를 풀어 바로 실행 — 내용을 알 수 없는 코드"
# PowerShell 인코딩 명령 (고정 차단 훅 block_dangerous_bash 의 식과 같은 옵션 이름)
_PS_ENC = re.compile(r"(?<![\w-])[-/]e(?:c|n[a-z]*)?(?:\s+|:)[\"']?([A-Za-z0-9+/]{16,}={0,2})(?![\w+/=])", re.I)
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
        # 12-29 R1109 우회 목록: 아래 꼴이 승인도 차단도 없이 통과하던 것 (되돌릴 수 있는 commit --amend·rebase 는 넣지 않음)
        #   파일 하나 지우기는 rm 과 같이 묻지 않는다 → node 도 폴더 삭제만. 조건은 맨 앞에서 한 번씩만 찾는다 (이어 붙이면 긴 입력에서 훅 시간을 넘김)
        #   node 는 바로 뒤 옵션으로 코드를 받을 때만 (node server.js -p 3000 제외) · 별칭으로 부른 rm(f.rm·fsPromises.rm)은 같은 호출에 recursive 가 있을 때 (cache.rm(key) 제외)
        (r"(?s)\A(?=.*?(?:\bnode(?:js|\.exe)?(?:(?:[ \t]+-[^\s;&|]{1,200}(?:[ \t]+[^\s;&|-][^\s;&|]{0,200})?){0,6}?[ \t]+(?:-e|-p|-pe|--eval|--print)\b"
         r"|[ \t]+-(?=[ \t<]|$)|[ \t]*<<)|\|[ \t]*node(?:js|\.exe)?(?:[ \t]+-[^\s;&|]{1,60}){0,6}[ \t]*(?:[;&|)\n]|\Z)))"
         r"(?:(?=.*?(?:\brmdirSync\b|(?<!\w)(?:fs|fsp|promises|require\([^)\n]{0,40}\))\.rmdir\s*\())"
         r"|(?:(?=.*?(?:\brmSync\b|(?<![\w.])rm\s*\(|(?<!\w)(?:fs|fsp|promises|require\([^)\n]{0,40}\))\.rm\s*\())(?=.*?\brecursive\b)|(?=.*?\.rm(?:dir)?\s*\([^;\n]{0,300}?\brecursive\b)))",
         "node -e 로 폴더 삭제"),
        (r"\bRemove-Item\b[^;\n]*-Recurse\b", "Remove-Item -Recurse — 폴더 삭제"),
        (r"\bgit\s+push\s+--force\b", "force push — 원격 history 덮어쓰기"),
        (r"\bgit\s+reset\s+--hard\b", "git reset --hard — 로컬 변경 손실"),
        (_GIT_RESET_HARD, "git reset … --hard — 로컬 변경 손실"),   # 12-28: 사이에 -q·HEAD~1 이 끼어도 (위 규칙을 대신하지 않음 — \s 가 줄바꿈을 넘는 꼴)
        (r"\bgit\s+clean\s+-[a-zA-Z]*f", "git clean -f — 추적 안 된 파일 삭제"),
        (r"\bgit\s+clean\s+(?:-\S+\s+)*--f(?:o(?:r(?:c(?:e)?)?)?)?\b", "git clean --force — 추적 안 된 파일 삭제"),
        (r"\bgit(?:\.exe)?[ \t]+(?:-[Cc][ \t]+(?:\"[^\"\n]{0,300}\"|'[^'\n]{0,300}'|[^\s;&|]{1,300})[ \t]+){0,4}clean[ \t]+(?:[^\s;&|]{1,300}[ \t]+){0,12}?(?:-[a-zA-Z]*f|--f(?:o(?:r(?:c(?:e)?)?)?)?\b)", "git clean … -f — 추적 안 된 파일 삭제"),   # 12-29: -d -f 처럼 나눠 쓰거나 -C 가 끼어도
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
        (r"(?:(?<![\w-])(?:ba|da|z|k)?sh(?:(?:[ \t]+-[\w-]+){0,8}[ \t]+-[a-z]*c|[ \t]*<<<)|(?<![\w-])eval|(?<![\w.-])source|(?:^|[;&|(])[ \t]*\.)[ \t]*[\"']?(?:\$\(|`|<\()"
         r"[^\n)`]{0,200}?\bbase64\b[^\n;)`]{0,200}?\s(?:-[a-z]*d[a-z]*|--decode)(?![\w-])", _B64_RUN),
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


# ── 실제로 실행되는 명령 찾기 (12-29) ──
# «명령이 시작되는 자리» 를 정규식으로 흉내 내면 감싸는 명령·옵션 값·따옴표마다 놓침과 오탐이 번갈아 나오고 긴 입력에서 느려졌다
#   → 글을 셸처럼 한 번 훑어 낱말로 나누고, 감싸는 명령을 벗긴 뒤 남는 명령만 본다 (글 속 낱말·검색어·작은따옴표 안 글은 명령이 아님)
_KEYWORDS = {"then", "do", "else", "if", "elif", "while", "until", "!", "function", "&", "."}
_WRAPPERS = {        # 감싸는 명령 → 값을 받는 한 글자 옵션 (sudo -E 와 xargs -E 처럼 뜻이 다르다)
    "sudo": "ugphCTDRUrt", "doas": "uC", "env": "uCS", "xargs": "InPLadEs", "parallel": "jaInNLPSd", "timeout": "ks", "nohup": "", "command": "", "exec": "a",
    "nice": "n", "ionice": "cnp", "stdbuf": "ioe", "setsid": "", "busybox": "", "winpty": "", "strace": "eopaEPsSuUX", "watch": "n", "sshpass": "pfdP", "builtin": "",
    "coproc": "", "time": "fo", "wsl": "du", "taskset": "", "chroot": ""}
_ONE_ARG = {"timeout", "taskset", "chroot"}      # 옵션 뒤에 자기 인자 하나를 받고 나서 명령이 온다
_LONG_VALUE = {"--user", "--group", "--unset", "--chdir", "--signal", "--kill-after", "--adjustment", "--class", "--classdata", "--interval", "--output", "--trace",
               "--arg-file", "--delimiter", "--max-args", "--max-procs", "--max-lines", "--max-chars", "--jobs", "--tmpdir", "--joblog", "--results", "--workdir",
               "--git-dir", "--work-tree", "--namespace", "--sshlogin", "--delay", "--timeout", "--colsep", "--prompt", "--host", "--rcfile", "--init-file"}
_SHELLS = {"bash", "sh", "dash", "zsh", "ksh", "ash", "$shell", "${shell}"}
_PS = {"powershell", "pwsh"}
_ASSIGN = re.compile(r"[A-Za-z_]\w*\+?=")
_HEREDOC = re.compile(r"<<-?[ \t]*(\\?)(['\"]?)([\w.-]+)\2")
_REDIR = re.compile(r"\d*(?:>[>&|]*|<|<<<)$")
_RECURSE = re.compile(r"-r(?:e(?:c(?:u(?:r(?:s(?:e)?)?)?)?)?)?(?::.*)?", re.I)
_WORK_MAX = 3_000_000             # 한 번의 판정에서 훑는 글자 수 상한 — 넘으면 «판정할 수 없음» 으로 묻는다 (겹친 글로 시간을 끌지 못하게)


def _close(text: str, i: int) -> int:
    """text[i] 바로 앞이 여는 괄호일 때 짝이 되는 닫는 괄호 자리 · 없으면 -1."""
    depth, n = 1, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 1
        elif c == "'":
            j = text.find("'", i + 1)
            i = j if j > 0 else i
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if not depth:
                return i
        i += 1
    return -1


def _split(text: str, esc: str = "\\") -> tuple[list, list]:
    """셸 글 → ([[파이프라인 번호, 낱말 목록, 표준 입력으로 받는 heredoc 본문]], [따로 실행되는 글: 명령 치환]). 한 번만 훑는다.
    esc = 이스케이프 글자 (PowerShell 은 경로의 \\ 가 그냥 글자라 따로 한 번 더 본다)."""
    cmds, subs, words, word, docs, pipe = [], [], [], None, [], 0
    dead = set()                          # 짝이 없는 따옴표·괄호는 다시 찾지 않는다 (긴 입력에서 제곱 시간)
    i, n = 0, len(text)

    def end_word():
        nonlocal word
        if word is not None:
            words.append(word)
            word = None
            if words[-1] in ("{", "}") and (len(words) == 1 or words[-1] == "}" or not words[-2].startswith("-exec")):
                words.pop()               # 묶음 기호 앞뒤는 다른 명령 (bash { …; } · PowerShell % { … } · try { … })
                end_cmd()

    def end_cmd():
        nonlocal words
        if word is not None:
            end_word()
        if words:
            cmds.append([pipe, words, []])
        words = []

    def inner(s):                         # 큰따옴표 안의 명령 치환
        k = 0
        while k < len(s):
            if s[k] == "\\":
                k += 2
            elif s.startswith("$(", k) and "x" not in dead:
                e = _close(s, k + 2)
                if e < 0:
                    dead.add("x")
                    k += 1
                else:
                    subs.append(s[k + 2:e])
                    k = e + 1
            elif s[k] == "`" and "y" not in dead:
                e = s.find("`", k + 1)
                if e < 0:
                    dead.add("y")
                    k += 1
                else:
                    subs.append(s[k + 1:e])
                    k = e + 1
            else:
                k += 1
    while i < n:
        c = text[i]
        if c == esc and i + 1 < n:
            if text[i + 1] not in "\r\n":
                word = (word or "") + text[i + 1]
            i += 3 if text[i + 1:i + 3] == "\r\n" else 2
        elif c in "'\"" and c not in dead:
            j = i + 1
            while (j := text.find(c, j)) > 0 and c == '"' and esc == "\\" and text[j - 1] == "\\" and text[j - 2] != "\\":
                j += 1
            if j < 0:
                dead.add(c)
                continue
            body = text[i + 1:j]
            if c == '"':
                inner(body)
                body = body.replace('\\"', '"')
            word = (word or "") + body
            i = j + 1
        elif text.startswith("((", i) and "((" not in dead and (word is None or word == "$"):      # 산술식 (안의 << 는 heredoc 이 아님)
            j = text.find("))", i + 2)
            if j < 0:
                dead.add("((")
                continue
            word = (word or "") + "0"
            i = j + 2
        elif c in "$<>" and text.startswith("(", i + 1) and not text.startswith("((", i + 1) and "(" not in dead:
            j = _close(text, i + 2)
            if j < 0:
                dead.add("(")
                continue
            subs.append(text[i + 2:j])
            word = (word or "") + " "
            i = j + 1
        elif c == "`" and "`" not in dead:
            j = text.find("`", i + 1)
            if j < 0:
                dead.add("`")
                continue
            if j > i + 1:
                subs.append(text[i + 1:j])
                word = word or ""
            i = j + 1
        elif c == "<" and text.startswith("<<", i) and not text.startswith("<<<", i) and (m := _HEREDOC.match(text, i)):
            end_word()
            docs.append((m[3], bool(m[1] or m[2]), len(cmds)))
            i = m.end()
        elif c == "<":
            end_word()
            i += 3 if text.startswith("<<<", i) else 1
            words.append("<<<" if text.startswith("<<<", i - 3) and i >= 3 else "<")
        elif c == "#" and word is None:
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c == ">":
            if word is not None and not word.isdigit():
                end_word()
            k = i + 1
            while k < n and text[k] in ">&|":
                k += 1
            words.append((word or "") + text[i:k])
            word = None
            i = k
        elif c == "&" and text.startswith(">", i + 1):
            end_word()
            i += 1
        elif c in ";&|()\n":
            end_cmd()
            #   (…) | bash 와 … | (bash) 의 괄호는 같은 파이프라인이다
            if not (c == "|" and not text.startswith("||", i)) and c != "(" and not (c == ")" and re.compile(r"\)[ \t]*\|(?!\|)").match(text, i)):
                pipe += 1
            if (text.startswith(c * 2, i) and c in "&|;") or text.startswith("|&", i):
                i += 1
            if c == "\n" and docs:        # 이 줄에 걸린 heredoc 본문
                for mark, quoted, at in docs:
                    if ("<<", mark) in dead or len(dead) > 200:      # 여기서 없던 끝 표식은 뒤에서도 없다
                        continue
                    m = re.compile(r"^[ \t]*" + re.escape(mark) + r"[ \t]*\r?$", re.M).search(text, i + 1)
                    if not m:             # 끝 표식이 없으면 heredoc 이 아니다 → 뒤의 줄을 삼키지 않는다
                        dead.add(("<<", mark))
                        continue
                    body = text[i + 1:m.start()]
                    to = [cmd for cmd in cmds[at:] if cmds[at:] and cmd[0] == cmds[at][0]]      # 그 명령과, 파이프로 이어받는 명령
                    for cmd in to:
                        cmd[2].append(body)
                    if not quoted:
                        inner(body)
                    i = m.end() - 1
                docs = []
            i += 1
        elif c in " \t\r":
            end_word()
            i += 1
        else:
            word = (word or "") + c
            i += 1
    end_cmd()
    return cmds, subs


def _name(w: str) -> str:
    return re.sub(r"[\^`]", "", w).replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe")


def _skip_opts(w: list, value: str, k: int = 0) -> int:
    """k 자리부터 옵션을 값까지 지나친 자리 (목록을 잘라 내며 돌면 긴 입력에서 제곱 시간)."""
    while k < len(w) and w[k].startswith("-") and len(w[k]) > 1:
        o = w[k]
        k += 1
        if o == "--":
            break
        if o.startswith("--"):
            k += o in _LONG_VALUE
            continue
        at = next((p for p, ch in enumerate(o[1:], 1) if ch in value), 0)
        k += bool(at) and at == len(o) - 1          # 값이 붙어 있으면(-n1) 다음 낱말은 값이 아니다
    return k


def _after_c(a: list, rx: str) -> int:
    return next((k + 1 for k, x in enumerate(a) if re.fullmatch(rx, x)), 0)


def _reads_stdin(h: str, a: list) -> bool:
    """셸·해석기가 표준 입력을 프로그램으로 읽는지 (스크립트·-c 가 없을 때)."""
    if h in _SHELLS:
        k = _skip_opts(a, "oO")
        return not _after_c(a[:k], r"-[a-zA-Z]*c") and (k >= len(a) or a[k] in ("/dev/stdin", "-") or any(re.fullmatch(r"-[a-zA-Z]*s", x) for x in a[:k]))
    if h in _PS:
        return not [x for x in a if not x.startswith("-")] or a[-1:] == ["-"]
    if not re.fullmatch(r"python[\d.]*|py|node(?:js)?|ruby|perl", h) or {"-c", "-m", "-e", "-p"} & set(a):
        return False
    k = _skip_opts(a, "XWr" if h.startswith("py") else "r" if h.startswith("node") else "")      # python -X utf8 의 utf8 은 스크립트가 아니다
    return k >= len(a) or a[k] in ("-", "/dev/stdin")


def _unwrap(words: list, docs: list) -> tuple[list, list, bool, list]:
    """감싸는 명령을 벗긴 (명령 낱말, 리다이렉트 낱말, 대상을 입력으로 받는지, 안에서 다시 읽히는 것 = 셸 글 또는 낱말 목록)."""
    w, red, k = [], [], 0
    while k < len(words):                 # 리다이렉트는 인자가 아니다 (명령 앞에도 올 수 있다)
        if _REDIR.fullmatch(words[k]):
            red += words[k:k + 2]
            if words[k] == "<<<":         # bash <<< "명령"
                docs = [*docs, *words[k + 1:k + 2]]
            k += 2
        else:
            w.append(words[k])
            k += 1
    k, fed, shown = 0, False, False
    while k < len(w):
        x = w[k]
        h = _name(x)
        if (h in _KEYWORDS and x != "." and not (h == "function" and k + 2 >= len(w))) or _ASSIGN.match(x):
            k += 1 + (h == "function")
        elif x.startswith("$") and w[k + 1:k + 2] == ["="]:      # PowerShell 대입
            k += 2
        elif len(x) > 1 and x[0] == "{" and "}" not in x:        # PowerShell {rd a -r}
            w[k], w[-1] = x.lstrip("{"), w[-1].rstrip("}") if k < len(w) - 1 else x.lstrip("{")
            k += not w[k]
        elif h in _WRAPPERS:
            if h == "command" and re.match(r"-[a-zA-Z]*[vV]", w[k + 1] if k + 1 < len(w) else ""):
                return [], red, fed, []
            fed = fed or h in ("xargs", "parallel")
            shown = shown or h == "watch"
            if h == "env":                # env -S "명령 전체"
                for p in range(k + 1, _skip_opts(w, "uC", k + 1)):
                    m = re.fullmatch(r"(?:-[a-zA-Z0]*S|--split-string=?)(.*)", w[p], re.S)
                    if m:
                        return w[k:], red, fed, [" ".join([m[1], *w[p + 1:]])]
            k = _skip_opts(w, _WRAPPERS[h], k + 1) + (h in _ONE_ARG)
        else:
            break
    w = w[k:]
    if not w:
        return [], red, fed, []
    h, a = _name(w[0]), w[1:]
    if shown and " " in w[0].strip():     # watch 'a b' = 셸이 한 줄로 읽는다
        return w, red, fed, [" ".join(w)]
    if h == "trap" and a and not a[0].startswith("-"):
        return w, red, fed, [a[0]]
    if h in ("docker", "podman", "kubectl") and "exec" in a[:4]:      # docker exec [옵션] <컨테이너> 명령
        c = _skip_opts(a, "euwnc", a.index("exec") + 1) + 1
        return w, red, fed, [a[c + (a[c:c + 1] == ["--"]):]]
    if h in _SHELLS or h in ("su", "flock", "script"):
        c = _after_c(a, r"-[a-zA-Z]*c|--command")
        if h == "flock" and not c:        # flock [옵션] <잠금 파일> 명령
            return w, red, fed, [a[_skip_opts(a, "wE") + 1:]]
        c = _skip_opts(a, "oO", c) if c else 0      # -c 뒤에 옵션이 더 올 수 있다 (bash -c -e "…" · bash -c -- "…")
        return w, red, fed, ([a[c]] if 0 < c < len(a) else []) + (docs if _reads_stdin(h, a) else [])
    if h == "cmd":
        c = _after_c([x.lower() for x in a], r"//?[ck]")
        return w, red, fed, [a[c:]] if c else []
    if h in _PS:
        c = _after_c([x.lower() for x in a], r"-(?:c|com[a-z]*)")
        if not c:                         # -Command 없이 바로 적은 명령
            c = _skip_opts([x if not re.fullmatch(r"-(?:ex[a-z]*|ep|ve[a-z]*|win?[a-z]*|w|inp[a-z]*|outp[a-z]*|wo[a-z]*|psc[a-z]*)", x.lower()) else "-V" for x in a], "V") or len(a) * bool(a and a[0].startswith("-"))
        return w, red, fed, ([" ".join(a[c:])] if a[c:] else []) + (docs if _reads_stdin(h, a) else [])
    if h in ("invoke-command", "icm"):
        c = _after_c([x.lower() for x in a], r"-s(?:c[a-z]*)?")
        return w, red, fed, [" ".join(a[c:]).strip("{} ")]
    if h in ("eval", "iex", "invoke-expression"):
        return w, red, fed, [" ".join(a)]
    if h == "ssh":
        far = a[_skip_opts(a, "BbcDEeFIiJLlmOopQRSWw") + 1:]
        return w, red, fed, [" ".join(far)] if far else docs
    if h == "find":
        out = []                          # -exec 마다 그 뒤부터 다음 -exec 앞까지만 · 낱말 그대로 넘긴다 (다시 글로 만들면 따옴표가 사라진다)
        for x in a:
            if x in ("-exec", "-execdir", "-ok", "-okdir"):
                out.append([])
            elif out:
                out[-1].append(x)
        return w, red, fed, [s for s in out if s]
    for p, x in enumerate(a):             # docker exec c sh -c '…' · wsl bash -c "…" 처럼 모르는 프로그램 뒤의 셸
        if _name(x) in _SHELLS | _PS and _after_c([y.lower() for y in a[p + 1:p + 9]], r"-[a-z]*c|-command"):
            return w, red, fed, [a[p:]]
    return w, red, fed, []


_GIT_LOSS = re.compile(r"\bgit(?:\.exe)?\s(?:[^;&|\n]{0,200}?\s)?(?:filter-(?:branch|repo)\b|update-ref\b[^;&|\n]{0,500}?\s-d\b|symbolic-ref\b[^;&|\n]{0,200}?\s(?:-d|--delete)\b"
                       r"|reflog\s(?![^;&|\n]{0,300}?\s?(?:-n|--dry-run)\b)(?:[^;&|\n]{0,200}?\s)?(?:delete|drop)\b|reflog\s(?![^;&|\n]{0,300}?\s(?:-n|--dry-run)\b)[^;&|\n]{0,200}?--expire(?:-unreachable)?[= ](?!never\b|[1-9]\d*[. ]?(?:day|week|month|year))"
                       r"|gc\b[^;&|\n]{0,200}?--prune[= ](?:now|all)\b|worktree\s+remove\s(?:[^;&|\n]{0,300}?\s)?(?:-f+|--force)\b)", re.I)
_EXEC_NAME = r"(?:system|popen|run|call|check_call|check_output|getoutput|getstatusoutput|startfile|eval|create_subprocess_(?:exec|shell)|(?:exec|spawn)(?:l|le|lp|lpe|v|ve|vp|vpe|sync|file|filesync)?)"
_EXEC_CALL = re.compile(r"\b" + _EXEC_NAME + r"\s*\(", re.I)
_CODE_RUNS_RAW = re.compile(r"(?:\b(?:system|exec|spawn|popen\w*|capture\w*|pipeline\w*)\b\s*[(\"'\[%$@\w]|%x|`|\bqx\b)", re.I)      # ruby·perl 은 괄호 없이도, 변수나 백틱으로도 실행한다
_flat = lambda parts: re.sub(r"['\",\[\]\s]+", " ", " ".join(parts))


_PY_TALK = {"commit", "log", "grep", "show", "diff", "tag", "notes"}      # 뒤의 글이 메시지·검색어인 git 명령
_PY_SAYS = {"print", "write", "write_text", "writelines", "compile", "search", "match", "fullmatch", "findall", "finditer", "startswith", "endswith", "count", "index", "find", "log", "info",
            "debug", "warning", "error", "critical", "exception", "add_argument", "exit", "quit"}


def _py_runs_loss(code: str, depth: int = 0, work: list | None = None) -> tuple | bool | None:
    """파이썬 글이 되돌릴 수 없는 git 명령을 실행하는지. 실행 함수에 통째로 적힌 글·목록은 셸 판정에 그대로 넘기고,
    그 밖의 문자열은 «말하는 자리»(출력·검색·비교·예외·설명글, 거기에만 쓰는 변수)를 뺀 나머지를 모아 본다 — 반복문·append·속성·dict·입력으로 건너가는 값을 따라가지 않아도 놓치지 않는다.
    마디마다 많아야 세 번(말함·그 밖·실행) 읽는다. 판정하지 못하면 None (호출부가 글자로 판정)."""
    if len(code) > 200_000:
        return None
    try:
        return _py_scan(ast.parse(code), depth, work)
    except Exception:  # noqa: BLE001 — 파이썬 글이 아니거나 예상 못 한 꼴: 통과가 아니라 글자 판정으로
        return None


def _py_scan(tree, depth: int, work: list | None) -> tuple | bool:
    runs = re.compile(_EXEC_NAME, re.I)
    pool, drop, level, held, told = [], set(), {}, {}, set()      # 문자열 · 이미 판정한 마디 · 이름이 닿는 정도(1 그 밖 · 2 실행) · 이름마다 미뤄 둔 값 · 말하는 자리에서만 읽힌 이름
    todo, every = [], []

    def name(c):
        return getattr(c.func, "attr", None) or getattr(c.func, "id", "")

    def reach(who, how):
        if not how:
            told.add(who)
        elif how > level.get(who, 0):
            level[who] = how
            todo.extend((vals, how) for vals in held.get(who, ()))

    def hold(names, vals):
        every.append((names, vals))
        for x in names:
            held.setdefault(x, []).append(vals)
            if level.get(x):
                todo.append((vals, level[x]))

    def see(n, how):                             # how: 0 말하는 자리 · 1 그 밖 · 2 실행 함수의 인자
        if id(n) in drop:
            return
        if isinstance(n, ast.Constant):
            if how and isinstance(n.value, (str, bytes)):
                pool.append((n.lineno, n.col_offset, how, n.value if isinstance(n.value, str) else n.value.decode("utf-8", "replace")))
            return
        if isinstance(n, ast.Name):
            if isinstance(n.ctx, ast.Load):
                reach(n.id, how)
            return
        if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
            reach(n.attr, how)                   # class C: cmd = '…' 뒤의 C.cmd · @property
            reach("return " + n.attr, how)
        if isinstance(n, ast.Call):
            who = name(n)
            if runs.fullmatch(who) or who in local:
                see(n.func, 1)
                for x in [*n.args, *n.keywords]:
                    see(x, 0 if isinstance(x, ast.keyword) and x.arg in ("env", "cwd", "encoding", "errors", "timeout") else 2)
                return
            if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and who in ("append", "extend", "insert", "add"):
                hold({n.func.value.id}, n.args)
                return
            if isinstance(n.func, ast.Name):
                reach("return " + who, how)
            if who in ("replace", "sub") and n.args and how != 2:      # 찾을 글은 말하는 자리 · 바꿔 넣을 글은 값
                see(n.func, how)
                see(n.args[0], 0)
                for x in [*n.args[1:], *n.keywords]:
                    see(x, how)
                return
            if who in _PY_SAYS and getattr(getattr(n.func, "value", None), "attr", "") != "stdin":
                see(n.func, how)
                for x in [*n.args, *n.keywords]:
                    see(x, 2 if how == 2 else 0)
                return
        elif isinstance(n, (ast.Compare, ast.Raise)) or (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)):
            how = 0
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for x in ast.walk(n):
                if isinstance(x, ast.Return) and x.value is not None:
                    back[id(x)] = n.name
        elif isinstance(n, ast.Return) and n.value is not None and id(n) in back:
            hold({"return " + back[id(n)]}, [n.value])
            return
        elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr, ast.For, ast.AsyncFor, ast.comprehension)):
            val = n.iter if isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)) else n.value
            to = n.targets if isinstance(n, ast.Assign) else [n.target]
            if val is not None and all(isinstance(x, (ast.Name, ast.Tuple, ast.List, ast.Starred, ast.expr_context)) for t in to for x in ast.walk(t)) and not (how == 2 and isinstance(n, ast.NamedExpr)):
                hold({x.id for t in to for x in ast.walk(t) if isinstance(x, ast.Name)}, [val])
                for x in ast.iter_child_nodes(n):
                    if x is not val and x not in to:
                        see(x, how)
                return
        for x in ast.iter_child_nodes(n):
            see(x, how)
    nodes, back = list(ast.walk(tree)), {}
    calls = [c for c in nodes if isinstance(c, ast.Call) and runs.fullmatch(name(c))]
    if not calls:
        return False
    local = set()                                # 안에서 실행 함수를 부르는 함수 · g('filter-branch') 의 인자도 실행된다
    for n in nodes:
        who, body = ((n.name, n) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and (n.args.args or n.args.vararg or n.args.kwonlyargs or n.args.posonlyargs) else
                     (n.targets[0].id, n.value) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Lambda) and isinstance(n.targets[0], ast.Name) else ("", None))
        if who and any(isinstance(c, ast.Call) and runs.fullmatch(name(c)) for c in ast.walk(body)):
            local.add(who)
    for c in calls:
        first = c.args[0] if c.args else next((k.value for k in c.keywords if k.arg in ("args", "cmd", "command")), None)
        text = None
        if isinstance(first, ast.Constant) and isinstance(first.value, str) and " " in first.value and name(c) not in ("eval", "exec"):
            text = first.value
        elif isinstance(first, (ast.List, ast.Tuple)) and first.elts:
            w = [x.value if isinstance(x, ast.Constant) and isinstance(x.value, str) else None for x in first.elts]
            if None not in w:
                text = w
            k = 1
            while k < len(w) and w[k] in ("-C", "-c"):
                k += 2
            if re.fullmatch(r"(?:.*[/\\])?git(?:\.exe)?", w[0] or "", re.I) and w[k:k + 1] and w[k] in _PY_TALK and not (w[k] == "tag" and {"-d", "--delete"} & set(w)):
                drop.add(id(c))                  # 메시지가 변수나 입력으로 와도 실행되는 글이 아니다
        if text:
            hit = _run_risk(text, False, depth + 1, work=work)
            if hit:
                return hit
            drop.add(id(first))
    see(tree, 1)
    done: dict = {}                              # 미뤄 둔 값마다 이미 읽은 정도
    k = 0
    while todo or k < len(every):                # 닿는 이름의 값부터 · 다 읽으면 닿지 않은 값(말하는 자리에서만 읽혔으면 0, 어디서도 안 읽혔으면 1 — 어떻게 불리는지 못 본 것)
        if todo:
            vals, how = todo.pop()
        else:
            names, vals = every[k]
            k += 1
            how = 0 if names <= told or not any(x.startswith("return ") for x in names) else 1
            if id(vals) in done:
                continue
        if done.get(id(vals), -1) < how:
            done[id(vals)] = how
            for v in vals:
                see(v, how)
    pool.sort(key=lambda x: x[:2])
    if any(_GIT_LOSS.search(_flat([x[3]])) for x in pool):
        return True
    rows = [[re.sub(r"[;&|\n]", " ", x[3]) for x in pool if x[2] in want] for want in ((1, 2), (2,), (1,))]      # 서로 다른 글의 «;» 이 앞뒤를 끊지 않게
    return any(_GIT_LOSS.search(_flat(w)) or _GIT_LOSS.search("".join(w)) for w in (rows[0], rows[1] * 2 + rows[2]))      # 도우미 함수의 'git' 이 부르는 쪽 글보다 뒤에 적혀 있어도 이어지게 두 번


def _git_inner(a: list) -> list:
    """git 이 다시 실행하는 명령 (rebase --exec · submodule foreach · bisect run)."""
    sub, rest = a[:1], a[1:]
    if sub == ["rebase"]:
        hits = [(p, re.fullmatch(r"(?:-[a-wyz]*x|--exec=?)(.*)", x, re.S)) for p, x in enumerate(rest)]      # -x '…' · -x'…' · -ix '…' · --exec=…
        return [m[1] or (rest[p + 1] if p + 1 < len(rest) else "") for p, m in hits if m]
    if sub == ["submodule"] and "foreach" in rest:
        w = rest[rest.index("foreach") + 1:]
        return [" ".join(w[_skip_opts(w, ""):])]
    return [rest[1:]] if sub == ["bisect"] and rest[:1] == ["run"] else []


def _decodes(h: str, a: list) -> bool:
    """base64 를 푸는 명령인지."""
    return ((h == "base64" and any(re.fullmatch(r"-[a-zA-Z]*[dD][a-zA-Z]*|--decode", x) for x in a))
            or (h == "openssl" and a[:1] in (["base64"], ["enc"]) and "-d" in a and (a[0] == "base64" or bool({"-base64", "-a"} & set(a)))))


def _run_risk(text, in_script: bool = False, depth: int = 0, esc: str = "\\", work: list | None = None) -> tuple | None:
    """실행되는 명령 가운데 되돌릴 수 없는 삭제·덮어쓰기·내용을 알 수 없는 실행 → (범주, 설명). text = 셸 글 또는 낱말 목록."""
    work = work if work is not None else [0]
    work[0] += len(text) if isinstance(text, str) else sum(map(len, text))
    if depth > 6 or work[0] > _WORK_MAX:
        return "security", "너무 깊거나 길게 겹친 명령 — 안의 내용을 판정할 수 없음"
    cmds, subs = _split(text, esc) if isinstance(text, str) else ([[0, text, []]], [])
    decoded, said, before = set(), {}, None      # base64 를 푼 파이프라인 · echo 로 내보낸 글(들) · 앞 명령의 파이프라인
    for pipe, words, docs in cmds:
        w, red, fed, again = _unwrap(words, docs)
        piped, before = pipe == before, pipe
        if w:
            h, a = _name(w[0]), w[1:]
            real = [x for x in a if not x.startswith("-")]
            if h == "shred" and "--help" not in a and "--version" not in a and (real or fed):
                return "data_loss", "shred — 덮어써서 복구할 수 없는 삭제"
            if h == "dd" and any(x.startswith("of=") and x != "of=/dev/null" for x in a):
                return "data_loss", "dd of= — 대상 덮어쓰기"
            if h == ":" and not in_script and any(re.fullmatch(r"\d*>\|?", x) and red[k + 1:k + 2] not in ([], ["/dev/null"]) for k, x in enumerate(red)):
                return "data_loss", _EMPTY_FILE
            if h in _SHELLS | _PS and pipe in said and _reads_stdin(h, a):      # echo '명령' | bash
                again = [*again, *said[pipe]]
            if h in ("echo", "printf", "write-output"):       # echo -n '…' · printf '%s\\n' '…' (형식 문자열 뒤가 명령)
                p = next((p for p, x in enumerate(a) if not re.fullmatch(r"-[neE]+|--", x)), len(a))
                said[pipe] = [" ".join(a[p:])]
                if h == "printf" and len(a) > p:
                    vals = iter(a[p + 1:])
                    said[pipe] += [" ".join(a[p + 1:]), re.sub(r"%[sbq]", lambda _m: next(vals, ""), a[p]).replace("\\n", "\n")]
            if re.fullmatch(r"python[\d.]*|py|node(?:js)?|ruby|perl", h):       # 해석기에 넘긴 글이 명령을 실행하면서 그 안에 있을 때만 (print 는 언급)
                for code in [*a, *(docs if _reads_stdin(h, a) else [])]:
                    hit = _py_runs_loss(code, depth, work) if h.startswith("py") and _EXEC_CALL.search(code) else None
                    if hit is None:
                        hit = (_EXEC_CALL.search(code) and _GIT_LOSS.search(_flat([code]))) or (h in ("ruby", "perl") and _CODE_RUNS_RAW.search(code) and _GIT_LOSS.search(_flat([code])))
                    if hit:
                        return hit if isinstance(hit, tuple) else ("data_loss", "git 이력 재작성·참조 삭제 (해석기 안)")
            if h in ("git-filter-repo", "git-filter-branch") or (re.fullmatch(r"python[\d.]*|py", h) and "git_filter_repo" in a[:6]):
                return "data_loss", "git 이력 재작성"
            if h in ("start-process", "saps"):   # Start-Process git -ArgumentList 'reflog','expire',…
                k = [x for x in re.split(r"[,\s]+", " ".join(a)) if x and not re.fullmatch(r"-(?:FilePath|Arg[a-z]*|NoNew[a-z]*|Wait|PassThru|Wi[a-z]*)", x, re.I)]
                again = [*again, k]
            if h in ("uv", "poetry", "pipenv", "pdm", "hatch", "rye") and "run" in a[:5] and all(x[:1] == "-" or (p and a[p - 1][:1] == "-") for p, x in enumerate(a[:a.index("run")])):
                k = a.index("run") + 1      # uv --directory x run …
                while k < len(a) and a[k].startswith("-"):      # uv run --with rich git …
                    k += 1 + (a[k] in ("-p", "--with", "--python", "--extra", "--group", "--project", "--directory", "--env-file", "--package", "--index-url"))
                again = [*again, a[k:]]
            #   $GIT … · "$(which git)" … · 따옴표 없는 C:\\…\\git.exe 도 git 으로 본다
            if h == "git" or h[:1] == "$" or not h.strip() or re.fullmatch(r"[a-z]:.*git", h):
                k = _skip_opts(a, "cC")
                again = [*again, *_git_inner(a[k:]), *(m[1] for x in a[:k] if (m := re.match(r"alias\.[^=]+=!(.*)", x, re.S)))]
                if a[k:k + 1] == ["tag"] and any(re.fullmatch(r"-[a-zA-Z]*d[a-zA-Z]*|--d[elt]*", x) and a[k + 1 + p - 1] not in ("-m", "-F", "-u") for p, x in enumerate(a[k + 1:])):
                    return "data_loss", "git tag -d — 태그 삭제 (되돌릴 기록 없음)"
                if a[k:k + 2] == ["worktree", "remove"] and any(re.fullmatch(r"-f+|--f[orce]*", x) for x in a[k + 2:]):
                    return "data_loss", "git worktree remove --force — 저장 안 한 변경까지 폴더 삭제"
                if a[k:k + 1] == ["reflog"] and a[k + 1:k + 2] in (["delete"], ["drop"]) and not {"-n", "--dry-run"} & set(a[k:]):
                    return "data_loss", "git reflog delete — 되돌릴 기록 삭제"
                if a[k:k + 1] == ["symbolic-ref"] and {"-d", "--delete"} & set(a[k:]):
                    return "data_loss", "git symbolic-ref -d — 참조 삭제"
                if a[k:k + 1] == ["reflog"] and "expire" in a[k:] and not {"-n", "--dry-run"} & set(a[k:]) and re.search(r"--expire(?:-unreachable)?[= ](?!never\b|[1-9]\d*[. ]?(?:day|week|month|year))", " ".join(a)):
                    return "data_loss", "git reflog expire — 되돌릴 기록 삭제"
                if (a[k:k + 1] == ["gc"] and (re.search(r"--prune[= ](?:now|all)", " ".join(a[k:])) or re.search(r"gc\.\w*(?:expire|prune)\w*=(?:now|all|0)", " ".join(a[:k]), re.I))
                        or a[k:k + 1] == ["prune"] and not re.search(r"npm|yarn|docker|podman|composer|pip|conda|compose|kubectl", h, re.I) and not {"-n", "--dry-run"} & set(a[k:])):
                    return "data_loss", "git gc --prune — 되돌릴 객체 삭제"
                if a[k:k + 1] in (["filter-repo"], ["filter-branch"]):
                    return "data_loss", "git 이력 재작성"
                if a[k:k + 1] == ["update-ref"] and ({"-d", "--delete", "--stdin"} & set(a[k:]) or (lambda v: len(v) > 1 and re.fullmatch(r"0{40}|0{64}", v[1]))([x for x in a[_skip_opts(a, "m", k + 1):] if not x.startswith("-")])):
                    return "data_loss", "git update-ref -d — 브랜치·참조 삭제"
            if h in ("rd", "rmdir", "remove-item", "ri", "rm", "del", "erase") and (real or fed or piped) and any(_RECURSE.fullmatch(x) for x in a):
                return "data_loss", "Remove-Item -r (줄인 옵션·별칭) — 폴더 삭제"
            if _decodes(h, a):
                decoded.add(pipe)
            elif pipe in decoded and (_reads_stdin(h, a) or (h in (".", "source") and "/dev/stdin" in a) or (fed and h in _SHELLS | _PS)):
                return "security", _B64_RUN
        for s in again:
            hit = _run_risk(s, in_script, depth + 1, esc, work)
            if hit:
                return hit
    runs = any(w and (_name(w[0]) in _SHELLS or w[0] in (".", "source")) and " " in w[1:] for w in (_unwrap(c[1], [])[0] for c in cmds)) if subs else False
    for s in subs:
        if runs and any(w and _decodes(_name(w[0]), w[1:]) for w in (_unwrap(c[1], [])[0] for c in _split(s, esc)[0])):
            return "security", _B64_RUN       # bash <(… | base64 -d)
        hit = _run_risk(s, in_script, depth + 1, esc, work)
        if hit:
            return hit
    return None


_NODES = {"node", "nodejs"}


def _calls(text, names: set, depth: int = 0, work: list | None = None) -> list | None:
    """names 의 프로그램을 낱말로 부르는 파이프라인들의 글 (안에서 다시 읽히는 글까지). 나누지 못하거나 너무 깊으면 None = 글 전체로 판정."""
    work = work if work is not None else [0]
    work[0] += len(text) if isinstance(text, str) else sum(map(len, text))
    if depth > 6 or work[0] > _WORK_MAX:
        return None
    try:
        cmds, subs = _split(text) if isinstance(text, str) else ([[0, text, []]], [])
        out, pipes = [], {}
        for pipe, words, docs in cmds:
            pipes.setdefault(pipe, []).append([*words, *docs])
            for s in [*_unwrap(words, docs)[3]]:
                hit = _calls(s, names, depth + 1, work)
                if hit is None:
                    return None
                out += hit
        for s in subs:
            hit = _calls(s, names, depth + 1, work)
            if hit is None:
                return None
            out += hit
        for rows in pipes.values():
            if any(_name(w) in names or w[:1] == "$" for r in rows for w in r):
                out.append(" | ".join(" ".join(r) for r in rows))
        return out
    except Exception:  # noqa: BLE001 — 나누지 못한 글은 통과가 아니라 글 전체로 판정
        return None


_NODE_HARMLESS = re.compile(r"\b(?:console\.\w{1,20}|mkdir(?:Sync)?)\s*\([^()]{0,2000}\)")      # 출력 문구 · 폴더 만들기의 recursive (안에 다른 호출이 있으면 해당 없음)


def detect_risk(command: str, in_script: bool = False, _depth: int = 0) -> dict | None:
    """명령 문자열 -> 매치된 위험 dict 반환 (또는 None).
    2026-11-09: 셸은 따옴표·이스케이프를 지운 뒤 실행한다 ("gi"t · g\\it · gi''t · ^git → git) →
    따옴표·이스케이프 문자를 뺀 형태도 같이 검사 (원문에서 패턴이 끊겨 통과하던 우회)."""
    if is_plain_push(command):
        return None   # 2026-11-13 R250 사용자 위임 (위 _PLAIN_PUSH_RE 설명)
    if _depth < 3:
        for m in _PS_ENC.finditer(command):
            import base64
            try:
                inner = base64.b64decode(m.group(1), validate=True).decode("utf-16-le")
            except ValueError:
                continue        # 풀 수 없는 인코딩 명령은 고정 차단 훅이 막는다
            hit = detect_risk(inner, in_script, _depth + 1)
            if hit:
                return {**hit, "command": command[:500], "description": "인코딩 명령 안: " + hit["description"]}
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
            if in_script and desc is _EMPTY_FILE:
                continue        # 스크립트 안의 «: > 표식» 은 표식·로그를 만드는 흔한 꼴이다 (직접 친 명령만 묻는다)
            seen = variants
            if desc.startswith("node -e") or desc is _B64_RUN:      # 메시지·검색어 속 언급이 아니라 그 프로그램을 부르는 명령만 본다
                if not any(re.search(pattern, v, re.IGNORECASE | re.MULTILINE) for v in variants):
                    continue
                own = _calls(command, _NODES if desc is not _B64_RUN else _SHELLS | {"eval", "source", "."})
                if own is not None:
                    if not own:
                        continue
                    if desc is not _B64_RUN:
                        seen = [_NODE_HARMLESS.sub(" ", v) for x in own for v in (x, re.sub(r"[\"'\\^`]", "", x))]
            if any(re.search(pattern, v, re.IGNORECASE | re.MULTILINE) for v in seen):
                return {
                    "category": category,
                    "pattern": pattern,
                    "description": desc,
                    "command": command[:500],
                }
    hit = _run_risk(command, in_script)
    if not hit and re.search(r"(?<![\w-])(?:rd|ri|rmdir|remove-item)(?![\w-])|[A-Za-z]:\\[^\s;&|]*\\(?=[\s;&|])", command, re.I):      # PowerShell: 경로의 \ 는 글자, 줄 이음은 백틱
        hit = _run_risk(re.sub(r"[`^]\r?\n", " ", command), in_script, esc="")
    if hit:
        return {"category": hit[0], "pattern": "run:" + hit[1].split(" ")[0], "description": hit[1], "command": command[:500]}
    return None


# ── 2026-11-09 승인 요청 불변성 ──────────────────────────────────────────
# 요청 번호를 명령+폴더 지문으로만 정하면, 범위(HEAD·스크립트 내용)가 달라져도 같은 행을 덮어쓰고
# 실행 완료·만료 기록도 다시 요청할 때 덮였다. → 범위 지문(scope)을 저장하고, 범위가 다르거나
# 이전 요청이 끝났으면 항상 새 번호로 새 행을 만든다. 기존 행은 상태 전이(승인·소비·결과·만료) 외에 고치지 않는다.
detect_risk.in_script = lambda command: detect_risk(command, in_script=True)   # 훅이 실행할 스크립트 본문을 볼 때 쓴다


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
