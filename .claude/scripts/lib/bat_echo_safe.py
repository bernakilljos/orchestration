"""배치 echo/rem 줄을 «구문만 검사» 용으로 무해하게 만든다 (12-27 결함 점검 영역0 #1 · 96차 #1·#3·#4).

audit-all.py · audit-bat-lines.py 가 배치 파일의 echo 줄을 뽑아 cmd 로 실행해 한글 깨짐을 본다.
줄을 그대로 실행하면 뒤의 > >> | & 와 %VAR% 값 속 연산자까지 실제로 돌아
SessionEnd·Stop 마다 %TARGET%\\.claude\\* (TARGET 빈 값 = 드라이브 루트)·%TEMP%\\_setup_elevate.bat 을 썼다.

규칙 (cmd 해석 순서 그대로):
  1. %VAR%·!VAR! 은 cmd 가 연산자 해석 전에 값으로 바꾼다 → 고정 글자 V 로 바꾼다 (%% 는 글자 % 그대로)
  2. 따옴표 밖 · ^ 이스케이프 아닌 < > | & 앞에서 자른다
  3. 끝에 남은 홀수 개 ^ 는 줄 이어짐(다음 줄 삼킴)이라 하나 뗀다
"""
import re

# 97차 #1·#2: 한 번에 왼쪽부터 — %% 를 먼저 짝으로 소비(글자 % 그대로)해야 %%a%% 가 %V% 로 바뀌어 환경 변수 V 값이
#   실행되지 않는다 · 위치 인자(%1·%~f0·%*) 도 값으로 바뀌므로 V (짝이 밀려 문구가 달라지던 것)
_RE_PCT_VAR = re.compile(r"%%|%\*|%~[a-zA-Z$:]*[0-9]|%[0-9]|%[^%\r\n]+%")
_RE_BANG_VAR = re.compile(r"![^!\r\n]+!")


def echo_text_only(line: str) -> str:
    s = _RE_PCT_VAR.sub(lambda m: m.group() if m.group() == "%%" else "V", line)
    s = _RE_BANG_VAR.sub("V", s)
    in_q, i, cut = False, 0, len(s)
    while i < len(s):
        c = s[i]
        if c == '"':
            in_q = not in_q
        elif c == "^" and not in_q:
            i += 2
            continue
        elif not in_q and c in "<>|&":
            cut = i
            break
        i += 1
    s = s[:cut].rstrip()
    tail = len(s) - len(s.rstrip("^"))
    if tail % 2:
        s = s[:-1].rstrip()
    return s
