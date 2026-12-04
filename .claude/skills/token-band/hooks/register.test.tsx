import { expect, test } from 'claude-code/testing'

// R375 76차 P1: 띠 칸(maxRows) 0/1/2/3/다수 — 칸을 넘지 않고, 빠진 서브·멀티는 집계로 보이고, 0 이면 그리지 않는다
const BAND = { plugin: 'token-band', surface: 'terminal', component: 'AbovePrompt' } as const
const props = (maxRows: number, bodyColumns = 100) => ({
  maxRows, bodyColumns, hasSurvey: false, isCollapsed: false, isWorking: false,
  scroll: { bodyRows: Math.max(0, maxRows - 1), offset: 0 },
}) as never

// 시험 환경엔 엔진 아래 응답자가 없다 → 사용량·세션 경로·파일·에이전트 목록을 고정값으로 (서브 1·팀원 2 실행 중)
const answer = (on: any, at = Date.UTC(2026, 11, 3, 8, 0, 0), bandText?: string) => {
  on('session.usage', () => ({ value: { context: { percent: 40, tokens: 400000, window: 1000000 }, rateLimits: [] } }))
  on('clock.now', () => ({ value: at }))
  on('session.root', () => ({ value: 'C:/kit' }))
  on('fs.read', () => ({ value: bandText }))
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

test('칸이 넉넉해도 띠는 최대 3줄 — 서브 뒷줄은 «외 N줄» 로 접힘 (2026-12-04 «띠가 4줄»)', async ($, on) => {
  const at = Date.UTC(2026, 11, 3, 11, 0, 0)
  answer(on, at, JSON.stringify({ ts: at / 1000, sub: ['실행 1 · 조사', '  └ a 단계', '  └ b 단계'] }))
  const ui = await $.ui.mount({ ...BAND, props: props(10) })
  expect(await ui.find({ type: 'Text', text: /외 2줄/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /b 단계/ })).toBeUndefined()
  expect(await ui.find({ type: 'Text', text: /멀티 / })).toBeDefined()
  await ui.unmount()
})
