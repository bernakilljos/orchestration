import { expect, test } from 'claude-code/testing'

// R375 76차 P1: 띠 칸(maxRows) 0/1/2/3/다수 — 칸을 넘지 않고, 빠진 서브·멀티는 집계로 보이고, 0 이면 그리지 않는다
const BAND = { plugin: 'token-band', surface: 'terminal', component: 'AbovePrompt' } as const
const props = (maxRows: number, bodyColumns = 100) => ({
  maxRows, bodyColumns, hasSurvey: false, isCollapsed: false, isWorking: false,
  scroll: { bodyRows: Math.max(0, maxRows - 1), offset: 0 },
}) as never

// 시험 환경엔 엔진 아래 응답자가 없다 → 사용량·세션 경로·파일·에이전트 목록을 고정값으로 (서브 1·팀원 2 실행 중)
const answer = (on: any, at = Date.UTC(2026, 11, 3, 8, 0, 0)) => {
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000 }, rateLimits: [] } }))
  on('clock.now', () => ({ value: at }))
  on('session.root', () => ({ value: 'C:/kit' }))
  on('fs.read', () => ({ value: undefined }))
  on('agent.list', () => ({ value: [
    { kind: 'local_agent', status: 'running', name: 'a', type: 't', description: '조사' },
    { kind: 'in_process_teammate', status: 'running', name: 'm1', type: 't' },
    { kind: 'in_process_teammate', status: 'idle', name: 'm2', type: 't' },
  ] }))
}

test('maxRows 에 맞춰 줄 수를 넘지 않고 빠진 줄은 집계', async ($, on) => {
  answer(on)
  for (const cap of [1, 2, 3, 6]) {
    const ui = await $.ui.mount({ ...BAND, props: props(cap) })
    const tok = await ui.find({ type: 'Text', text: /토큰/ })
    expect(tok).toBeDefined()
    const multi = await ui.find({ type: 'Text', text: /멀티 / })
    const agg = await ui.find({ type: 'Text', text: /· 멀티 \d/ })
    if (cap < 3) expect(agg).toBeDefined()
    else expect(multi).toBeDefined()
    if (cap < 2) expect(await ui.find({ type: 'Text', text: /· 서브 \d/ })).toBeDefined()
    await ui.unmount()
  }
})

test('maxRows 0 이면 띠를 그리지 않는다', async ($, on) => {
  answer(on)
  const ui = await $.ui.mount({ ...BAND, props: props(0) })
  expect(await ui.find({ type: 'Text', text: /토큰/ })).toBeUndefined()
  await ui.unmount()
})

test('좁은 폭·긴 팀원 이름에서도 집계는 줄어들지 않는 칸에 따로 (77차)', async ($, on) => {
  answer(on)
  for (const cols of [24, 40]) {
    const ui = await $.ui.mount({ ...BAND, props: props(1, cols) })
    const agg = await ui.find({ type: 'Text', text: /^ · 서브 \d · 멀티 \d$/ })
    expect(agg).toBeDefined()                       // 집계가 본문 Text 안에 섞이지 않은 별도 Text
    await ui.unmount()
  }
})

test('띠를 그리면 세션별 표시(band-alive-<세션>.json)를 남긴다 — 상태줄이 이걸 보고만 토큰 줄을 숨김 (2026-12-04)', async ($, on) => {
  answer(on, Date.UTC(2026, 11, 3, 9, 0, 0))   // 앞 시험의 30초 제한에 안 걸리게 1시간 뒤
  on('session.id', () => ({ value: 'sid-1' }))
  const writes: string[] = []
  on('fs.write', (_$: unknown, e: any) => { writes.push(String(e.path)); return { value: undefined } })
  const ui = await $.ui.mount({ ...BAND, props: props(3) })
  // 엔진이 Windows 에서 구분자를 \ 로 바꿔 넘긴다 → 구분자 무관하게 비교
  expect(writes.some(p => p.split('\\').join('/').endsWith('/.claude/state/band-alive-sid-1.json'))).toBe(true)
  await ui.unmount()
})

test('칸이 0 이어도 표시는 남긴다 — 상태줄이 칸을 다 먹어 띠가 영영 못 뜨던 교착 (2026-12-04)', async ($, on) => {
  answer(on, Date.UTC(2026, 11, 3, 10, 0, 0))   // 앞 시험들의 30초 제한에 안 걸리게
  on('session.id', () => ({ value: 'sid-0' }))
  const writes: string[] = []
  on('fs.write', (_$: unknown, e: any) => { writes.push(String(e.path)); return { value: undefined } })
  const ui = await $.ui.mount({ ...BAND, props: props(0) })
  expect(await ui.find({ type: 'Text', text: /토큰/ })).toBeUndefined()   // 0 칸이면 그리지는 않음
  expect(writes.some(p => p.split('\\').join('/').endsWith('/.claude/state/band-alive-sid-0.json'))).toBe(true)
  await ui.unmount()
})

// 2026-12-04 사용자 지시: 프로젝트 줄 = 프로젝트명 + 컨텍스트 내역 (엔진 breakdown 의 used 항목 비율 · 이름 한국어 · 모르는 이름은 그대로)
test('프로젝트 줄: 폴더 이름 + 컨텍스트 내역 · 칸 3 팀원 없음이면 멀티 대신', async ($, on) => {
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000, breakdown: { categories: [
    { name: 'Messages', tokens: 620, kind: 'used', isDeferred: false, color: 'x' },
    { name: 'Tool results', tokens: 210, kind: 'used', isDeferred: false, color: 'x' },
    { name: 'New thing', tokens: 170, kind: 'used', isDeferred: false, color: 'x' },
    { name: 'Free space', tokens: 9000, kind: 'free', isDeferred: false, color: 'x' },
  ] } }, rateLimits: [] } }))
  on('clock.now', () => ({ value: Date.UTC(2026, 11, 3, 8, 0, 0) }))
  on('session.root', () => ({ value: 'C:/work/AlphaApp' }))
  on('fs.read', () => ({ value: undefined }))
  on('agent.list', () => ({ value: [] }))
  const ui = await $.ui.mount({ ...BAND, props: props(3) })
  expect(await ui.find({ type: 'Text', text: /AlphaApp/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /대화 62% · 도구 결과 21% · New thing 17%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /멀티 / })).toBeUndefined()
  await ui.unmount()
})

// 2026-12-04 사용자 «하드웨어 | cpu ram HDD»: 값·색은 상태줄이 band-lines.json 의 hw 로 넘김 · 띠는 그리기만 · 60초 넘게 묵으면 «N분 전 값»
test('하드웨어 줄: band-lines.json hw 를 그대로 · 묵은 값은 나이 표시 · hw 없으면 칸 없음', async ($, on) => {
  const at = Date.UTC(2026, 11, 3, 11, 0, 0)
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000 }, rateLimits: [] } }))
  on('clock.now', () => ({ value: at }))
  on('session.root', () => ({ value: 'C:/work/AlphaApp' }))
  on('agent.list', () => ({ value: [] }))
  let file: string | undefined = JSON.stringify({ v: 1, ts: at / 1000 - 5, sub: [], hw: 'CPU 12% · RAM 58% · 디스크 C: 71%' })
  on('fs.read', () => ({ value: file }))
  let ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /하드웨어/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /CPU 12% · RAM 58% · 디스크 C: 71%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /분 전 값/ })).toBeUndefined()
  await ui.unmount()
  file = JSON.stringify({ v: 1, ts: at / 1000 - 600, sub: [], hw: 'CPU 12% · RAM 58% · 디스크 C: 71%' })
  ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /10분 전 값/ })).toBeDefined()
  await ui.unmount()
  file = JSON.stringify({ v: 1, ts: at / 1000 - 5, sub: [] })
  ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /하드웨어/ })).toBeUndefined()
  await ui.unmount()
})

// 2026-12-04 사용자 «push 했으면 push 완료 17:07 · 30분 뒤 사라지게»: 판정·시간 창은 상태줄 · 띠는 band-lines.json push 를 그리기만
test('컨텍스트 내역 옆 push 완료: push 값이 있을 때만', async ($, on) => {
  const at = Date.UTC(2026, 11, 3, 12, 0, 0)
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000 }, rateLimits: [] } }))
  on('clock.now', () => ({ value: at }))
  on('session.root', () => ({ value: 'C:/work/AlphaApp' }))
  on('agent.list', () => ({ value: [] }))
  let file = JSON.stringify({ v: 1, ts: at / 1000 - 5, sub: [], hw: 'CPU 10%', push: 'push 완료 17:07' })
  on('fs.read', () => ({ value: file }))
  let ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /push 완료 17:07/ })).toBeDefined()
  await ui.unmount()
  file = JSON.stringify({ v: 1, ts: at / 1000 - 5, sub: [], hw: 'CPU 10%', push: '' })
  ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /push 완료/ })).toBeUndefined()
  await ui.unmount()
})

// 92차 P0 세션 격리 (2026-12-04): 같은 폴더의 세션 A·B 가 공유 band-lines.json 을 서로 덮어 다른 세션의 서브·하드웨어를 그렸다
//   → 이 세션 파일(band-lines-<세션>.json) 우선 · 공유 파일은 sid 가 없거나 이 세션일 때만
test('띠 자료 세션 격리: 세션 파일 우선 · 다른 세션 sid 공유 파일은 버림 · sid 없는 옛 공유 파일은 사용', async ($, on) => {
  const at = Date.UTC(2026, 11, 3, 12, 0, 0)
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000 }, rateLimits: [] } }))
  on('clock.now', () => ({ value: at }))
  on('session.root', () => ({ value: 'C:/work/AlphaApp' }))
  on('session.id', () => ({ value: 'sid-A' }))
  on('agent.list', () => ({ value: [] }))
  const files: Record<string, string | undefined> = {}
  on('fs.read', ($x: any, e: any) => ({ value: files[String(e?.path ?? $x?.path ?? '').split(/[\\/]/).pop() as string] }))   // 경로 구분자 = 엔진 OS 기준 (Windows 는 역슬래시)
  const own = (hw: string) => JSON.stringify({ v: 1, ts: at / 1000 - 5, sid: 'sid-A', sub: [], hw })
  files['band-lines-sid-A.json'] = own('CPU 1%')
  files['band-lines.json'] = JSON.stringify({ v: 1, ts: at / 1000 - 5, sid: 'sid-B', sub: [], hw: 'CPU 99%' })
  let ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /CPU 1%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /CPU 99%/ })).toBeUndefined()
  await ui.unmount()
  delete files['band-lines-sid-A.json']          // 이 세션 파일 없음 + 공유 파일은 다른 세션 것 → 하드웨어 칸 없음
  ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /CPU 99%/ })).toBeUndefined()
  await ui.unmount()
  files['band-lines.json'] = JSON.stringify({ v: 1, ts: at / 1000 - 5, sub: [], hw: 'CPU 7%' })   // 옛 상태줄(sid 없음) 호환
  ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /CPU 7%/ })).toBeDefined()
  await ui.unmount()
})

// 2026-12-10 사용자 «하드웨어 부분은 프로젝트 아래줄로 · push 는 스킬 1% 옆에»
test('줄 배치: push 는 프로젝트 줄 내역 옆 · 하드웨어는 그 아래 줄 · 칸이 모자라면 프로젝트 줄 끝', async ($, on) => {
  const at = Date.UTC(2026, 11, 3, 12, 0, 0)
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000,
    breakdown: { categories: [{ name: 'Messages', kind: 'used', tokens: 99 }, { name: 'Skills', kind: 'used', tokens: 1 }] } }, rateLimits: [] } }))
  on('clock.now', () => ({ value: at }))
  on('session.root', () => ({ value: 'C:/work/AlphaApp' }))
  let ag: any[] = []
  on('agent.list', () => ({ value: ag }))
  on('fs.read', () => ({ value: JSON.stringify({ v: 1, ts: at / 1000 - 5, sub: [], hw: 'CPU 10%', push: 'push 완료 17:07' }) }))
  const proj = /프로젝트.*%.*│ push 완료 17:07/
  for (const n of [4, 5, 8]) {
    const ui = await $.ui.mount({ ...BAND, props: props(n) })
    expect(await ui.find({ type: 'Text', text: proj })).toBeDefined()
    expect(await ui.find({ type: 'Text', text: /프로젝트.*하드웨어/ })).toBeUndefined()
    expect(await ui.find({ type: 'Text', text: /하드웨어.*CPU 10%/ })).toBeDefined()
    await ui.unmount()
  }
  // 2026-12-11 — 3칸 창: 서브가 없으면 «실행 중 없음» 줄 대신 하드웨어 자기 줄(프로젝트 줄 끝은 폭에서 잘려 안 보였다)
  let ui = await $.ui.mount({ ...BAND, props: props(3) })
  expect(await ui.find({ type: 'Text', text: /프로젝트.*하드웨어/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /하드웨어.*CPU 10%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /서브 / })).toBeUndefined()
  await ui.unmount()
  // 서브가 돌고 있으면 서브 줄이 먼저 · 하드웨어는 종전처럼 프로젝트 줄 끝
  ag = [{ kind: 'local_agent', status: 'running', name: 's1', type: 't', description: '조사' }]
  ui = await $.ui.mount({ ...BAND, props: props(3) })
  expect(await ui.find({ type: 'Text', text: /프로젝트.*push 완료 17:07.*하드웨어 .*CPU 10%/ })).toBeDefined()
  await ui.unmount()
})

// 2026-12-08 사용자 허락 (R375 LOCAL-LLM-MODS-COMPACT) «Local LLM 한 줄» — 12-10 하드웨어가 프로젝트 아래라 하드웨어 바로 아래 ·
//   값은 상태줄이 band-lines.json 의 llm 으로 · 칸이 모자라면(하드웨어가 자기 줄이 아니거나 5칸 미만) 생략 · llm 없으면 줄 없음
test('Local LLM 줄: 하드웨어 아래 · 칸 모자라면 생략 · llm 없으면 없음', async ($, on) => {
  const at = Date.UTC(2026, 11, 14, 11, 0, 0)
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000 }, rateLimits: [] } }))
  on('clock.now', () => ({ value: at }))
  on('session.root', () => ({ value: 'C:/work/AlphaApp' }))
  on('agent.list', () => ({ value: [] }))
  let file: string | undefined = JSON.stringify({ v: 1, ts: at / 1000 - 5, sub: [], hw: 'CPU 12% · RAM 58%', llm: '7B △ · 14B △ · 32B ✕ │ 끔 · 미설치' })
  on('fs.read', () => ({ value: file }))
  let ui = await $.ui.mount({ ...BAND, props: props(5) })
  expect(await ui.find({ type: 'Text', text: /LocalLLM/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /7B △ · 14B △ · 32B ✕ │ 끔 · 미설치/ })).toBeDefined()
  await ui.unmount()
  ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /LocalLLM/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /하드웨어/ })).toBeDefined()
  await ui.unmount()
  file = JSON.stringify({ v: 1, ts: at / 1000 - 5, sub: [], hw: 'CPU 12% · RAM 58%' })
  ui = await $.ui.mount({ ...BAND, props: props(5) })
  expect(await ui.find({ type: 'Text', text: /LocalLLM/ })).toBeUndefined()
  await ui.unmount()
})

// 2026-12-14 사용자 «맨 아래 서브·멀티 줄도 띠 서브 색(자주)으로 · mods 색상은 그대로»
test('에이전트 목록 줄: 서브·멀티 팀원 = 띠 라벨과 같은 자주색 · 숨긴 줄은 그대로', async ($, on) => {
  const ROW = { plugin: 'token-band', surface: 'terminal', component: 'AgentRow' } as const
  const base = { id: 'x', rowIds: ['x'], status: 'running', taskStatus: 'running', startTime: 0, cwd: 'C:/kit', tokenCount: 0, isHidden: false }
  let ui = await $.ui.mount({ ...ROW, props: { ...base, kind: 'local_agent', type: 'general-purpose', description: 'd', label: 'poll 시험 실행 중' } as never })
  const sub = await ui.find({ type: 'Text', text: /^\(상\) general-purpose {2}poll 시험 실행 중$/ })
  expect(sub).toBeDefined()
  expect((sub as any).props.color).toBe('#BC3FBC')
  await ui.unmount()
  ui = await $.ui.mount({ ...ROW, props: { ...base, kind: 'in_process_teammate', type: 't', name: 'm1', model: 'claude-sonnet-5-5', description: '', label: '' } as never })
  const team = await ui.find({ type: 'Text', text: /^\(중\) m1$/ })
  expect(team).toBeDefined()
  expect((team as any).props.color).toBe('#11A8CD')   // 중 = 청록
  await ui.unmount()
})

// 12-14 사용자 «아래랑 위 서브랑 숫자가 안 맞아»: 띠 서브 첫 줄 = 엔진 목록(최상위 서브만) 기준 — 하위 에이전트 제외 · 등급 = 모델
test('서브 첫 줄 = 아래 목록과 같은 정본 (최상위만 · 등급 모델 기준)', async ($, on) => {
  const at = Date.UTC(2026, 11, 14, 1, 30, 0)
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000 }, rateLimits: [] } }))
  on('clock.now', () => ({ value: at }))
  on('session.root', () => ({ value: 'C:/kit' }))
  on('fs.read', () => ({ value: JSON.stringify({ v: 1, ts: at / 1000 - 5, sub: ['실행 3 · 🟣상×1 🟢하×2 · 최장 옛 기록'] }) }))
  on('agent.list', () => ({ value: [
    { id: 'a', kind: 'local_agent', status: 'running', type: 'general-purpose', description: '🟣상 Wire', model: 'claude-opus-5-5', startTime: at - 120000 },
    { id: 'b', kind: 'local_agent', status: 'running', type: 'general-purpose', description: 'Judgment', model: 'opus', startTime: at - 60000 },
    { id: 'c', kind: 'local_agent', status: 'running', type: 'general-purpose', description: 'df85', model: 'claude-haiku-4-5', startTime: at - 30000 },
    { id: 'd', kind: 'local_agent', status: 'running', type: 'general-purpose', description: 'nested', model: 'haiku', parentId: 'c', startTime: at - 10000 },
  ] }))
  const ui = await $.ui.mount({ ...BAND, props: props(4) })
  expect(await ui.find({ type: 'Text', text: /실행 3 · 🟣상×2 🟢하×1 · 최장 Wire 2m00s/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /옛 기록/ })).toBeUndefined()
  await ui.unmount()
})

// 2026-12-14 유휴 동적 압축: 판단 = compact-policy.py decide (여기선 결과를 고정) · mod 는 메인 정상 턴 끝에만 묻고, compact=true 일 때만 압축 · 기록 호출
const turnEnd = (extra: Record<string, unknown> = {}) =>
  ({ answer: 'ok', durationMs: 1000, isAborted: false, turnId: 't', reason: 'answer', ...extra }) as never
const idleStubs = (on: any, decide: Record<string, unknown>, calls: string[]) => {
  on('session.root', () => ({ value: 'C:/kit' }))
  on('session.id', () => ({ value: 'sid-x' }))
  on('session.usage', () => ({ value: { context: { percent: 60, tokens: 600000, window: 1000000,
    breakdown: { categories: [{ name: 'Messages', kind: 'used', tokens: 500000 }, { name: 'System prompt', kind: 'used', tokens: 100000 }] } }, rateLimits: [] } }))
  on('agent.list', () => ({ value: [{ id: 'ag1', kind: 'local_agent', status: 'running', type: 'general-purpose', description: '개발' }] }))
  on('clock.now', () => ({ value: 1 }))
  on('clock.sleep', () => ({ value: undefined }))
  on('ui.toast', () => ({ value: undefined }))
  on('session.waitUntil', () => ({ value: undefined }))
  on('turn.complete', () => ({ text: 'ok' }))
  on('process.run', (_$: unknown, e: any) => {
    const cmd = (e.argv ?? e.args ?? e[0] ?? []).find((x: string) => x === 'decide' || x === 'record')
    calls.push(String(cmd))
    return { value: { exitCode: 0, stdout: cmd === 'decide' ? JSON.stringify(decide) : '', stderr: '' } }
  })
  on('session.compact', () => { calls.push('compact'); return { skip: 'test' } })
}
const settle = () => new Promise(r => setTimeout(r, 80))

test('판단이 압축이면 공식 압축 1번 + 전후 기록', async ($, on) => {
  const calls: string[] = []
  idleStubs(on, { compact: true, reasons: ['r'], instructions: 'keep', keep_ids: ['ag1'] }, calls)
  await $.turn.complete(turnEnd())
  await settle()
  expect(calls.filter(c => c === 'compact').length).toBe(1)
  expect(calls).toContain('record')
})

test('판단이 대기면 압축 안 함', async ($, on) => {
  const calls: string[] = []
  idleStubs(on, { compact: false, reasons: ['이득 < 비용'] }, calls)
  await $.turn.complete(turnEnd())
  await settle()
  expect(calls).toContain('decide')
  expect(calls.filter(c => c === 'compact').length).toBe(0)
})

test('서브에이전트 종료·중단 턴 = 판단도 안 함', async ($, on) => {
  const calls: string[] = []
  idleStubs(on, { compact: true, reasons: [], instructions: 'k' }, calls)
  await $.turn.complete(turnEnd({ agentId: 'sub-1' }))
  await $.turn.complete(turnEnd({ reason: 'aborted', isAborted: true }))
  await settle()
  expect(calls.length).toBe(0)
})
