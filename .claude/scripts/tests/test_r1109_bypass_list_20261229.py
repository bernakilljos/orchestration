"""R1109 (12-24 사용자 지시 «우회 회귀 목록을 시험 파일로 고정»): 같은 결과를 내는 다른 명령 꼴이 승인도 차단도 없이 통과하면 실패.
명령은 글자로만 넘긴다 (실행·승인 요청 없음). 되돌릴 수 있는 commit --amend·rebase 는 묻지 않는 쪽이 정해진 동작이다."""
import base64
import importlib.util
import json
import sys
from pathlib import Path

import pytest

S = Path(__file__).resolve().parents[1]
HOOKS = S.parent / "hooks"
sys.path.insert(0, str(HOOKS / "prompt"))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


AG = _load("ag_r1109", S / "approval-gate.py")
AGD = _load("agd_r1109", HOOKS / "tool" / "approval_gate_detect.py")
BD = _load("bd_r1109", HOOKS / "tool" / "block_dangerous_bash.py")
D = "C:/data/x"


def _asked(cmd):
    """승인 훅의 1차 거르기(입력 JSON 전체를 본다)와 판정 함수를 둘 다 지나야 승인 요청이 생긴다."""
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})
    return bool(AGD._RISKWORD.search(raw)) and AG.detect_risk(cmd) is not None


@pytest.mark.parametrize("cmd", [
    f"python -c \"import shutil; shutil.rmtree('{D}')\"",
    "git clean -d -f", "git clean -q -fd", "git -C x clean -d -f", "git -C 'a b' clean -fd", "git clean -d . --force",
    f"python - <<'E'\nimport shutil\nshutil.rmtree('{D}')\nE",
    f"node -e \"require('fs').rmSync('{D}',{{recursive:true}})\"",
    f"node --eval \"const fs=require('fs'); fs.rmdirSync('{D}')\"",
    f"node - <<'E'\nrequire('fs').rmSync('{D}',{{recursive:true}})\nE",
    f"echo x\nnodejs -e \"require('fs').promises.rm('{D}',{{recursive:true}})\"",
    f": > {D}/a.db",
    f"cd {D} && : >a.db",
    f"node -e \"console.log(require('fs').rmSync('{D}',{{recursive:true}}))\"", f"node -e \"const f=require('fs'); f.mkdirSync('{D}',{{recursive:true}}); f.rmSync('{D}',{{recursive:true}})\"",
    f"node -e \"fsPromises.rm('{D}',{{recursive:true}})\"",
    f"node -e \"import('fs').then(m=>m.rm('{D}',{{recursive:true}}))\"",
    f"node --require={'a' * 90}.js -e \"f.rm('{D}',{{recursive:true}})\"",
    f"ls {D} | xargs shred",
    "git ls-files | xargs -0 shred",
    f"x=`timeout 5 shred {D}/a`",
    f"ssh h timeout 5 shred {D}/a",
    f"ssh -p 22 u@h 'shred {D}/a'",
    "ssh h timeout 5 dd if=/dev/zero of=/dev/sda",
    f"ls {D} | busybox xargs shred -u",
    f"shred -u {D}/a.db",
    f"ls {D} | xargs -0 -n 1 shred -u",
    f"find {D} -type f -exec shred -u {{}} +",
    f"sudo -n /usr/bin/shred {D}/a",
    f"bash -c 'shred {D}/a'",
    f"bash -c ': > {D}/a.db'",
    f"bash -lc 'shred {D}/a'",
    f"ls {D} | xargs -I {{}} shred -u {{}}",
    f"timeout 5 shred {D}/a",
    f"nohup dd if=/dev/zero of={D}/a.db",
    f"env A=1 shred {D}/a",
    f"{{ : > {D}/a.db; }}",
    f"powershell -Command \"Remove-Item -Force -Recurse {D}\"",
    f"Remove-Item {D} -Recurse",
    f"node -e \"const {{rm}}=require('fs/promises'); rm('{D}',{{recursive:true}})\"",
    f"echo \"require('fs').rmSync('{D}',{{recursive:true}})\" | node",
    "bash -c \"$(base64 -d a.txt)\"",
    "eval \"$(echo ZWNobw== | base64 --decode)\"",
    "source <(base64 -d a.txt)",
    "base64 -d a.txt | python3 -u",
    "base64 -d a.txt | . /dev/stdin",
    "base64 -d a.txt | xargs -0 bash -c",
    "powershell -enc " + base64.b64encode("git reset --hard".encode("utf-16-le")).decode(),
    "pwsh -EncodedCommand " + base64.b64encode("sqlcmd -Q 'DROP TABLE t'".encode("utf-16-le")).decode(),
    f"dd bs=1M if=/dev/zero of={D}/a.db",
    f"dd of={D}/a.db if=/dev/zero",
    "echo ZWNobw== | base64 -d | bash",
    "base64 --decode a.txt | sh",
    "base64 -i -d a.txt | gunzip | /bin/bash",
    "base64 -di a.txt | python3 -",
    "git filter-branch --all",
    "echo 'delete refs/heads/x' | git update-ref --stdin", "git update-ref refs/heads/x " + "0" * 40, "git-filter-repo --path a", "git-filter-branch --all",
    "python -m git_filter_repo --path a", "git rebase -x'git filter-branch --all' main", "git rebase -ix 'git filter-branch' main",
    "git -c alias.z='!git filter-branch' z", "uv run python -c \"import os; os.system('git filter-branch --all')\"", "printf 'git %s\\n' filter-branch | bash",
    "python -c \"print('see `git filter-branch` docs')\"",      # 큰따옴표 안의 백틱은 셸이 먼저 실행한다
    "python -c \"import subprocess,os; subprocess.run(['git','-C',os.getcwd(),'filter-branch'])\"", "python -c \"cmd='git filter-branch --all'; os.system(cmd)\"",
    "python -c \"args=['git','update-ref','-d','r']; subprocess.run(args)\"", "python -c \"os.system('echo (1) && git filter-branch --all')\"", "python -c \"os.execvpe('git', ['git','filter-branch'], {})\"",
    "python -c \"subprocess.run([shutil.which('git'),'filter-branch'])\"", "python - <<'E'\ndef g(*a): return subprocess.run(['git', *a])\ng('filter-branch', '--all')\nE\n",
    "git reflog expire --expire now --all", "git prune", "git -c gc.reflogExpire=now gc", "uv run --with rich git filter-branch", "printf 'echo\\ngit filter-branch\\n' | bash",
    "git reflog expire --expire=now --all", "git gc --prune=now", "ruby -e 'system \"git filter-branch\"'", "perl -e '`git filter-branch`'",
    "node -e \"require('child_process').execSync('git filter-branch')\"", "python - <<'E'\nimport subprocess\nsubprocess.run(\n    ['git', 'filter-branch'])\nE\n",
    "python -c \"import os; os.system('git filter-branch --all')\"", "python -c \"import subprocess; subprocess.run(['git', 'update-ref', '-d', 'refs/heads/x'])\"",
    "git rebase --exec 'git update-ref -d refs/heads/x' main", "git rebase --exec='git filter-branch' main", "git submodule foreach 'git filter-branch --all'",
    "git submodule foreach --recursive git update-ref -d refs/heads/x", "git bisect run git filter-branch",
    "echo -n 'git filter-branch' | sh", "printf '%s\\n' 'git filter-branch' | bash", "printf 'git filter-branch' | bash",
    "\"$GIT\" update-ref -d refs/heads/x", "$git filter-branch --all", "\"$(which git)\" filter-branch", "C:\\Git\\cmd\\git.exe update-ref -d refs/heads/x",
    "git filter-repo --path a.txt --invert-paths",
    "git update-ref -d refs/heads/x",
    "git -C /c/repo update-ref -d refs/heads/x",
    f"su root -c 'shred {D}/a'", f"flock l -c 'shred {D}/a'", f"\"$SHELL\" -c 'shred {D}/a'", f"ash -c ': > {D}/a'",
    f"bash -o pipefail -c 'shred {D}/a'", f"bash --rcfile x -c 'shred {D}/a'", f"bash -O extglob -c 'shred {D}/a'",
    f"timeout -s KILL 5 shred {D}/a", f"cmd //c shred {D}/a", f"FOO=1 shred {D}/a", f"! shred {D}/a", "ls | xargs -d '\\n' shred -u",
    f"if true; then shred {D}/a; fi", f"sudo timeout 5 nice -n 5 shred {D}/a",
    "base64 -d a | env bash", "base64 -d a | nohup bash", "base64 -d a | timeout 5 bash", "bash <<< \"$(base64 -d a)\"",
    f"echo \"require('fs').rmSync('{D}',{{recursive:true}})\" | node --input-type=module", f"node -e \"fs['rmSync']('{D}',{{recursive:true}})\"",
    "powershell /e " + base64.b64encode("git reset --hard".encode("utf-16-le")).decode(),
    "powershell -enc:" + base64.b64encode("git reset --hard".encode("utf-16-le")).decode(),
    f"Remove-Item {D} -r -fo", f"rd {D} -Recurse",
    f"powershell -Command rd {D} -r -fo", f"pwsh -c rmdir {D} -r", f"Invoke-Command -ScriptBlock rd {D} -r", f"rd \"{D}/a&b\" -r", f"rd {D} 2>&1 -r",
    f"timeout 9 ssh h shred {D}/a", f"ls {D} | xargs -0I {{}} shred -u {{}}",
    f"for h in a b; do ssh $h shred -u {D}/a; done", f"FOO=1 ssh h shred {D}/a", f"bash -c 'ssh h shred {D}/a'", f"/usr/bin/ssh h shred {D}/a", f"sshpass -p x ssh h shred {D}/a",
    f"{{ ssh h shred {D}/a; }}", f"timeout -k KILL 5 shred {D}/a", f"doas -nu root shred {D}/a", f"env -iu V shred {D}/a", f"parallel --tmpdir /tmp shred ::: {D}/a",
    # 설계 검증 12-29 12:42: 낱말 분해로 바꾸며 놓친 꼴
    "base64 -d a | bash 2>/dev/null", "base64 -d a | sh > log", "base64 -d a | bash -s -- prod", "base64 -d a | bash -o pipefail", "openssl base64 -d -in a | sh",
    f"docker exec c sh -c 'shred {D}/a'", f"wsl bash -c \"shred {D}/a\"", f"kubectl exec p -- sh -c 'shred {D}/a'", f"find {D} -exec sh -c 'shred -u \"$1\"' _ {{}} \\;",
    f"gci {D} | % {{ Remove-Item $_ -r -fo }}", f"try {{ rd {D} -r }} catch {{ }}", f"$null = Remove-Item {D} -r", f"Invoke-Command {{ rd {D} -r }}", f"powershell -NoProfile \"rd {D} -r\"",
    f"powershell -ExecutionPolicy Bypass \"rd {D} -r\"", f"rd {D} -r:$true", f"gci {D} | Remove-Item -Force -r", "rd .\\d\\ -r", f"Remove-Item {D} `\n -r", f"echo a\nrd {D} -r", f"ri {D} -r",
    f"(( x = 1<<4 ))\nshred -u {D}/a", f": >| {D}/a", f"time -p shred {D}/a", f"function f {{ shred {D}/a; }}", f"2>/dev/null shred {D}/a", f"cat <<E | bash\nshred -u {D}/a\nE",
    f"echo `shred -u {D}/a`", f"echo \"x `shred -u {D}/a`\"", f"rd \"{D}/a;b\" -r", f"rd \"{D}/a | b\" -r", f"bash <<'E'\nshred -u {D}/a\nE",
    f"bash <<< 'shred -u {D}/a'", f"bash <<< 'rd {D}/a -r'", f"echo 'shred -u {D}/a' | bash", f"printf 'shred -u {D}/a' | sudo sh -s", f"watch -n1 'shred {D}/a'",
    f"trap 'shred {D}/a' EXIT", "base64 -d a | python3 -X utf8", "base64 -d a | python -W ignore", "base64 -d a | ruby", f"rm {D}/x -r -fo", f"del {D}/x -Recurse", f"erase {D}/x -r -fo",
    "git --git-dir /x/.git filter-repo --path a", "git -c a=b update-ref -d refs/heads/x",
    "bash <(echo eA== | base64 -d)", "(base64 -d x) | bash", "echo eA== | base64 -d | (bash)", "base64 -d x |& bash", f"bash -c -e 'shred {D}/a'",
    f"bash -c -- 'shred {D}/a'", f"flock /tmp/l shred {D}/a", f"flock -w 5 /tmp/l -c 'shred {D}/a'", f"env -S 'shred {D}/a'", f"env -i -S 'shred {D}/a'",
    f"env --split-string='shred {D}/a'", f"script -q -c 'shred {D}/a' /dev/null", f"wsl shred {D}/a", f"wsl -d Ubuntu -- shred {D}/a", f"docker exec -it c shred {D}/a",
    f"docker exec -u root c shred {D}/a", f"chroot /mnt shred {D}/a", f"taskset -c 0 shred {D}/a", f"taskset 0x1 shred {D}/a",
    "python - <<'E'\nfor c in ['git filter-branch --all']:\n    os.system(c)\nE",
    "python - <<'E'\na, b = 'git', 'filter-branch'\nsubprocess.run([a, b])\nE",
    "python - <<'E'\ncmd=['git']\ncmd.append('filter-branch')\nsubprocess.run(cmd)\nE",
    "python - <<'E'\ncmd=['git']\ncmd.extend(['filter-branch'])\nsubprocess.run(cmd)\nE",
    "python - <<'E'\nsubprocess.Popen(['bash'], stdin=-1).communicate(b'git filter-branch')\nE",
    "python - <<'E'\nos.system('git log -1 && git filter-branch --all')\nE",
    "python - <<'E'\nos.system('git commit -am x && git filter-branch')\nE",
    "python - <<'E'\nsubprocess.run('git show HEAD; git update-ref -d refs/heads/x', shell=True)\nE",
    "python - <<'E'\nd = {}\nd['c']='git filter-branch'\nos.system(d['c'])\nE",
    "python - <<'E'\nA.c='git filter-branch'\nos.system(A.c)\nE",
    "python - <<'E'\ncmds = ['git filter-branch']\nlist(os.system(c) for c in cmds)\nE",
    "python - <<'E'\nprint(os.system('git filter-branch'))\nE",
    "python - <<'E'\np = subprocess.Popen(['sh'], stdin=-1)\np.stdin.write('git filter-branch')\nE",
    "python - <<'E'\ns = 'git '\ns += 'filter-branch'\nos.system(s)\nE",
    "python - <<'E'\ndef go():\n    g('filter-branch')\ndef g(*a):\n    subprocess.run(['git', *a])\ngo()\nE",
    'ruby -e \'system "cd r && git filter-branch"\'',
    "ruby -e '`cd r && git filter-branch`'",
    'ruby -e \'system "sh", "-c", "git filter-branch"\'',
    'perl -e \'exec "env git filter-branch"\'',
    'git reflog expire --expire=1.second.ago --all',
    'uv --directory x run git filter-branch',
    "python - <<'E'\nx: int\nos.system('git filter-branch')\nE",
    "python - <<'E'\nimport dataclasses\n@dataclasses.dataclass\nclass A:\n    n: int\nsubprocess.run(['git', 'filter-branch'])\nE",
    "python - <<'E'\nsubprocess.run('git X --all'.replace('X','filter-branch'), shell=True)\nE",
    'python - <<\'E\'\nexec(compile("import os; os.system(\'git filter-branch --all\')", \'x\', \'exec\'))\nE',
    "python - <<'E'\nop='filter-branch'\nsubprocess.run(['git',op], env={'PATH':'a;b'})\nE",
    "python - <<'E'\nop='filter-branch'\nsubprocess.run(['git',op], cwd='C:/a&b')\nE",
    "python - <<'E'\nclass C:\n    cmd='git filter-branch'\nos.system(C.cmd)\nE",
    "python - <<'E'\ndef mk():\n    return ['git', 'filter-branch']\nsubprocess.run(mk())\nE",
    'git reflog expire --expire=0.days --all', 'git reflog expire --expire=0days --all', 'git reflog expire --expire-unreachable=0.day --all', 'G=git; $G prune',
    'ruby -ropen3 -e \'Open3.capture3 "git","filter-branch"\'',
    "python - <<'E'\nimport subprocess\ncmd='git filter-branch --all'\nr = subprocess.run(cmd, shell=True)\nE",
    "python - <<'E'\ncmd=['git','filter-branch']\nres = subprocess.run(cmd, check=True)\nE",
    "python - <<'E'\ncmd='git filter-branch'\nrc = os.system(cmd)\nE",
    "python - <<'E'\nclass C:\n    def c(self):\n        return 'git filter-branch'\nos.system(C().c())\nE",
    "python - <<'E'\nclass C:\n    @property\n    def cmd(self):\n        return 'git filter-branch'\nos.system(C().cmd)\nE",
    'ruby -e \'c="git filter-branch --all"; system c\'',
    'perl -e \'$c="git filter-branch"; system $c\'',
    'ruby -e \'c="git filter-branch"; puts `#{c}`\'',
    'openssl enc -d -a -in p.txt | sh', 'git clean --force -d', 'git clean -d --force', 'git tag -fd v1', 'git tag --del v1', 'git worktree remove --forc ../w', 'git symbolic-ref -d refs/heads/x', 'git reflog drop --all', 'git tag -d v1.0', 'git -C sub tag --delete v1', 'git worktree remove --force ../w', 'git worktree remove ../w -f',
    "python -c \"import subprocess; r='.'; subprocess.run(['git','-C',r,'reflog','expire','--expire=now','--all'])\"",
    "python -c \"import subprocess,sys; subprocess.run(['git','-C',sys.argv[1],'gc','--prune=now'])\" .",
    "python - <<'EOF'\nimport subprocess\nfor r in ['.']:\n    subprocess.run(['git','-C',r,'symbolic-ref','-d','refs/x'])\nEOF",
    "python -c \"import os; r='.'; os.system(f'git -C {r} reflog delete HEAD@{{0}}')\"",
    'Set-Location C:\\work\\; git reflog expire --expire=now --all', 'git -C C:\\repo\\ reflog delete HEAD@{0}',
    "Start-Process git -ArgumentList 'reflog','expire','--expire=now','--all' -NoNewWindow -Wait", 'Start-Process git -ArgumentList "update-ref -d refs/heads/x" -WindowStyle Hidden',
    'git reflog delete --rewrite HEAD@{1}',
])
def test_bypass_form_is_asked(cmd):
    assert _asked(cmd), cmd


@pytest.mark.parametrize("cmd", [f"dd if=/dev/zero of={D}/a.db",
                                 "powershell -EncodedCommand " + base64.b64encode(f"Remove-Item -Recurse -Force {D}".encode("utf-16-le")).decode()])
def test_fixed_block_form_is_denied(cmd):
    ctx = type("Ctx", (), {"raw": json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})})()
    assert json.loads(BD.run(ctx).out)["hookSpecificOutput"]["permissionDecision"] == "deny"


@pytest.mark.parametrize("cmd", [
    "rmdir a && cp -r b c",
    "rd a & ls -r",
    "grep -rn rd . -r",
    "echo rmdir then use -r flag",
    "cat notes.md | grep 'update-ref x -d'", "python -c \"print('git filter-branch')\"", "git log --grep='git filter-branch'", "echo 'shred a' > a.md", "echo 'shred a' | cat",
    "echo 'ls -r' | bash", "watch -n1 'ls -r'", "trap 'echo x' EXIT", "bash <<< 'ls -r'", "cat a | python3 -X utf8 b.py", "del a.txt",
    "docker exec c ls -r /x", "docker exec c grep shred a.txt", "flock /tmp/l python a.py", "env -S 'python -u' a.py", "bash <(cat a.sh)", "diff <(base64 -d a) <(base64 -d b)",
    "(cd a; ls) | bash -c 'cat'", "wsl ls -r", "taskset -c 0 python a.py", "script -q -c 'ls -r' /dev/null", "base64 -d a > b; (bash run.sh)", "ls |& tee a.log",
    "ls | xargs -0 grep -l shred", "ls | xargs -0 grep shred", "ls | xargs -n1 grep shred", "ls | xargs -I {} grep shred {}", "stdbuf -oL grep shred a.txt",
    "cat > a.md <<'E'\n지울 때는 `shred -u a` 를 쓴다\nE", "cat > a.md <<'E'\nuse ssh to shred files\nE", "echo '- `dd of=x` 설명'",
    "grep -c rd . -r", "grep -c rmdir src -r", "rmdir a &ls -r", "echo sudo rd then -r", "ls | xargs -r grep shred", "env -i grep shred a",
    "cat > a.md <<'E' && bash c.sh\nshred -u a 를 쓰지 않는다\nE", "bash run.sh <<'E'\nshred -u a\nE", "ssh h 'cat > f' <<'E'\nshred -u a\nE", "base64 -d a | bash run.sh",
    "echo $((1<<4))\ngrep shred a", "ls {a,b}", "awk '{ print }' a", "docker exec c ls -r /tmp", "rd .\\d\\", "find . -name '*.py' -exec grep -l shred {} +",
    "echo 'a; shred b'", "git commit -m 'shred -u a 를 막음'", "# shred -u a", "cat a.txt | grep -v 'dd of=' | sort",
    "shred --help",
    "command -v shred",
    "node -e \"cache.rm(key)\"", "node -e \"console.log('rmSync recursive')\"", f"node -e \"const f=require('fs'); f.mkdirSync('{D}',{{recursive:true}}); f.rmSync('{D}/a.txt')\"",
    "ssh h ls -r /tmp",
    "git commit --amend -m x", "git rebase --autostash origin/main", "git update-ref refs/heads/x HEAD",
    "node -e \"console.log(1)\"", "node build.js", "npm run build", "base64 a.png > a.txt", "base64 -d a.txt > a.png",
    "node -e \"require('fs').unlinkSync('a.tmp')\"", "node -e \"require('fs').rmSync('a.tmp')\"",
    "python -c \"print('{:>10}'.format(1))\"", "python -c \"print(f'{x: >8}')\"", "grep -c shred notes.md", "grep -e base64 -d skip a.txt", "x=$(base64 -d a.txt)",
    "powershell -enc " + base64.b64encode("Get-ChildItem".encode("utf-16-le")).decode(), "node -e \"form(1)\"",
    "base64 -d a.txt | python -m json.tool", "base64 -d a.txt | node parse.js", "base64 a.png | wc -c",
    "python - <<'E'\nopen('a.md','w').write('never use `git filter-branch` here')\nE\n", "python -c 'print(\"see `git filter-branch` docs\")'",
    "python -c \"d = {'run': 'git filter-branch'}\"", "python - <<'E'\nimport subprocess\nsubprocess.run(['git', 'status'])\nprint('git filter-branch')\nE\n",
    "python -c \"db.execute('insert into t values(?)', ['git filter-branch'])\"", "git reflog -5", "git gc", "git prune -n", "git remote prune origin", "git update-ref refs/heads/new HEAD " + "0" * 40,
    "python -c \"subprocess.run(['git','commit','-m','stop using git filter-branch'])\"", "python -c \"print('subprocess.run([git, filter-branch])')\"", "git reflog expire --expire=90.days --all", "git rebase -i main", "uv run pytest -q",
    "git submodule foreach 'git status'", "git rebase --exec 'make test' main", "printf '%s\\n' 'git filter-branch' | cat", "$git status", "python run.py 'git filter-branch'",
    "git log --grep=filter-branch", "git grep -n filter-repo", "git checkout fix-filter-branch", "git add dd.txt", "dd if=a.bin of=/dev/null",
    "node -e \"cache.rm(key); o={recursive:true}\"", "node server.js -p 3000 && echo 'q.rm(1) recursive'", "command -v shred >/dev/null",
    "echo \"first time : > 5\"", "echo what to do shred it", "rmdir empty", "cp -r a b",
    "grep -n shred notes.md", "ls shredded", ": > /dev/null", "python -c \"print('a: > b')\"", "echo done",
    "python - <<'E'\nmsg = 'git filter-branch 를 쓰지 않는다'\nsubprocess.run(['git', 'commit', '-m', msg])\nE",
    "python - <<'E'\nt = 'git filter-branch'\nprint(t)\nsubprocess.run(['ls'])\nE",
    "python - <<'E'\nsubprocess.run(['git','commit','-filter-branch','-'], input='git filter-branch 금지')\nE",
    "python - <<'E'\nfor x in ['git filter-branch']:\n    print(x)\nsubprocess.run(['git','status'])\nE",
    "python - <<'E'\np = s.replace('git filter-branch', 'x')\nsubprocess.run(['ls'])\nE",
    'python - <<\'E\'\nsubprocess.run("git commit -m \'git filter-branch 금지\'", shell=True)\nE',
    '"$NPM" prune', '$DOCKER prune', 'git reflog expire --dry-run --expire=now --all', 'git reflog expire --expire=never --all',
    "python - <<'E'\nx: int\nsubprocess.run(['ls'])\nE",
    "python - <<'E'\nsubprocess.run(['ls'])\nraise SystemExit('git filter-branch 를 쓰지 않는다')\nE",
    "python - <<'E'\ndef why():\n    return 'git filter-branch 금지'\nsubprocess.run(['ls'])\nprint(why())\nE",
    'ruby -e \'puts "the system: git filter-branch --all"\'',
    "python - <<'E'\nimport json,subprocess\nr = subprocess.run(['git','status'])\njson.dump({'a': txt.replace('git filter-branch','')}, f)\nE",
    "gh pr create --body 'node -e 의 fs.rmSync recursive 차단'", 'node -e "console.log(1)" && ls docs/rmSync-recursive.md', "git log --grep='eval $(base64 -d)'",
    "printf '%s\\n' 'bash -c \"$(echo x | base64 -d)\"'", 'git tag -m "-d 옵션 설명" v1', 'git tag --list v1', 'git symbolic-ref HEAD', 'git reflog show', 'git tag v1.0', 'git tag -a v1 -m x', 'git tag -l', 'git worktree remove ../w', 'git worktree list', 'git reflog expire --dry-run --expire=now --all',
    "python -c \"import subprocess; r='.'; subprocess.run(['git','-C',r,'reflog','show'])\"", "python -c \"import subprocess; r='.'; subprocess.run(['git','-C',r,'gc','--auto'])\"",
    "Start-Process git -ArgumentList 'status' -NoNewWindow -Wait",
])
def test_ordinary_form_is_not_asked(cmd):
    assert AG.detect_risk(cmd) is None, cmd


def test_marker_files_inside_a_script_are_not_asked():
    """저장소 셸 훅의 «: > 표식» 은 흔한 꼴 — 실행할 스크립트 본문에서는 묻지 않고, 직접 친 명령에서는 묻는다."""
    body = '#!/bin/bash\n: > "$MARK"\necho ok\n'
    assert AG.detect_risk.in_script(body) is None
    assert AG.detect_risk(body)["description"] == AG._EMPTY_FILE
    assert AG.detect_risk.in_script(body + f"shred {D}/a\n") is not None


@pytest.mark.timing   # 01-02 게이트 5520dbe774da: 병렬 단계에서 1회 실패 · 단독 재시험 통과 · 단독 실측은 선형 → 병렬 뒤 단독 단계에서 실행 (기준 10배는 그대로)
@pytest.mark.parametrize("unit", ["do/", "xargs -a ", "node - ", "| base64 -d ", "dd ", "node -e ", "git update-ref ", "git filter- ", "python -c 'run(git ' ", "python -c 'run(git update-ref ' ", "printf %s a ", "base64 -d ", ": ", "shred", "xargs -I 5 ", "xargs -I a=1 ", "sh -a ", "eval $(", "{ ", "| node ",
                                  "x=/do ", "a=;do ", "-/do ", "-exec ", "sh ", "su -", "; env A=1 ", ";sudo ", "| timeout 5 ", "node -r a ", "rd -", "ssh ", "ssh -a b ", "=`", "; ssh -", "rd a&", "xargs -0 ", ">&1 ", "rd x >&1 ", "-c rd ", "'", "\"", "\"`", "\"$(", "$(", "`", "(", "<<E ", "<<E\n", "{ x", "bash -c '", "sh;", "sh <<a;", "$((", "((", "docker sh -c ", "% { ", "<<< a ", "echo a | bash ", "watch 'a b' ", "trap a ", "bash <(base64 -d ", ") |"])
def test_long_input_does_not_blow_up(unit):
    """추가한 식이 긴 입력에서 급격히 느려지면 훅 시간을 넘긴다. 시간 대신 길이 4배일 때의 비율로 본다 (선형 4 · 제곱 16)."""
    import re
    import time
    mine = [re.compile(p, re.I | re.M) for ps in AG.RISK_PATTERNS.values() for p, d in ps if d.startswith(("node -e", "base64"))]
    assert len(mine) == 2

    def took(n):
        best = 9.0
        for _ in range(3):
            t0 = time.perf_counter()
            for p in mine:
                p.search(unit * n)
            AG._run_risk(unit * n)
            best = min(best, time.perf_counter() - t0)
        return best
    took(10)                                     # 식 컴파일 시간을 빼려고 먼저 한 번
    assert took(2000) < max(took(500), 0.002) * 10


def test_self_referring_assignments_stay_linear():
    """s = s + 'a' 40줄에 낱말 6.7만 개가 되던 것 — 글마다 많아야 두 번 읽으므로 줄 수의 4배면 읽은 횟수도 4배."""
    import ast

    def reads(n, make=lambda n: "import os\ns = 'git'\n" + "s = s + 'a'\n" * n + "os.system(s)\n"):
        seen = [0]
        real = ast.iter_child_nodes

        def spy(node):
            seen[0] += 1
            return real(node)
        ast.iter_child_nodes = spy
        try:
            assert AG._py_runs_loss(make(n)) is False
        finally:
            ast.iter_child_nodes = real
        return seen[0]
    assert reads(400) < reads(100) * 5
    first = lambda n: "import os\ns = 'git'\nos.system(s)\n" + "s = s + 'a'\n" * n      # 실행이 먼저, 대입이 뒤
    assert reads(400, first) < reads(100, first) * 5


def _hook(tmp_path, cmd, change=None, env_root=None):
    """훅·스크립트를 임시 폴더에 복사해 실제 프로세스로 돌린다 → (종료 코드, 출력)."""
    import os
    import shutil
    import subprocess
    kit = tmp_path / "kit"
    skip = shutil.ignore_patterns("tests", "__pycache__", "*.pyc")
    for d in ("hooks", "scripts", "config"):
        shutil.copytree(S.parent / d, kit / ".claude" / d, ignore=skip)
    root = env_root or kit
    for r in {kit, root}:
        (r / "plugins").mkdir(parents=True, exist_ok=True)
        (r / ".claude" / "logs").mkdir(parents=True, exist_ok=True)
    if change:
        change(kit / ".claude" / "scripts" / "approval-gate.py")
    code = ("import sys; sys.path[:0] = [r'%s', r'%s']; import approval_gate_detect as a; "
            "import _common; r = a.run(_common.Ctx(sys.stdin.read())); "
            "print('rc', r.rc if r else 0); print(r.err if r else '')") % (kit / ".claude/hooks/tool", kit / ".claude/hooks/prompt")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root), "ORCHESTRATION_ROOT": str(root), "ORCH_TEST_MODE": "1", "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", code], cwd=str(root), env=env, capture_output=True, text=True, encoding="utf-8",
                       input=json.dumps({"tool_name": "Bash", "cwd": str(root), "session_id": "s", "tool_input": {"command": cmd}}), timeout=120)
    assert p.returncode == 0, p.stderr[-800:]
    return p.stdout


RISKY = f"git -C {D} reset --hard"


@pytest.mark.parametrize("how, why", [("gone", "게이트 파일"), ("syntax", "내부 오류"), ("empty", "내부 오류")])
def test_unusable_gate_file_blocks_a_risky_command(tmp_path, how, why):
    def change(p):
        p.unlink() if how == "gone" else p.write_text("def (" if how == "syntax" else "", encoding="utf-8")
    out = _hook(tmp_path, RISKY, change)
    assert out.startswith("rc 2") and why in out, out


@pytest.mark.parametrize("cmd", ["git status", "git checkout -- .claude/scripts/approval-gate.py"])
def test_missing_gate_file_still_lets_plain_and_restore_commands_run(tmp_path, cmd):
    assert _hook(tmp_path, cmd, lambda p: p.unlink()).startswith("rc 0")


def test_broken_gate_file_can_still_be_restored(tmp_path):
    assert _hook(tmp_path, "git checkout -- .claude/scripts/approval-gate.py", lambda p: p.write_text("def (", encoding="utf-8")).startswith("rc 0")


def test_other_folder_without_a_gate_is_not_blocked(tmp_path):
    assert _hook(tmp_path, RISKY, env_root=tmp_path / "other").startswith("rc 0")


def test_broken_character_does_not_skip_the_check(tmp_path):
    """짝 없는 글자가 섞이면 지문 계산에서 오류가 나 판정 없이 통과하던 것."""
    assert _hook(tmp_path, RISKY + " # \ud800").startswith("rc 2")


def test_many_shells_sharing_one_body_is_bounded():
    """같은 줄의 셸마다 heredoc 본문을 다시 읽어 8천 자에 18초 걸리던 것 — 상한을 넘으면 묻는다."""
    import time
    text = "sh;" * 1000 + "sh <<a\n" + "echo x\n" * 1000 + "a\n"
    t0 = time.process_time()
    AG._run_risk(text)
    AG._run_risk("sh|" * 1000 + "sh <<a\n" + "echo x\n" * 1000 + "a\n")
    assert time.process_time() - t0 < 5
