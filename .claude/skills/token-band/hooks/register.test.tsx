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
