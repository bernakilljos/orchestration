import json, subprocess, collections, sys, os
P = '.ai-collab/evidence/R375/a3137f0e_ext_ledger_20261215.json'
d = json.load(open(P, encoding='utf-8'))
rows = d['rows']
unk = sorted({r['file'] for r in rows if str(r.get('caller', '')).startswith('호출자 미확인')})
files = subprocess.run(['git', 'ls-files'], capture_output=True, text=True, encoding='utf-8').stdout.split('\n')
files = [f for f in files if f and not f.startswith('.ai-collab/') and os.path.splitext(f)[1] in ('.py', '.sh', '.bat', '.cmd', '.ps1', '.json', '.md', '.vbs', '.txt')]
text = {}
for f in files:
    try:
        text[f] = open(f, encoding='utf-8', errors='replace').read()
    except OSError:
        pass
def cls(ref):
    if ref.endswith('settings.json'): return '훅 등록(settings.json)'
    if '/tests/' in ref: return '시험만'
    if ref.startswith('setup/'): return '설치·배포(setup)'
    if '/commands/' in ref or '/skills/' in ref or '/agents/' in ref: return '명령·스킬 문서(사용자 호출)'
    if ref.endswith('.md') or ref.endswith('.txt'): return '문서 언급만'
    return '다른 스크립트 호출'
res = {}
for f in unk:
    base = os.path.basename(f); stem = os.path.splitext(base)[0]
    keys = {base, stem.replace('-', '_')} if f.endswith('.py') else {base}
    refs = [g for g, t in text.items() if g != f and any(k in t for k in keys)]
    kinds = sorted({cls(g) for g in refs})
    order = ['훅 등록(settings.json)', '다른 스크립트 호출', '설치·배포(setup)', '명령·스킬 문서(사용자 호출)', '시험만', '문서 언급만']
    best = next((k for k in order if k in kinds), '참조 없음(수동·고아)')
    res[f] = {'class': best, 'refs': [g for g in refs if cls(g) == best][:5]}
pts = collections.Counter()
for r in rows:
    if r['file'] in res:
        r['caller_resolved'] = res[r['file']]
        pts[res[r['file']]['class']] += 1
d['caller_resolution_20261215'] = {'method': 'git ls-files 전 파일 본문에서 파일 이름(·py 는 모듈 이름) 참조 탐색 · 가장 강한 호출 종류 1개 채택', 'files': len(unk), 'points_by_class': dict(pts)}
json.dump(d, open(P, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(len(unk), 'files'); [print(k, v) for k, v in pts.most_common()]
