"""a3137f0e 호출자 실제 연결 추적 (f1cc71ef 후속) — 파일명 참조 후보를 실행 연결 종류로 다시 분류.
실행 연결 = ① Python AST import/ImportFrom · import_module/load_script/spec_from_file_location 문자열 인자 ② 셸·배치·PS1 의 실행 줄(python|py|bash|sh|cmd|call|powershell|&|source|.) 인자 ③ settings.json 훅 command ④ subprocess/os.system 계열 리스트·문자열 인자.
문서(.md/.txt)·시험(tests/)·주석·동명 다른 경로는 «후보만» 으로 분리. 재현: python -X utf8 이 파일 (저장소 루트에서)."""
import ast, json, os, re, subprocess, collections
P = '.ai-collab/evidence/R375/a3137f0e_ext_ledger_20261215.json'
d = json.load(open(P, encoding='utf-8'))
rows = d['rows']
unk = sorted({r['file'] for r in rows if str(r.get('caller', '')).startswith('호출자 미확인')})
files = [f for f in subprocess.run(['git', 'ls-files'], capture_output=True, text=True, encoding='utf-8').stdout.split('\n')
         if f and not f.startswith('.ai-collab/')]
EXEC_EXT = ('.py', '.sh', '.bat', '.cmd', '.ps1', '.vbs')
RUN_RX = re.compile(r'(?:^|[\s;&|(])(?:python3?|py|bash|sh|cmd(?:\.exe)?\s+/c|call|powershell(?:\.exe)?[^\n]*?-File|source|\.|&|wscript|cscript|exec|nohup|start)\s+[^\n]*', re.I)
LOAD_FN = {'import_module', 'load_script', 'spec_from_file_location', 'run_path'}
SUBP = {'run', 'Popen', 'call', 'check_call', 'check_output', 'system'}
def src(f):
    try:
        return open(f, encoding='utf-8', errors='replace').read()
    except OSError:
        return ''
def py_links(text, base, mod):
    out = set()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return out
    for n in ast.walk(tree):
        if isinstance(n, ast.Import) and any(a.name.split('.')[-1] == mod for a in n.names):
            out.add('import')
        elif isinstance(n, ast.ImportFrom) and n.module and n.module.split('.')[-1] == mod:
            out.add('import')
        elif isinstance(n, ast.Call):
            fn = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, 'id', '')
            strs = [c.value for c in ast.walk(n) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
            hit = any(s == mod or s == mod.replace('_', '-') or s.endswith('/' + base) or s.endswith('\\' + base) or s == base for s in strs)
            if hit and fn in LOAD_FN:
                out.add('동적 로드')
            elif hit and fn in SUBP:
                out.add('subprocess 실행')
    return out
def sh_links(text, base):
    return {'셸 실행 줄'} if any(base in m.group(0) for m in RUN_RX.finditer(text) if not m.group(0).lstrip().startswith('#')) else set()
texts = {f: src(f) for f in files}
res = {}
for f in unk:
    base = os.path.basename(f); mod = os.path.splitext(base)[0]
    strong, weak = collections.defaultdict(set), collections.defaultdict(set)
    for g, t in texts.items():
        if g == f or (base not in t and mod not in t):
            continue
        is_test = '/tests/' in g or os.path.basename(g).startswith('test_')
        if g.endswith('settings.json') and base in t:
            strong['훅 등록(settings.json)'].add(g); continue
        links = set()
        if g.endswith('.py'):
            links = py_links(t, base, mod)
        elif g.endswith(EXEC_EXT):
            links = sh_links(t, base)
        if links and not is_test:
            kind = '설치·배포 진입점' if g.startswith('setup/') else '실행 연결(' + '·'.join(sorted(links)) + ')'
            strong[kind].add(g)
        elif links and is_test:
            weak['시험만'].add(g)
        elif g.endswith(('.md', '.txt')):
            weak['문서 언급만'].add(g)
        else:
            weak['이름 언급(실행 연결 아님)'].add(g)
    if strong:
        k = sorted(strong, key=lambda x: (x != '훅 등록(settings.json)', x))[0]
        res[f] = {'class': k, 'proven': True, 'refs': sorted(strong[k])[:5]}
    elif weak:
        k = next(x for x in ('시험만', '이름 언급(실행 연결 아님)', '문서 언급만') if x in weak)
        res[f] = {'class': 'UNKNOWN · ' + k, 'proven': False, 'refs': sorted(weak[k])[:5]}
    else:
        res[f] = {'class': 'UNKNOWN · 참조 없음(수동 실행·고아 후보)', 'proven': False, 'refs': []}
pts = collections.Counter(); proven = 0
for r in rows:
    if r['file'] in res:
        r['caller_resolved'] = res[r['file']]
        pts[res[r['file']]['class']] += 1
        proven += res[r['file']]['proven']
d.pop('caller_resolution_20261215', None)
d['caller_resolution'] = {'method': __doc__.strip().split('\n')[1], 'unknown_files': len(unk), 'unknown_points': sum(pts.values()), 'proven_points': proven, 'points_by_class': dict(pts)}
json.dump(d, open(P, 'w', encoding='utf-8', newline='\n'), ensure_ascii=False, indent=1)
print('files', len(unk), 'points', sum(pts.values()), 'proven', proven)
for k, v in pts.most_common():
    print(v, k)
