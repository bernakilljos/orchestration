import json,glob,os,re,hashlib,collections,datetime
H=os.path.expanduser('~'); KIT='C:/pjt/orchestration_v1'
P={'orchestration_v1':('C--pjt-orchestration-v1','C:/pjt/orchestration_v1'),'ICMAI':('C--ICMAI-PJT','C:/ICMAI_PJT'),'IFRS':('C--IFRS-PJT','C:/IFRS_PJT')}
sh=lambda p: hashlib.sha256(open(p,'rb').read()).hexdigest()[:12] if os.path.isfile(p) else None
for n,(d,root) in P.items():
    fs=[f for b in glob.glob(H+'/.claude*/projects/'+d) for f in glob.glob(b+'/*.jsonl')]
    ev=[]; shapes=collections.Counter()
    for f in fs:
        for ln in open(f,encoding='utf-8',errors='replace'):
            if 'SessionStart' not in ln or '"attachment"' not in ln: continue
            try:o=json.loads(ln)
            except ValueError: continue
            a=o.get('attachment') or {}
            if a.get('hookEvent')!='SessionStart': continue
            shapes[(a.get('type'),tuple(sorted(a)))]+=1; ev.append((o.get('timestamp'),o.get('sessionId'),o.get('cwd'),a))
    print('##',n,'루트 있음',os.path.isdir(root),'대화 파일',len(fs),'기록',len(ev))
    for k,v in shapes.items(): print('  ',v,k[0],k[1])
    if not ev: continue
    ev.sort(key=lambda e:e[0] or ''); print('  기간',ev[0][0],ev[-1][0],'세션',len({e[1] for e in ev}))
    agg=collections.OrderedDict()
    for t,s,c,a in ev:
        cmd=str(a.get('command') or ''); m=re.findall(r'([\w./-]+\.(?:sh|py))',cmd); k=re.sub(r'^/?(CLAUDE_PROJECT_DIR/)?','',m[-1]) if m else '(명령 미기록)'
        g=agg.setdefault(k,dict(n=0,t='',rc=collections.Counter(),err=0,out=0,cwd=set(),ms=[])); g['n']+=1; g['t']=max(g['t'],t or ''); g['rc'][a.get('exitCode',('취소(시간초과 %s)'%a.get('timedOut')) if a.get('type')=='hook_cancelled' else a.get('type'))]+=1
        g['err']+=bool(a.get('stderr')); g['out']+=bool(a.get('stdout') or a.get('content')); g['cwd'].add((c or '').replace('\\','/')); g['ms'].append(a.get('durationMs') or 0)
    for k,g in agg.items():
        p=os.path.join(root,k); cur=sh(p); mt=datetime.datetime.fromtimestamp(os.path.getmtime(p),datetime.timezone.utc).isoformat()[:19] if cur else None
        print('  ',k,'n',g['n'],'rc',dict(g['rc']),'stdout있음',g['out'],'stderr있음',g['err'],'최근',g['t'][:19],'해시',cur,'kit같음',cur==sh(os.path.join(KIT,k)) if cur else None,'마지막 실행 뒤 파일 변경',(mt>g['t'][:19]) if mt else None,'최대ms',max(g['ms']))
    print('  cwd 종류',len({c for g in agg.values() for c in g['cwd']}),'루트와 같음',all(c.lower().startswith(root.lower()) for g in agg.values() for c in g['cwd']))
